"""Provider-independent LLM adapter interface and Amazon Bedrock Converse implementation.

Text intelligence uses Amazon Bedrock exclusively:
- Primary: Amazon Nova 2 Lite (us.amazon.nova-2-lite-v1:0)
- Secondary / recovery: Anthropic Claude Haiku 4.5 (global.anthropic.claude-haiku-4-5-20251001-v1:0)
"""

import asyncio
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
    StreamEvent,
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

    def stream(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> AsyncIterator[StreamEvent]: ...


class BedrockConverseAdapter:
    """Amazon Bedrock Converse API adapter supporting Nova 2 Lite and Claude Haiku 4.5."""

    def __init__(self, *, model_id: str, region: str = "us-east-1") -> None:
        self.provider = ProviderKind.BEDROCK
        self.model_id = validate_text_model(model_id)
        self.region = region
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            import boto3  # type: ignore[import-not-found]

            self._client = boto3.client("bedrock-runtime", region_name=self.region)
        return self._client

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> ProviderResponse:
        t0 = perf_counter()
        safe_msgs = reconstruct_messages_for_provider(messages, self.provider)
        wire_msgs: list[dict[str, Any]] = []
        for msg in safe_msgs:
            if msg.role == "user":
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
                wire_msgs.append({"role": "user", "content": blocks})

        system_blocks: list[dict[str, Any]] = [{"text": system_prompt}]
        if config.enable_prompt_cache:
            system_blocks.append({"cachePoint": {"type": "default"}})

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
            tool_items: list[dict[str, Any]] = [
                {
                    "toolSpec": {
                        "name": t.name,
                        "description": t.description,
                        "inputSchema": {"json": t.input_schema},
                    }
                }
                for t in tools
            ]
            if config.enable_prompt_cache:
                tool_items.append({"cachePoint": {"type": "default"}})
            kwargs["toolConfig"] = {"tools": tool_items}

        def _invoke() -> dict[str, Any]:
            client = self._get_client()
            return dict(client.converse(**kwargs))

        try:
            body = await asyncio.wait_for(
                asyncio.to_thread(_invoke), timeout=config.timeout_seconds
            )
        except TimeoutError:
            raise ProviderError(
                ErrorKind.TIMEOUT,
                "Bedrock Converse request timed out.",
                provider=self.provider,
                model_id=self.model_id,
                retryable=True,
                allow_fallback=True,
            ) from None
        except Exception as exc:  # noqa: BLE001
            err_name = type(exc).__name__
            msg_str = str(exc)
            if "Throttling" in msg_str or "TooManyRequests" in msg_str:
                raise ProviderError(
                    ErrorKind.RATE_LIMIT,
                    f"Bedrock throttled: {err_name}",
                    provider=self.provider,
                    model_id=self.model_id,
                    retryable=True,
                    allow_fallback=True,
                ) from None
            if "AccessDenied" in msg_str or "UnrecognizedClient" in msg_str:
                raise ProviderError(
                    ErrorKind.AUTH_ERROR,
                    f"Bedrock auth denied: {err_name}",
                    provider=self.provider,
                    model_id=self.model_id,
                ) from None
            raise ProviderError(
                ErrorKind.OUTAGE,
                f"Bedrock error: {err_name}",
                provider=self.provider,
                model_id=self.model_id,
                retryable=True,
                allow_fallback=True,
            ) from None

        out_blocks = body.get("output", {}).get("message", {}).get("content") or []
        texts: list[str] = []
        calls: list[ToolCall] = []
        for blk in out_blocks:
            if "text" in blk:
                texts.append(str(blk["text"]))
            if "toolUse" in blk:
                tu = blk["toolUse"]
                calls.append(
                    ToolCall(
                        call_id=str(tu.get("toolUseId") or uuid4()),
                        name=str(tu.get("name", "")),
                        arguments=dict(tu.get("input") or {}),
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

    async def stream(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> AsyncIterator[StreamEvent]:
        resp = await self.generate(
            system_prompt=system_prompt,
            messages=messages,
            tools=tools,
            config=config,
        )
        if resp.text:
            yield StreamEvent(kind="text_delta", text=resp.text)
        for tc in resp.tool_calls:
            yield StreamEvent(kind="tool_call", tool_call=tc)
        yield StreamEvent(kind="usage", usage=resp.usage)
        yield StreamEvent(kind="done")


class MockAdapter:
    """Zero-cost deterministic adapter for offline harness verification."""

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
        if not self._queue:
            return ProviderResponse(
                provider=self.provider,
                model_id=self.model_id,
                text="Ready to help with your Twiggy order.",
                usage=TokenUsage(input_tokens=100, output_tokens=20),
            )
        nxt = self._queue.pop(0)
        if isinstance(nxt, ProviderError):
            raise nxt
        return nxt

    async def stream(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> AsyncIterator[StreamEvent]:
        resp = await self.generate(
            system_prompt=system_prompt,
            messages=messages,
            tools=tools,
            config=config,
        )
        if resp.text:
            yield StreamEvent(kind="text_delta", text=resp.text)
        yield StreamEvent(kind="done")


def bedrock_text_adapters(
    *,
    region: str = "us-east-1",
    primary_model_id: str = BEDROCK_PRIMARY_MODEL,
    secondary_model_id: str = BEDROCK_SECONDARY_MODEL,
) -> dict[ModelRole, ModelAdapter]:
    """Build the approved Amazon Bedrock text adapters (Nova 2 Lite + Claude Haiku 4.5)."""
    return {
        ModelRole.PRIMARY: BedrockConverseAdapter(
            model_id=primary_model_id, region=region
        ),
        ModelRole.SECONDARY: BedrockConverseAdapter(
            model_id=secondary_model_id, region=region
        ),
    }
