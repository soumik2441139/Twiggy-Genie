"""Provider-independent LLM adapter interface and Amazon Bedrock Converse + ConverseStream adapter.

Text intelligence uses Amazon Bedrock exclusively:
- Primary: Amazon Nova 2 Lite (us.amazon.nova-2-lite-v1:0)
- Secondary / recovery: Anthropic Claude Haiku 4.5 (global.anthropic.claude-haiku-4-5-20251001-v1:0)
"""

import asyncio
import contextlib
import json
import threading
from collections.abc import AsyncIterator
from time import perf_counter
from typing import Any, Protocol
from uuid import uuid4

from genie.config import (
    BEDROCK_PRIMARY_MODEL,
    BEDROCK_SECONDARY_MODEL,
    validate_text_model,
)
from genie.resilience import reconstruct_messages_for_provider
from genie.schemas import (
    ErrorKind,
    GenerationConfig,
    Message,
    ModelRole,
    ProviderError,
    ProviderKind,
    ProviderResponse,
    ProviderStreamChunk,
    TokenUsage,
    ToolCall,
    ToolSpec,
)


class ModelAdapter(Protocol):
    provider: ProviderKind
    model_id: str

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> ProviderResponse: ...

    def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> AsyncIterator[ProviderStreamChunk]: ...


def _classify_bedrock_exception(
    exc: Exception, *, provider: ProviderKind, model_id: str
) -> ProviderError:
    err_name = type(exc).__name__
    msg_str = str(exc)
    if (
        isinstance(exc, TimeoutError)
        or "ReadTimeout" in err_name
        or "ConnectTimeout" in err_name
    ):
        return ProviderError(
            ErrorKind.TIMEOUT,
            f"Bedrock request timed out ({err_name}).",
            provider=provider,
            model_id=model_id,
            retryable=True,
            allow_fallback=True,
        )
    if (
        "Throttling" in msg_str
        or "TooManyRequests" in msg_str
        or "ServiceQuota" in msg_str
    ):
        return ProviderError(
            ErrorKind.RATE_LIMIT,
            f"Bedrock throttled ({err_name}).",
            provider=provider,
            model_id=model_id,
            retryable=True,
            allow_fallback=True,
        )
    if (
        "AccessDenied" in msg_str
        or "UnrecognizedClient" in msg_str
        or "ExpiredToken" in msg_str
        or "NoCredentialsError" in err_name
    ):
        # Note: if primary fails or secondary lacks Marketplace agreement, allow_fallback
        # lets Nova <-> Haiku recover only when credentials exist and model access differs.
        is_model_access = "AccessDenied" in msg_str and "agreement" in msg_str.lower()
        return ProviderError(
            ErrorKind.OUTAGE if is_model_access else ErrorKind.AUTH_ERROR,
            f"Bedrock access error ({err_name}).",
            provider=provider,
            model_id=model_id,
            allow_fallback=is_model_access,
        )
    if "ValidationException" in msg_str:
        return ProviderError(
            ErrorKind.INVALID_OUTPUT,
            f"Bedrock validation error ({err_name}).",
            provider=provider,
            model_id=model_id,
            retryable=False,
            allow_fallback=True,
        )
    return ProviderError(
        ErrorKind.OUTAGE,
        f"Bedrock service error ({err_name}).",
        provider=provider,
        model_id=model_id,
        retryable=True,
        allow_fallback=True,
    )


class BedrockConverseAdapter:
    """Amazon Bedrock Converse & ConverseStream adapter for Nova 2 Lite and Claude Haiku 4.5."""

    def __init__(self, *, model_id: str, region: str = "us-east-1") -> None:
        self.provider = ProviderKind.BEDROCK
        self.model_id = validate_text_model(model_id)
        self.region = region
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import boto3  # type: ignore[import-not-found]
                from botocore.config import Config as BotoConfig  # type: ignore[import-not-found]
            except ImportError as exc:
                raise ProviderError(
                    ErrorKind.AUTH_ERROR,
                    "boto3 is required for Amazon Bedrock inference.",
                    provider=self.provider,
                    model_id=self.model_id,
                ) from exc

            self._client = boto3.client(
                "bedrock-runtime",
                region_name=self.region,
                config=BotoConfig(
                    connect_timeout=5,
                    read_timeout=30,
                    retries={"max_attempts": 1, "mode": "standard"},
                ),
            )
        return self._client

    def _build_converse_kwargs(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> dict[str, Any]:
        safe_msgs = reconstruct_messages_for_provider(messages, self.provider)
        wire_msgs: list[dict[str, Any]] = []
        for msg in safe_msgs:
            if msg.role == "user":
                if msg.text:
                    wire_msgs.append({"role": "user", "content": [{"text": msg.text}]})
            elif msg.role == "assistant":
                blocks: list[dict[str, Any]] = []
                if msg.text:
                    blocks.append({"text": msg.text})
                for tc in msg.tool_calls:
                    blocks.append(
                        {
                            "toolUse": {
                                "toolUseId": tc.call_id,
                                "name": tc.name,
                                "input": tc.arguments,
                            }
                        }
                    )
                if blocks:
                    wire_msgs.append({"role": "assistant", "content": blocks})
            elif msg.role == "tool":
                blocks = [
                    {
                        "toolResult": {
                            "toolUseId": tr.call_id,
                            "content": [{"json": tr.payload}],
                            "status": "error" if tr.is_error else "success",
                        }
                    }
                    for tr in msg.tool_results
                ]
                if blocks:
                    wire_msgs.append({"role": "user", "content": blocks})

        kwargs: dict[str, Any] = {
            "modelId": self.model_id,
            "system": [{"text": system_prompt}],
            "messages": wire_msgs,
            "inferenceConfig": {
                "maxTokens": config.max_output_tokens,
                "temperature": config.temperature,
            },
        }
        if tools:
            kwargs["toolConfig"] = {
                "tools": [
                    {
                        "toolSpec": {
                            "name": t.name,
                            "description": t.description,
                            "inputSchema": {"json": t.input_schema},
                        }
                    }
                    for t in tools
                ]
            }
        return kwargs

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> ProviderResponse:
        t0 = perf_counter()
        kwargs = self._build_converse_kwargs(
            system_prompt=system_prompt,
            messages=messages,
            tools=tools,
            config=config,
        )

        def _invoke() -> dict[str, Any]:
            return dict(self._get_client().converse(**kwargs))

        try:
            body = await asyncio.wait_for(
                asyncio.to_thread(_invoke), timeout=config.timeout_seconds
            )
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise _classify_bedrock_exception(
                exc, provider=self.provider, model_id=self.model_id
            ) from None

        out_blocks = body.get("output", {}).get("message", {}).get("content") or []
        texts: list[str] = []
        calls: list[ToolCall] = []
        for blk in out_blocks:
            if "text" in blk:
                texts.append(str(blk["text"]))
            if "toolUse" in blk:
                tu = blk["toolUse"]
                raw_input = tu.get("input")
                args = dict(raw_input) if isinstance(raw_input, dict) else {}
                calls.append(
                    ToolCall(
                        call_id=str(tu.get("toolUseId") or uuid4()),
                        name=str(tu.get("name", "")),
                        arguments=args,
                        origin_provider=self.provider,
                    )
                )
        raw_u = body.get("usage") or {}
        usage = TokenUsage(
            input_tokens=int(raw_u.get("inputTokens", 0)),
            output_tokens=int(raw_u.get("outputTokens", 0)),
            cache_read_tokens=int(raw_u.get("cacheReadInputTokens", 0)),
            cache_write_tokens=int(raw_u.get("cacheWriteInputTokens", 0)),
        )
        return ProviderResponse(
            provider=self.provider,
            model_id=self.model_id,
            text="".join(texts),
            tool_calls=calls,
            usage=usage,
            finish_reason=str(body.get("stopReason") or "end_turn"),
            latency_ms=round((perf_counter() - t0) * 1000, 2),
        )

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> AsyncIterator[ProviderStreamChunk]:
        """Stream genuine incremental deltas via Amazon Bedrock ConverseStream API."""
        t0 = perf_counter()
        kwargs = self._build_converse_kwargs(
            system_prompt=system_prompt,
            messages=messages,
            tools=tools,
            config=config,
        )
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        cancel_flag = threading.Event()
        stream_ref: list[Any] = []

        def _worker() -> None:
            try:
                resp = self._get_client().converse_stream(**kwargs)
                event_stream = resp.get("stream")
                stream_ref.append(event_stream)
                if event_stream is None:
                    loop.call_soon_threadsafe(queue.put_nowait, ("done", None))
                    return
                for event in event_stream:
                    if cancel_flag.is_set():
                        break
                    loop.call_soon_threadsafe(queue.put_nowait, ("event", event))
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))
            except Exception as exc:  # noqa: BLE001
                loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))

        threading.Thread(target=_worker, daemon=True).start()

        texts: list[str] = []
        calls: list[ToolCall] = []
        active_tools: dict[int, dict[str, Any]] = {}
        finish_reason = "end_turn"
        usage = TokenUsage()
        deadline = t0 + config.timeout_seconds

        try:
            while True:
                remaining = deadline - perf_counter()
                if remaining <= 0:
                    raise TimeoutError("Bedrock ConverseStream timed out.")
                kind, payload = await asyncio.wait_for(queue.get(), timeout=remaining)
                if kind == "error":
                    if isinstance(payload, ProviderError):
                        raise payload
                    raise _classify_bedrock_exception(
                        payload, provider=self.provider, model_id=self.model_id
                    )
                if kind == "done":
                    break

                ev: dict[str, Any] = payload
                if "contentBlockStart" in ev:
                    cbs = ev["contentBlockStart"]
                    idx = int(cbs.get("contentBlockIndex", 0))
                    tu = (cbs.get("start") or {}).get("toolUse")
                    if tu:
                        active_tools[idx] = {
                            "call_id": str(tu.get("toolUseId") or uuid4()),
                            "name": str(tu.get("name", "")),
                            "input_parts": [],
                        }
                elif "contentBlockDelta" in ev:
                    cbd = ev["contentBlockDelta"]
                    idx = int(cbd.get("contentBlockIndex", 0))
                    delta = cbd.get("delta") or {}
                    if delta.get("text"):
                        piece = str(delta["text"])
                        texts.append(piece)
                        yield ProviderStreamChunk(kind="text_delta", text_delta=piece)
                    elif "toolUse" in delta and idx in active_tools:
                        frag = (delta["toolUse"] or {}).get("input")
                        if frag:
                            active_tools[idx]["input_parts"].append(str(frag))
                elif "contentBlockStop" in ev:
                    idx = int(ev["contentBlockStop"].get("contentBlockIndex", 0))
                    if idx in active_tools:
                        entry = active_tools.pop(idx)
                        raw_json = "".join(entry["input_parts"]).strip()
                        parsed_args: dict[str, Any] = {}
                        if raw_json:
                            try:
                                loaded = json.loads(raw_json)
                                if isinstance(loaded, dict):
                                    parsed_args = loaded
                            except json.JSONDecodeError as exc:
                                raise ProviderError(
                                    ErrorKind.INVALID_OUTPUT,
                                    "Malformed JSON tool arguments from Bedrock stream.",
                                    provider=self.provider,
                                    model_id=self.model_id,
                                    allow_fallback=True,
                                ) from exc
                        calls.append(
                            ToolCall(
                                call_id=entry["call_id"],
                                name=entry["name"],
                                arguments=parsed_args,
                                origin_provider=self.provider,
                            )
                        )
                elif "messageStop" in ev:
                    finish_reason = str(
                        (ev["messageStop"] or {}).get("stopReason") or "end_turn"
                    )
                elif "metadata" in ev:
                    raw_u = (ev["metadata"] or {}).get("usage") or {}
                    usage = TokenUsage(
                        input_tokens=int(raw_u.get("inputTokens", 0)),
                        output_tokens=int(raw_u.get("outputTokens", 0)),
                        cache_read_tokens=int(raw_u.get("cacheReadInputTokens", 0)),
                        cache_write_tokens=int(raw_u.get("cacheWriteInputTokens", 0)),
                    )
        except TimeoutError as exc:
            cancel_flag.set()
            raise _classify_bedrock_exception(
                exc, provider=self.provider, model_id=self.model_id
            ) from None
        finally:
            cancel_flag.set()
            for s in stream_ref:
                close_fn = getattr(s, "close", None)
                if callable(close_fn):
                    with contextlib.suppress(Exception):
                        close_fn()

        final = ProviderResponse(
            provider=self.provider,
            model_id=self.model_id,
            text="".join(texts),
            tool_calls=calls,
            usage=usage,
            finish_reason=finish_reason,
            latency_ms=round((perf_counter() - t0) * 1000, 2),
        )
        yield ProviderStreamChunk(kind="complete", response=final)


class MockAdapter:
    """Offline-only deterministic test double. Never used automatically in production."""

    def __init__(
        self,
        *,
        provider: ProviderKind = ProviderKind.MOCK,
        model_id: str = BEDROCK_PRIMARY_MODEL,
        responses: list[ProviderResponse | ProviderError] | None = None,
    ) -> None:
        self.provider = provider
        self.model_id = model_id
        self._queue: list[ProviderResponse | ProviderError] = list(responses or [])

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> ProviderResponse:
        _ = (system_prompt, messages, tools, config)
        if not self._queue:
            return ProviderResponse(
                provider=self.provider,
                model_id=self.model_id,
                text="[OFFLINE_MOCK] Ready to test Twiggy Genie workflow.",
                usage=TokenUsage(input_tokens=100, output_tokens=20),
            )
        nxt = self._queue.pop(0)
        if isinstance(nxt, ProviderError):
            raise nxt
        return nxt

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> AsyncIterator[ProviderStreamChunk]:
        resp = await self.generate(
            system_prompt=system_prompt,
            messages=messages,
            tools=tools,
            config=config,
        )
        if resp.text:
            yield ProviderStreamChunk(kind="text_delta", text_delta=resp.text)
        yield ProviderStreamChunk(kind="complete", response=resp)


def bedrock_text_adapters(
    *,
    region: str = "us-east-1",
    primary_model_id: str = BEDROCK_PRIMARY_MODEL,
    secondary_model_id: str = BEDROCK_SECONDARY_MODEL,
) -> dict[ModelRole, ModelAdapter]:
    """Build production Amazon Bedrock text adapters (never substitutes MockAdapter)."""
    return {
        ModelRole.PRIMARY: BedrockConverseAdapter(
            model_id=primary_model_id, region=region
        ),
        ModelRole.SECONDARY: BedrockConverseAdapter(
            model_id=secondary_model_id, region=region
        ),
    }
