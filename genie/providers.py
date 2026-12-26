"""Model adapters for Amazon Bedrock (Nova 2 Lite primary, optional Haiku rollback)
and Google Gemini Developer API (Gemini 4 Neon secondary).

Single canonical streaming path (generate_stream); production never substitutes MockAdapter.
"""

import asyncio
import base64
import binascii
import contextlib
import json
import threading
from collections.abc import AsyncIterator
from time import perf_counter
from typing import TYPE_CHECKING, Any, Protocol
from uuid import uuid4

from genie.config import (
    BEDROCK_PRIMARY_MODEL,
    BEDROCK_SECONDARY_MODEL,
    GEMINI_SECONDARY_MODEL,
    validate_text_model,
)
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

if TYPE_CHECKING:
    from genie.config import GenieSettings


class ModelAdapter(Protocol):
    provider: ProviderKind
    model_id: str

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
    """Amazon Bedrock ConverseStream adapter for Nova 2 Lite and Claude Haiku 4.5."""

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
        wire_msgs: list[dict[str, Any]] = []
        for msg in messages:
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

        # Split static SYSTEM_PROMPT from dynamic <session_state> so Bedrock Prompt
        # Caching reuses the identical ~4k-token prefix (system + 8 MCP tool schemas)
        # across steps and users at 75% lower input cost ($0.0825/1M vs $0.33/1M).
        marker = "\n\n<session_state>"
        if marker in system_prompt:
            static_sys, dynamic_tail = system_prompt.split(marker, 1)
            system_blocks: list[dict[str, Any]] = [
                {"text": static_sys},
                {"cachePoint": {"type": "default"}},
                {"text": f"<session_state>{dynamic_tail}"},
            ]
        else:
            system_blocks = [
                {"text": system_prompt},
                {"cachePoint": {"type": "default"}},
            ]

        kwargs: dict[str, Any] = {
            "modelId": self.model_id,
            "system": system_blocks,
            "messages": wire_msgs,
            "inferenceConfig": {
                "maxTokens": config.max_output_tokens,
                "temperature": config.temperature,
            },
        }
        if tools:
            # Deterministic tool ordering keeps the cached prefix stable; Nova 2 Lite
            # supports cachePoint in system/messages (not inside toolConfig).
            ordered_tools = sorted(tools, key=lambda t: t.name)
            kwargs["toolConfig"] = {
                "tools": [
                    {
                        "toolSpec": {
                            "name": t.name,
                            "description": t.description,
                            "inputSchema": {"json": t.input_schema},
                        }
                    }
                    for t in ordered_tools
                ]
            }
        return kwargs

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

        full_text = "".join(texts)
        if not full_text.strip() and not calls:
            raise ProviderError(
                ErrorKind.INVALID_OUTPUT,
                f"{self.provider} returned empty output (finish_reason={finish_reason}).",
                provider=self.provider,
                model_id=self.model_id,
                retryable=True,
                allow_fallback=True,
            )

        final = ProviderResponse(
            provider=self.provider,
            model_id=self.model_id,
            text=full_text,
            tool_calls=calls,
            usage=usage,
            finish_reason=finish_reason,
            latency_ms=round((perf_counter() - t0) * 1000, 2),
        )
        yield ProviderStreamChunk(kind="complete", response=final)


def _classify_gemini_exception(
    exc: Exception, *, provider: ProviderKind, model_id: str
) -> ProviderError:
    """Map Gemini Developer API / SDK errors to typed ProviderError without leaking secrets."""
    err_name = type(exc).__name__
    msg_str = str(exc)
    msg_lower = msg_str.lower()
    raw_code = getattr(exc, "code", None)
    status_code = raw_code if isinstance(raw_code, int) else None

    if (
        isinstance(exc, TimeoutError)
        or status_code == 504
        or "timeout" in err_name.lower()
        or "deadline_exceeded" in msg_lower
        or "timed out" in msg_lower
    ):
        return ProviderError(
            ErrorKind.TIMEOUT,
            f"Gemini request timed out ({err_name}).",
            provider=provider,
            model_id=model_id,
            retryable=True,
            allow_fallback=True,
        )
    if (
        status_code == 429
        or "resource_exhausted" in msg_lower
        or "too many requests" in msg_lower
        or "rate limit" in msg_lower
        or "quota" in msg_lower
    ):
        return ProviderError(
            ErrorKind.RATE_LIMIT,
            f"Gemini rate limit or quota exceeded ({err_name}).",
            provider=provider,
            model_id=model_id,
            retryable=True,
            allow_fallback=True,
        )
    if (
        status_code in (401, 403)
        or "unauthenticated" in msg_lower
        or "permission_denied" in msg_lower
        or "api key" in msg_lower
        or "api_key" in msg_lower
    ):
        return ProviderError(
            ErrorKind.AUTH_ERROR,
            f"Gemini authentication or permission error ({err_name}).",
            provider=provider,
            model_id=model_id,
            retryable=False,
            allow_fallback=False,
        )
    if status_code == 400 or "invalid_argument" in msg_lower:
        return ProviderError(
            ErrorKind.INVALID_OUTPUT,
            f"Gemini request validation error ({err_name}).",
            provider=provider,
            model_id=model_id,
            retryable=False,
            allow_fallback=True,
        )
    return ProviderError(
        ErrorKind.OUTAGE,
        f"Gemini service error ({err_name}).",
        provider=provider,
        model_id=model_id,
        retryable=True,
        allow_fallback=True,
    )


def _decode_thought_signature(sig_b64: str | None) -> bytes | None:
    if not sig_b64:
        return None
    try:
        return base64.b64decode(sig_b64, validate=True)
    except (binascii.Error, ValueError):
        return None


class GeminiDeveloperAdapter:
    """Direct Google Gemini Developer API streaming adapter (Gemini 4 Neon secondary).

    Uses google-genai with automatic_function_calling disabled so every commerce tool
    call executes strictly through Twiggy Genie's deterministic MCP orchestration.
    """

    def __init__(
        self,
        *,
        model_id: str = GEMINI_SECONDARY_MODEL,
        api_key: str,
        thinking_level: str = "medium",
        client: Any = None,
        types_mod: Any = None,
    ) -> None:
        self.provider = ProviderKind.GEMINI
        self.model_id = validate_text_model(model_id)
        self._api_key = api_key.strip()
        self.thinking_level = thinking_level.strip().lower() or "medium"
        self._client: Any = client
        self._types_mod: Any = types_mod

    def _get_client(self) -> Any:
        if self._client is None:
            if not self._api_key:
                raise ProviderError(
                    ErrorKind.AUTH_ERROR,
                    "GEMINI_API_KEY is required for Gemini Developer API inference.",
                    provider=self.provider,
                    model_id=self.model_id,
                    retryable=False,
                    allow_fallback=False,
                )
            try:
                from google import genai  # type: ignore[import-untyped,import-not-found]
            except ImportError as exc:
                raise ProviderError(
                    ErrorKind.AUTH_ERROR,
                    "google-genai is required for Gemini Developer API inference.",
                    provider=self.provider,
                    model_id=self.model_id,
                    retryable=False,
                    allow_fallback=False,
                ) from exc
            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def _build_gemini_contents(
        self, messages: list[Message], types_mod: Any
    ) -> list[Any]:
        """Translate canonical Message history into Gemini Content objects.

        - Preserves native function_call/function_response + thought_signature for
          Gemini-originated tool calls (never fabricates missing thought signatures).
        - Converts non-Gemini (e.g. Bedrock) tool-call/result pairs into a compact
          validated canonical checkpoint so cross-provider fallback never fails
          signature validation and never replays completed mutations.
        """
        contents: list[Any] = []
        call_id_to_name: dict[str, str] = {}
        i = 0
        while i < len(messages):
            msg = messages[i]
            if msg.role == "user":
                if msg.text:
                    contents.append(
                        types_mod.Content(
                            role="user", parts=[types_mod.Part(text=msg.text)]
                        )
                    )
                i += 1
                continue

            if msg.role == "assistant":
                if msg.tool_calls:
                    has_all_signatures = all(
                        _decode_thought_signature(tc.thought_signature) is not None
                        for tc in msg.tool_calls
                    )
                    if has_all_signatures:
                        parts: list[Any] = []
                        if msg.text:
                            parts.append(types_mod.Part(text=msg.text))
                        for tc in msg.tool_calls:
                            call_id_to_name[tc.call_id] = tc.name
                            sig_bytes = _decode_thought_signature(tc.thought_signature)
                            parts.append(
                                types_mod.Part(
                                    function_call=types_mod.FunctionCall(
                                        id=tc.call_id,
                                        name=tc.name,
                                        args=dict(tc.arguments),
                                    ),
                                    thought_signature=sig_bytes,
                                )
                            )
                        contents.append(types_mod.Content(role="model", parts=parts))
                        i += 1
                        continue

                    # Cross-provider checkpoint: previous tool calls came from another
                    # provider without Gemini thought signatures. Summarize completed
                    # tool calls and results without fabricating signatures or replaying.
                    summary_lines: list[str] = []
                    if msg.text:
                        summary_lines.append(msg.text)
                    call_briefs = [
                        f"{tc.name}({json.dumps(tc.arguments, separators=(',', ':'))})"
                        for tc in msg.tool_calls
                    ]
                    summary_lines.append(
                        "Prior completed tool calls (already executed; do not replay): "
                        + "; ".join(call_briefs)
                    )
                    contents.append(
                        types_mod.Content(
                            role="model",
                            parts=[types_mod.Part(text="\n".join(summary_lines))],
                        )
                    )
                    if i + 1 < len(messages) and messages[i + 1].role == "tool":
                        next_msg = messages[i + 1]
                        res_lines = [
                            f"- {tr.name} ({'error' if tr.is_error else 'ok'}): "
                            f"{json.dumps(tr.payload, separators=(',', ':'))}"
                            for tr in next_msg.tool_results
                        ]
                        contents.append(
                            types_mod.Content(
                                role="user",
                                parts=[
                                    types_mod.Part(
                                        text="Authoritative results from those already-completed tool calls:\n"
                                        + "\n".join(res_lines)
                                    )
                                ],
                            )
                        )
                        i += 2
                        continue
                    i += 1
                    continue

                if msg.text:
                    contents.append(
                        types_mod.Content(
                            role="model", parts=[types_mod.Part(text=msg.text)]
                        )
                    )
                i += 1
                continue

            if msg.role == "tool":
                resp_parts: list[Any] = []
                for tr in msg.tool_results:
                    fn_name = tr.name or call_id_to_name.get(tr.call_id, "tool")
                    resp_payload = (
                        {"error": tr.payload} if tr.is_error else dict(tr.payload)
                    )
                    resp_parts.append(
                        types_mod.Part(
                            function_response=types_mod.FunctionResponse(
                                id=tr.call_id,
                                name=fn_name,
                                response=resp_payload,
                            )
                        )
                    )
                if resp_parts:
                    contents.append(types_mod.Content(role="user", parts=resp_parts))
                i += 1
                continue

            i += 1

        return contents

    def _build_generate_config(
        self,
        *,
        system_prompt: str,
        tools: list[ToolSpec],
        config: GenerationConfig,
        types_mod: Any,
    ) -> Any:
        tool_objs: list[Any] | None = None
        if tools:
            # Deterministic tool ordering maximizes Gemini implicit prefix cache hits.
            decls = [
                types_mod.FunctionDeclaration(
                    name=t.name,
                    description=t.description,
                    parameters_json_schema=t.input_schema,
                )
                for t in sorted(tools, key=lambda item: item.name)
            ]
            tool_objs = [types_mod.Tool(function_declarations=decls)]

        # Gemini thinking tokens count against max_output_tokens; ensure enough
        # headroom so thinking never truncates visible text or tool calls to empty.
        effective_max_tokens = max(config.max_output_tokens, 2048)

        return types_mod.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=config.temperature,
            max_output_tokens=effective_max_tokens,
            tools=tool_objs,
            automatic_function_calling=types_mod.AutomaticFunctionCallingConfig(
                disable=True
            ),
            thinking_config=types_mod.ThinkingConfig(
                thinking_level=self.thinking_level.upper(),
                include_thoughts=False,
            ),
        )

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> AsyncIterator[ProviderStreamChunk]:
        """Stream genuine incremental deltas via Gemini Developer API."""
        t0 = perf_counter()
        types_mod = self._types_mod
        if types_mod is None:
            try:
                from google.genai import (  # type: ignore[import-untyped,import-not-found]
                    types as _genai_types,
                )

                types_mod = _genai_types
            except ImportError as exc:
                raise ProviderError(
                    ErrorKind.AUTH_ERROR,
                    "google-genai is required for Gemini Developer API inference.",
                    provider=self.provider,
                    model_id=self.model_id,
                    retryable=False,
                    allow_fallback=False,
                ) from exc

        contents = self._build_gemini_contents(messages, types_mod)
        gen_config = self._build_generate_config(
            system_prompt=system_prompt,
            tools=tools,
            config=config,
            types_mod=types_mod,
        )
        client = self._get_client()

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        cancel_flag = threading.Event()
        stream_ref: list[Any] = []

        def _worker() -> None:
            try:
                stream = client.models.generate_content_stream(
                    model=self.model_id,
                    contents=contents,
                    config=gen_config,
                )
                stream_ref.append(stream)
                for chunk in stream:
                    if cancel_flag.is_set():
                        break
                    loop.call_soon_threadsafe(queue.put_nowait, ("chunk", chunk))
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))
            except Exception as exc:  # noqa: BLE001
                loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))

        threading.Thread(target=_worker, daemon=True).start()

        texts: list[str] = []
        calls: list[ToolCall] = []
        finish_reason = "end_turn"
        usage = TokenUsage()
        deadline = t0 + config.timeout_seconds

        try:
            while True:
                remaining = deadline - perf_counter()
                if remaining <= 0:
                    raise TimeoutError("Gemini generate_content_stream timed out.")
                kind, payload = await asyncio.wait_for(queue.get(), timeout=remaining)
                if kind == "error":
                    if isinstance(payload, ProviderError):
                        raise payload
                    raise _classify_gemini_exception(
                        payload, provider=self.provider, model_id=self.model_id
                    )
                if kind == "done":
                    break

                candidates = getattr(payload, "candidates", None) or []
                for cand in candidates:
                    fr = getattr(cand, "finish_reason", None)
                    if fr is not None:
                        finish_reason = str(getattr(fr, "value", fr)).lower()
                    content = getattr(cand, "content", None)
                    parts = getattr(content, "parts", None) or []
                    for part in parts:
                        # Never expose private model reasoning text to users or logs.
                        if getattr(part, "thought", False):
                            continue
                        fc = getattr(part, "function_call", None)
                        if fc is not None:
                            fn_name = str(getattr(fc, "name", "") or "")
                            call_id = str(
                                getattr(fc, "id", None)
                                or f"gemini_call_{uuid4().hex[:12]}"
                            )
                            raw_args = getattr(fc, "args", None) or {}
                            if not isinstance(raw_args, dict):
                                raise ProviderError(
                                    ErrorKind.INVALID_OUTPUT,
                                    "Malformed function call arguments from Gemini stream.",
                                    provider=self.provider,
                                    model_id=self.model_id,
                                    allow_fallback=True,
                                )
                            raw_sig = getattr(part, "thought_signature", None)
                            sig_b64: str | None = None
                            if isinstance(raw_sig, (bytes, bytearray)) and raw_sig:
                                sig_b64 = base64.b64encode(bytes(raw_sig)).decode(
                                    "ascii"
                                )
                            elif isinstance(raw_sig, str) and raw_sig:
                                sig_b64 = raw_sig
                            calls.append(
                                ToolCall(
                                    call_id=call_id,
                                    name=fn_name,
                                    arguments=dict(raw_args),
                                    thought_signature=sig_b64,
                                )
                            )
                            continue
                        part_text = getattr(part, "text", None)
                        if part_text:
                            piece = str(part_text)
                            texts.append(piece)
                            yield ProviderStreamChunk(
                                kind="text_delta", text_delta=piece
                            )

                um = getattr(payload, "usage_metadata", None)
                if um is not None:
                    cached = int(getattr(um, "cached_content_token_count", None) or 0)
                    prompt_total = int(getattr(um, "prompt_token_count", None) or 0)
                    out_tokens = int(getattr(um, "candidates_token_count", None) or 0)
                    think_tokens = int(getattr(um, "thoughts_token_count", None) or 0)
                    usage = TokenUsage(
                        input_tokens=max(0, prompt_total - cached),
                        output_tokens=out_tokens,
                        thinking_tokens=think_tokens,
                        cache_read_tokens=cached,
                    )
        except TimeoutError as exc:
            cancel_flag.set()
            raise _classify_gemini_exception(
                exc, provider=self.provider, model_id=self.model_id
            ) from None
        finally:
            cancel_flag.set()
            for s in stream_ref:
                close_fn = getattr(s, "close", None)
                if callable(close_fn):
                    with contextlib.suppress(Exception):
                        close_fn()

        full_text = "".join(texts)
        if not full_text.strip() and not calls:
            raise ProviderError(
                ErrorKind.INVALID_OUTPUT,
                f"{self.provider} returned empty output (finish_reason={finish_reason}).",
                provider=self.provider,
                model_id=self.model_id,
                retryable=True,
                allow_fallback=True,
            )

        final = ProviderResponse(
            provider=self.provider,
            model_id=self.model_id,
            text=full_text,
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
        partial_text_before_error: str | None = None,
    ) -> None:
        self.provider = provider
        self.model_id = model_id
        self._queue: list[ProviderResponse | ProviderError] = list(responses or [])
        self._partial_text_before_error = partial_text_before_error

    async def generate_stream(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> AsyncIterator[ProviderStreamChunk]:
        _ = (system_prompt, messages, tools, config)
        if not self._queue:
            resp = ProviderResponse(
                provider=self.provider,
                model_id=self.model_id,
                text="[OFFLINE_MOCK] Ready to test Twiggy Genie workflow.",
                usage=TokenUsage(input_tokens=100, output_tokens=20),
            )
            yield ProviderStreamChunk(kind="text_delta", text_delta=resp.text)
            yield ProviderStreamChunk(kind="complete", response=resp)
            return
        nxt = self._queue.pop(0)
        if isinstance(nxt, ProviderError):
            if self._partial_text_before_error:
                yield ProviderStreamChunk(
                    kind="text_delta", text_delta=self._partial_text_before_error
                )
            raise nxt
        if nxt.text:
            yield ProviderStreamChunk(kind="text_delta", text_delta=nxt.text)
        yield ProviderStreamChunk(kind="complete", response=nxt)


def bedrock_text_adapters(
    *,
    region: str = "us-east-1",
    primary_model_id: str = BEDROCK_PRIMARY_MODEL,
    secondary_model_id: str = BEDROCK_SECONDARY_MODEL,
) -> dict[ModelRole, ModelAdapter]:
    """Build Amazon Bedrock primary + rollback secondary text adapters."""
    return {
        ModelRole.PRIMARY: BedrockConverseAdapter(
            model_id=primary_model_id, region=region
        ),
        ModelRole.SECONDARY: BedrockConverseAdapter(
            model_id=secondary_model_id, region=region
        ),
    }


def build_text_adapters(settings: "GenieSettings") -> dict[ModelRole, ModelAdapter]:
    """Build production text adapters from settings.

    Supports either:
    - Gemini 4 Neon primary + Amazon Nova 2 Lite fallback (GENIE_PRIMARY_PROVIDER=gemini), or
    - Amazon Nova 2 Lite primary + Gemini 4 Neon secondary (GENIE_PRIMARY_PROVIDER=bedrock).

    Never substitutes MockAdapter. When Gemini is unconfigured, falls back to Nova 2 Lite.
    """
    if (
        settings.genie_primary_provider == "gemini"
        and settings.gemini_api_key is not None
        and settings.gemini_api_key.get_secret_value().strip()
    ):
        adapters: dict[ModelRole, ModelAdapter] = {
            ModelRole.PRIMARY: GeminiDeveloperAdapter(
                model_id=settings.gemini_secondary_model,
                api_key=settings.gemini_api_key.get_secret_value(),
                thinking_level=settings.gemini_secondary_thinking_level,
            )
        }
        if settings.genie_secondary_provider == "bedrock":
            adapters[ModelRole.SECONDARY] = BedrockConverseAdapter(
                model_id=settings.bedrock_primary_model,
                region=settings.bedrock_region,
            )
        return adapters

    adapters = {
        ModelRole.PRIMARY: BedrockConverseAdapter(
            model_id=settings.bedrock_primary_model,
            region=settings.bedrock_region,
        )
    }
    if settings.genie_secondary_provider == "gemini":
        if (
            settings.is_gemini_secondary_configured
            and settings.gemini_api_key is not None
        ):
            adapters[ModelRole.SECONDARY] = GeminiDeveloperAdapter(
                model_id=settings.gemini_secondary_model,
                api_key=settings.gemini_api_key.get_secret_value(),
                thinking_level=settings.gemini_secondary_thinking_level,
            )
    elif settings.genie_secondary_provider == "bedrock":
        # Explicit manual rollback option only; never activated automatically.
        adapters[ModelRole.SECONDARY] = BedrockConverseAdapter(
            model_id=settings.bedrock_secondary_model,
            region=settings.bedrock_region,
        )
    return adapters
