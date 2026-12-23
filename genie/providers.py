"""Unified provider-independent LLM adapters for Gemini 3.8 Flash, Kimi K3.1 Pro, and GPT-6 Luna."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from time import perf_counter
from typing import Any, Protocol
from uuid import uuid4

import httpx

from genie.resilience import reconstruct_messages_for_provider
from genie.schemas import (
    ErrorKind,
    GenerationConfig,
    Message,
    ProviderError,
    ProviderKind,
    ProviderResponse,
    ReasoningEffort,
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


def _classify_http_status(
    status: int, provider: ProviderKind, model_id: str, detail: str
) -> ProviderError:
    if status == 429:
        return ProviderError(
            ErrorKind.RATE_LIMIT,
            f"Rate limited ({status}): {detail}",
            provider=provider,
            model_id=model_id,
            status_code=status,
            retryable=True,
            allow_fallback=True,
        )
    if status in (401, 403):
        return ProviderError(
            ErrorKind.AUTH_ERROR,
            f"Authentication/authorization error ({status}): {detail}",
            provider=provider,
            model_id=model_id,
            status_code=status,
        )
    if status in (408, 504):
        return ProviderError(
            ErrorKind.TIMEOUT,
            f"Provider timeout ({status}): {detail}",
            provider=provider,
            model_id=model_id,
            status_code=status,
            retryable=True,
            allow_fallback=True,
        )
    if status >= 500:
        return ProviderError(
            ErrorKind.OUTAGE,
            f"Provider outage ({status}): {detail}",
            provider=provider,
            model_id=model_id,
            status_code=status,
            retryable=True,
            allow_fallback=True,
        )
    return ProviderError(
        ErrorKind.INVALID_OUTPUT,
        f"Provider rejected request ({status}): {detail}",
        provider=provider,
        model_id=model_id,
        status_code=status,
        retryable=False,
        allow_fallback=True,
    )


class OpenAICompatibleAdapter:
    """Adapter for OpenAI (gpt-6-luna), Moonshot (kimi-k3.1-pro), and OpenRouter."""

    def __init__(
        self,
        *,
        provider: ProviderKind,
        model_id: str,
        base_url: str,
        api_key: str,
        extra_headers: dict[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.provider = provider
        self.model_id = model_id
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._extra_headers = extra_headers or {}
        self._http = http_client

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            **self._extra_headers,
        }

    def _build_payload(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
        stream: bool,
    ) -> dict[str, Any]:
        safe_msgs = reconstruct_messages_for_provider(messages, self.provider)
        wire_msgs: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for msg in safe_msgs:
            if msg.role == "user":
                wire_msgs.append({"role": "user", "content": msg.text})
            elif msg.role == "assistant":
                entry: dict[str, Any] = {"role": "assistant"}
                if msg.text:
                    entry["content"] = msg.text
                if msg.tool_calls:
                    entry["tool_calls"] = [
                        {
                            "id": tc.call_id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(
                                    tc.arguments, separators=(",", ":")
                                ),
                            },
                        }
                        for tc in msg.tool_calls
                    ]
                wire_msgs.append(entry)
            elif msg.role == "tool":
                for tr in msg.tool_results:
                    wire_msgs.append(
                        {
                            "role": "tool",
                            "tool_call_id": tr.call_id,
                            "name": tr.name,
                            "content": json.dumps(tr.payload, separators=(",", ":")),
                        }
                    )

        payload: dict[str, Any] = {
            "model": self.model_id,
            "messages": wire_msgs,
            "max_tokens": config.max_output_tokens,
            "temperature": config.temperature,
            "stream": stream,
        }
        if config.reasoning_effort != ReasoningEffort.NONE:
            payload["reasoning_effort"] = config.reasoning_effort.value
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                    },
                }
                for t in tools
            ]
            payload["tool_choice"] = "auto"
        return payload

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> ProviderResponse:
        t0 = perf_counter()
        payload = self._build_payload(
            system_prompt=system_prompt,
            messages=messages,
            tools=tools,
            config=config,
            stream=False,
        )
        client = self._http or httpx.AsyncClient(timeout=config.timeout_seconds)
        owns_client = self._http is None
        try:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
                timeout=config.timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                ErrorKind.TIMEOUT,
                f"Request timed out: {exc}",
                provider=self.provider,
                model_id=self.model_id,
                retryable=True,
                allow_fallback=True,
            ) from None
        except httpx.HTTPError as exc:
            raise ProviderError(
                ErrorKind.OUTAGE,
                f"Transport error: {type(exc).__name__}",
                provider=self.provider,
                model_id=self.model_id,
                retryable=True,
                allow_fallback=True,
            ) from None
        finally:
            if owns_client:
                await client.aclose()

        if resp.status_code >= 400:
            raise _classify_http_status(
                resp.status_code, self.provider, self.model_id, resp.text[:200]
            )
        try:
            body = resp.json()
            choice = body["choices"][0]
            msg = choice["message"]
        except (ValueError, KeyError, IndexError) as exc:
            raise ProviderError(
                ErrorKind.INVALID_OUTPUT,
                f"Malformed provider JSON: {exc}",
                provider=self.provider,
                model_id=self.model_id,
                allow_fallback=True,
            ) from None

        calls: list[ToolCall] = []
        for raw_call in msg.get("tool_calls") or []:
            fn = raw_call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise TypeError("Tool arguments must be a JSON object")
            except (ValueError, TypeError) as exc:
                raise ProviderError(
                    ErrorKind.INVALID_OUTPUT,
                    f"Invalid tool call JSON arguments: {exc}",
                    provider=self.provider,
                    model_id=self.model_id,
                    allow_fallback=True,
                ) from None
            calls.append(
                ToolCall(
                    call_id=str(raw_call.get("id") or uuid4()),
                    name=str(fn.get("name", "")),
                    arguments=args,
                    origin_provider=self.provider,
                )
            )

        raw_usage = body.get("usage") or {}
        prompt_details = raw_usage.get("prompt_tokens_details") or {}
        completion_details = raw_usage.get("completion_tokens_details") or {}
        usage = TokenUsage(
            input_tokens=int(raw_usage.get("prompt_tokens", 0)),
            output_tokens=int(raw_usage.get("completion_tokens", 0)),
            reasoning_tokens=int(completion_details.get("reasoning_tokens", 0)),
            cache_read_tokens=int(prompt_details.get("cached_tokens", 0)),
        )
        return ProviderResponse(
            provider=self.provider,
            model_id=self.model_id,
            text=str(msg.get("content") or ""),
            tool_calls=calls,
            usage=usage,
            finish_reason=str(choice.get("finish_reason") or "stop"),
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


class GeminiAdapter:
    """Adapter for Gemini 3.8 Flash via Google Vertex AI (GCP credits) or Gemini API."""

    def __init__(
        self,
        *,
        provider: ProviderKind = ProviderKind.VERTEX_GEMINI,
        model_id: str = "gemini-3.8-flash",
        project_id: str | None = None,
        location: str = "us-central1",
        access_token_supplier: Callable[[], str] | None = None,
        api_key: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.provider = provider
        self.model_id = model_id
        self.project_id = project_id
        self.location = location
        self._token_supplier = access_token_supplier
        self._api_key = api_key
        self._http = http_client

    def _endpoint(self) -> tuple[str, dict[str, str]]:
        if self.provider == ProviderKind.VERTEX_GEMINI:
            if not self.project_id or not self._token_supplier:
                raise ProviderError(
                    ErrorKind.AUTH_ERROR,
                    "Vertex AI requires GOOGLE_CLOUD_PROJECT and an OAuth token supplier.",
                    provider=self.provider,
                    model_id=self.model_id,
                )
            url = (
                f"https://{self.location}-aiplatform.googleapis.com/v1/"
                f"projects/{self.project_id}/locations/{self.location}/"
                f"publishers/google/models/{self.model_id}:generateContent"
            )
            return url, {
                "Authorization": f"Bearer {self._token_supplier()}",
                "Content-Type": "application/json",
            }
        if not self._api_key:
            raise ProviderError(
                ErrorKind.AUTH_ERROR,
                "Gemini API requires GEMINI_API_KEY.",
                provider=self.provider,
                model_id=self.model_id,
            )
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/"
            f"models/{self.model_id}:generateContent"
        )
        return url, {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
        }

    def _build_payload(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> dict[str, Any]:
        safe_msgs = reconstruct_messages_for_provider(messages, self.provider)
        contents: list[dict[str, Any]] = []
        for msg in safe_msgs:
            if msg.role == "user":
                contents.append({"role": "user", "parts": [{"text": msg.text}]})
            elif msg.role == "assistant":
                parts: list[dict[str, Any]] = []
                if msg.text:
                    parts.append({"text": msg.text})
                for tc in msg.tool_calls:
                    part: dict[str, Any] = {
                        "functionCall": {"name": tc.name, "args": tc.arguments}
                    }
                    # Preserve Gemini thoughtSignature ONLY for same-provider turns.
                    sig = tc.continuation_meta.get("thoughtSignature")
                    if sig and tc.origin_provider == self.provider:
                        part["thoughtSignature"] = sig
                    parts.append(part)
                contents.append({"role": "model", "parts": parts})
            elif msg.role == "tool":
                parts = [
                    {
                        "functionResponse": {
                            "name": tr.name,
                            "response": tr.payload,
                        }
                    }
                    for tr in msg.tool_results
                ]
                contents.append({"role": "user", "parts": parts})

        gen_cfg: dict[str, Any] = {
            "maxOutputTokens": config.max_output_tokens,
            "temperature": config.temperature,
        }
        if config.thinking_budget_tokens is not None:
            gen_cfg["thinkingConfig"] = {
                "thinkingBudget": config.thinking_budget_tokens
            }
        elif config.reasoning_effort == ReasoningEffort.NONE:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
        elif config.reasoning_effort == ReasoningEffort.LOW:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": 512}

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": gen_cfg,
        }
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "parameters": t.input_schema,
                        }
                        for t in tools
                    ]
                }
            ]
        return payload

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[Message],
        tools: list[ToolSpec],
        config: GenerationConfig,
    ) -> ProviderResponse:
        t0 = perf_counter()
        url, headers = self._endpoint()
        payload = self._build_payload(
            system_prompt=system_prompt,
            messages=messages,
            tools=tools,
            config=config,
        )
        client = self._http or httpx.AsyncClient(timeout=config.timeout_seconds)
        owns_client = self._http is None
        try:
            resp = await client.post(
                url, headers=headers, json=payload, timeout=config.timeout_seconds
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                ErrorKind.TIMEOUT,
                f"Gemini request timed out: {exc}",
                provider=self.provider,
                model_id=self.model_id,
                retryable=True,
                allow_fallback=True,
            ) from None
        except httpx.HTTPError as exc:
            raise ProviderError(
                ErrorKind.OUTAGE,
                f"Gemini transport error: {type(exc).__name__}",
                provider=self.provider,
                model_id=self.model_id,
                retryable=True,
                allow_fallback=True,
            ) from None
        finally:
            if owns_client:
                await client.aclose()

        if resp.status_code >= 400:
            raise _classify_http_status(
                resp.status_code, self.provider, self.model_id, resp.text[:200]
            )
        try:
            body = resp.json()
            candidate = body["candidates"][0]
            parts = candidate.get("content", {}).get("parts") or []
        except (ValueError, KeyError, IndexError) as exc:
            raise ProviderError(
                ErrorKind.INVALID_OUTPUT,
                f"Malformed Gemini response: {exc}",
                provider=self.provider,
                model_id=self.model_id,
                allow_fallback=True,
            ) from None

        texts: list[str] = []
        calls: list[ToolCall] = []
        for part in parts:
            if "text" in part and not part.get("thought"):
                texts.append(str(part["text"]))
            if "functionCall" in part:
                fc = part["functionCall"]
                meta: dict[str, Any] = {}
                if "thoughtSignature" in part:
                    meta["thoughtSignature"] = part["thoughtSignature"]
                calls.append(
                    ToolCall(
                        call_id=str(uuid4()),
                        name=str(fc.get("name", "")),
                        arguments=dict(fc.get("args") or {}),
                        origin_provider=self.provider,
                        continuation_meta=meta,
                    )
                )

        um = body.get("usageMetadata") or {}
        usage = TokenUsage(
            input_tokens=int(um.get("promptTokenCount", 0)),
            output_tokens=int(um.get("candidatesTokenCount", 0)),
            reasoning_tokens=int(um.get("thoughtsTokenCount", 0)),
            cache_read_tokens=int(um.get("cachedContentTokenCount", 0)),
        )
        return ProviderResponse(
            provider=self.provider,
            model_id=self.model_id,
            text="".join(texts),
            tool_calls=calls,
            usage=usage,
            finish_reason=str(candidate.get("finishReason") or "STOP"),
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


class BedrockConverseAdapter:
    """Adapter for Amazon Bedrock Converse API (us.moonshotai.kimi-k3.1, global.openai.gpt-6-luna)."""

    def __init__(self, *, model_id: str, region: str = "us-east-1") -> None:
        self.provider = ProviderKind.BEDROCK
        self.model_id = model_id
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
        model_id: str = "mock-model",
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
    primary_model_id: str = "us.amazon.nova-2-lite-v1:0",
    secondary_model_id: str = "global.anthropic.claude-haiku-4-5-20251001-v1:0",
) -> dict[str, ModelAdapter]:
    """Build the approved Amazon Bedrock text adapters (Nova 2 Lite + Claude Haiku 4.5)."""
    primary = BedrockConverseAdapter(model_id=primary_model_id, region=region)
    secondary = BedrockConverseAdapter(model_id=secondary_model_id, region=region)
    return {"fast": primary, "reasoning": primary, "fallback": secondary}
