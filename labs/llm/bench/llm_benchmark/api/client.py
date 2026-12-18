"""Unified OpenAI/Anthropic/SystemOne LLM client backed by ``norma.llm`` when installed."""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from llm_benchmark.api.retry import with_retry
from llm_benchmark.config import ModelConfig

try:
    from norma.core.errors import ProviderError as _NormaProviderError
    from norma.core.types import ChatMessage as _NormaChatMessage
    from norma.core.types import UsageRecord as _NormaUsageRecord
    from norma.llm.cache import SQLiteLLMCache as _NormaCache
    from norma.llm.client import (
        AsyncAnthropicProvider as _NormaAsyncAnthropic,
    )
    from norma.llm.client import (
        AsyncOpenAICompatibleProvider as _NormaAsyncOpenAI,
    )
    from norma.llm.ledger import SQLiteUsageLedger as _NormaLedger
    from norma.storage.sqlite import SQLiteBackend as _NormaSQLite

    NORMA_AVAILABLE = True
except ImportError:  # pragma: no cover - bare CI without sibling norma package
    _NormaProviderError = None  # type: ignore[assignment]
    _NormaChatMessage = None  # type: ignore[assignment]
    _NormaUsageRecord = None  # type: ignore[assignment]
    _NormaCache = None  # type: ignore[assignment]
    _NormaAsyncAnthropic = None  # type: ignore[assignment]
    _NormaAsyncOpenAI = None  # type: ignore[assignment]
    _NormaLedger = None  # type: ignore[assignment]
    _NormaSQLite = None  # type: ignore[assignment]
    NORMA_AVAILABLE = False

# Sentinel for "inherit value from ModelConfig".
_UNSET: Any = object()


@dataclass
class APIResponse:
    """Result of a single API call."""

    text: str
    """The model's response text."""

    token_usage: int
    """Total tokens used (prompt + completion)."""

    latency_ms: float
    """Total request latency in milliseconds."""

    finish_reason: str = "stop"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    image_tokens: int = 0
    reasoning_content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    cache_hit: bool = False
    timings: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class DecisionAPIResponse:
    """Result of a System-1 ``/systemone`` structured decision call."""

    model: str
    answers: dict[str, Any]
    input_tokens: int
    latency_ms: float
    server_latency_ms: float | None = None
    request_id: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


def derive_anthropic_base_url(openai_base_url: str) -> str:
    """Derive a companion Anthropic-compatible base URL from an OpenAI base URL."""
    stripped = openai_base_url.rstrip("/")
    if "/compatible-mode" in stripped:
        return stripped.split("/compatible-mode", 1)[0] + "/apps/anthropic"
    if stripped.endswith("/apps/anthropic"):
        return stripped
    return stripped


class LLMClient:
    """Async HTTP client delegating to ``norma.llm`` providers when available.

    Supports OpenAI-compatible Chat Completions (text, multimodal vision, tool calling,
    structured JSON schema, thinking controls), Anthropic Messages API, and SystemOne
    structured decision calls, with optional Norma SQLite usage ledger recording.
    """

    def __init__(
        self,
        model_config: ModelConfig,
        *,
        ledger_db: Path | str | None = None,
        namespace: str = "llm-bench",
        use_norma: bool = True,
    ):
        self._config = model_config
        self._use_norma = bool(use_norma and NORMA_AVAILABLE)
        self._namespace = namespace
        self._client: httpx.AsyncClient | None = None
        self._norma_provider: Any = None
        self._ledger_db_path = Path(ledger_db) if ledger_db else None
        self._norma_db: Any = None
        self._norma_ledger: Any = None

    @property
    def backend(self) -> str:
        """Report whether transport is powered by ``norma`` or fallback ``httpx``."""
        return "norma" if self._use_norma else "httpx"

    def _ensure_ledger(self) -> Any:
        if self._norma_ledger is not None or not self._ledger_db_path or not NORMA_AVAILABLE:
            return self._norma_ledger
        self._ledger_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._norma_db = _NormaSQLite(self._ledger_db_path)
        self._norma_ledger = _NormaLedger(self._norma_db)
        return self._norma_ledger

    def _record_usage(
        self,
        *,
        model: str,
        provider: str,
        operation: str,
        prompt_tokens: int,
        completion_tokens: int,
        cached_tokens: int,
        latency_ms: float,
        status: str,
    ) -> None:
        ledger = self._ensure_ledger()
        if ledger is None or _NormaUsageRecord is None:
            return
        ledger.record(
            _NormaUsageRecord(
                usage_id=f"u-{uuid.uuid4().hex[:12]}",
                namespace=self._namespace,
                provider=provider,
                model=model,
                operation=operation,  # type: ignore[arg-type]
                input_tokens=prompt_tokens,
                output_tokens=completion_tokens,
                cached_input_tokens=cached_tokens,
                latency_ms=latency_ms,
                status=status,  # type: ignore[arg-type]
            )
        )

    async def _ensure_provider(self) -> Any:
        if self._norma_provider is not None and not self._norma_provider._client.is_closed:
            return self._norma_provider
        if self._config.provider == "anthropic":
            self._norma_provider = _NormaAsyncAnthropic(
                api_key=self._config.api_key,
                base_url=derive_anthropic_base_url(self._config.base_url),
                timeout_s=self._config.timeout,
                trust_env=self._config.trust_env,
            )
        else:
            self._norma_provider = _NormaAsyncOpenAI(
                base_url=self._config.base_url.rstrip("/"),
                api_key=self._config.api_key,
                timeout_s=self._config.timeout,
                trust_env=self._config.trust_env,
            )
        self._client = self._norma_provider._client
        return self._norma_provider

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._use_norma:
            provider = await self._ensure_provider()
            return provider._client
        if self._client is None or self._client.is_closed:
            headers = {"Content-Type": "application/json"}
            if self._config.provider == "anthropic":
                headers["x-api-key"] = self._config.api_key
                headers["anthropic-version"] = "2023-06-01"
                base_url = derive_anthropic_base_url(self._config.base_url)
            else:
                if self._config.api_key:
                    headers["Authorization"] = f"Bearer {self._config.api_key}"
                base_url = self._config.base_url.rstrip("/")
            self._client = httpx.AsyncClient(
                base_url=base_url,
                timeout=httpx.Timeout(self._config.timeout),
                trust_env=self._config.trust_env,
                headers=headers,
            )
        return self._client

    async def close(self) -> None:
        if self._norma_provider is not None:
            await self._norma_provider.aclose()
            self._norma_provider = None
            self._client = None
        elif self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None
        if self._norma_db is not None:
            self._norma_db.close()
            self._norma_db = None
            self._norma_ledger = None

    def _effective_temperature(self, model_name: str, temperature: Any) -> float | None:
        resolved = self._config.temperature if temperature is _UNSET else temperature
        if model_name.strip().lower() == "auto":
            return None
        return resolved

    def _effective_extra_body(self, extra_body: Mapping[str, Any] | None) -> dict[str, Any] | None:
        merged: dict[str, Any] = dict(self._config.extra_body)
        if self._config.enable_thinking is not None:
            merged.setdefault("enable_thinking", self._config.enable_thinking)
        if extra_body:
            merged.update(extra_body)
        return merged or None

    async def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = _UNSET,
        max_tokens: int | None = None,
        seed: int | None = _UNSET,
        reasoning_effort: str | None = _UNSET,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: Any = None,
        response_format: Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> APIResponse:
        """Send a chat completion request (OpenAI or Anthropic protocol)."""
        target_model = model or self._config.name
        eff_temp = self._effective_temperature(target_model, temperature)
        eff_max_tokens = max_tokens if max_tokens is not None else self._config.max_tokens
        eff_seed = self._config.seed if seed is _UNSET else seed
        eff_effort = (
            self._config.reasoning_effort if reasoning_effort is _UNSET else reasoning_effort
        )
        eff_extra = self._effective_extra_body(extra_body)

        start = time.perf_counter()

        if self._use_norma:
            provider = await self._ensure_provider()
            norma_msgs = [
                _NormaChatMessage(role=str(m["role"]), content=m["content"])  # type: ignore[arg-type]
                for m in messages
            ]

            async def _norma_request():
                try:
                    if self._config.provider == "anthropic":
                        return await provider.complete(
                            norma_msgs,
                            model=target_model,
                            temperature=eff_temp,
                            max_tokens=eff_max_tokens,
                            extra_body=eff_extra,
                        )
                    return await provider.complete(
                        norma_msgs,
                        model=target_model,
                        temperature=eff_temp,
                        max_tokens=eff_max_tokens,
                        seed=eff_seed,
                        reasoning_effort=eff_effort,
                        tools=tools,
                        tool_choice=tool_choice,
                        response_format=response_format,
                        extra_body=eff_extra,
                    )
                except _NormaProviderError as exc:  # type: ignore[misc]
                    if isinstance(exc.response, httpx.Response):
                        exc.response.raise_for_status()
                    if isinstance(exc.__cause__, httpx.HTTPError):
                        raise exc.__cause__ from exc
                    raise

            try:
                resp = await with_retry(_norma_request, max_retries=self._config.max_retries)
            except Exception:
                self._record_usage(
                    model=target_model,
                    provider=provider.provider_name,
                    operation="chat",
                    prompt_tokens=0,
                    completion_tokens=0,
                    cached_tokens=0,
                    latency_ms=(time.perf_counter() - start) * 1000.0,
                    status="error",
                )
                raise

            latency_ms = (time.perf_counter() - start) * 1000.0
            raw = resp.raw or {}
            usage = raw.get("usage") or {}
            prompt_details = usage.get("prompt_tokens_details") or {}
            total_tokens = int(usage.get("total_tokens", resp.input_tokens + resp.output_tokens))
            api_resp = APIResponse(
                text=resp.content,
                token_usage=total_tokens,
                latency_ms=latency_ms,
                finish_reason=resp.finish_reason or "unknown",
                prompt_tokens=resp.input_tokens,
                completion_tokens=resp.output_tokens,
                reasoning_tokens=resp.reasoning_tokens,
                cached_tokens=resp.cached_input_tokens,
                image_tokens=int(prompt_details.get("image_tokens", 0)),
                reasoning_content=resp.reasoning_content,
                tool_calls=list(resp.tool_calls),
                model=resp.model,
                cache_hit=resp.cache_hit,
                timings=raw.get("timings") or {},
                raw=raw,
            )
            self._record_usage(
                model=api_resp.model or target_model,
                provider=provider.provider_name,
                operation="chat",
                prompt_tokens=api_resp.prompt_tokens,
                completion_tokens=api_resp.completion_tokens,
                cached_tokens=api_resp.cached_tokens,
                latency_ms=latency_ms,
                status="ok",
            )
            return api_resp

        # Bare-CI httpx fallback when sibling `norma` package is not installed.
        client = await self._ensure_client()
        if self._config.provider == "anthropic":
            system_parts = [str(m["content"]) for m in messages if m["role"] == "system"]
            anth_msgs = [
                {
                    "role": "assistant" if m["role"] == "assistant" else "user",
                    "content": m["content"],
                }
                for m in messages
                if m["role"] != "system"
            ]
            payload: dict[str, Any] = {
                "model": target_model,
                "messages": anth_msgs,
                "max_tokens": eff_max_tokens or 1024,
            }
            if eff_temp is not None:
                payload["temperature"] = eff_temp
            if system_parts:
                payload["system"] = "\n\n".join(system_parts)
            if eff_extra:
                payload.update(eff_extra)

            async def _anth_request():
                response = await client.post("/v1/messages", json=payload)
                response.raise_for_status()
                return response.json()

            data = await with_retry(_anth_request, max_retries=self._config.max_retries)
            latency_ms = (time.perf_counter() - start) * 1000.0
            blocks = data.get("content") or []
            text = "".join(
                str(b.get("text", ""))
                for b in blocks
                if isinstance(b, dict) and b.get("type") == "text"
            )
            thinking = "".join(
                str(b.get("thinking", ""))
                for b in blocks
                if isinstance(b, dict) and b.get("type") == "thinking"
            )
            usage = data.get("usage") or {}
            in_tok = int(usage.get("input_tokens", 0))
            out_tok = int(usage.get("output_tokens", 0))
            return APIResponse(
                text=text,
                token_usage=in_tok + out_tok,
                latency_ms=latency_ms,
                finish_reason=str(data.get("stop_reason") or "unknown"),
                prompt_tokens=in_tok,
                completion_tokens=out_tok,
                cached_tokens=int(usage.get("cache_read_input_tokens", 0)),
                reasoning_content=thinking,
                model=str(data.get("model", target_model)),
                raw=data,
            )

        payload = {
            "model": target_model,
            "messages": [dict(m) for m in messages],
            "max_tokens": eff_max_tokens,
        }
        if eff_temp is not None:
            payload["temperature"] = eff_temp
        if eff_seed is not None:
            payload["seed"] = eff_seed
        if eff_effort is not None:
            payload["reasoning_effort"] = eff_effort
        if tools is not None:
            payload["tools"] = [dict(t) for t in tools]
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if response_format is not None:
            payload["response_format"] = dict(response_format)
        if eff_extra:
            payload.update(eff_extra)

        async def _openai_request():
            response = await client.post("/chat/completions", json=payload)
            response.raise_for_status()
            return response.json()

        data = await with_retry(_openai_request, max_retries=self._config.max_retries)
        latency_ms = (time.perf_counter() - start) * 1000.0
        choice = data["choices"][0]
        msg = choice.get("message") or {}
        raw_content = msg.get("content")
        if raw_content is not None and not isinstance(raw_content, str):
            raise ValueError("API message.content is not a string")
        text = raw_content or ""
        usage = data.get("usage") or {}
        prompt_details = usage.get("prompt_tokens_details") or {}
        completion_details = usage.get("completion_tokens_details") or {}
        in_tok = int(usage.get("prompt_tokens", 0))
        out_tok = int(usage.get("completion_tokens", 0))
        return APIResponse(
            text=text,
            token_usage=int(usage.get("total_tokens", in_tok + out_tok)),
            latency_ms=latency_ms,
            finish_reason=str(choice.get("finish_reason") or "unknown"),
            prompt_tokens=in_tok,
            completion_tokens=out_tok,
            reasoning_tokens=int(completion_details.get("reasoning_tokens", 0)),
            cached_tokens=int(prompt_details.get("cached_tokens", 0)),
            image_tokens=int(prompt_details.get("image_tokens", 0)),
            reasoning_content=str(msg.get("reasoning_content") or ""),
            tool_calls=list(msg.get("tool_calls") or []),
            model=str(data.get("model", target_model)),
            timings=data.get("timings") or {},
            raw=data,
        )

    async def systemone(
        self,
        state: Any,
        questions: Mapping[str, Mapping[str, Any]],
        *,
        model: str = "decision-model",
    ) -> DecisionAPIResponse:
        """Invoke a System-1 structured decision endpoint (``POST /systemone``)."""
        start = time.perf_counter()
        if self._use_norma:
            provider = await self._ensure_provider()
            try:
                dec = await provider.complete_systemone(state, questions, model=model)
            except _NormaProviderError as exc:  # type: ignore[misc]
                if isinstance(exc.response, httpx.Response):
                    exc.response.raise_for_status()
                if isinstance(exc.__cause__, httpx.HTTPError):
                    raise exc.__cause__ from exc
                raise
            latency_ms = (time.perf_counter() - start) * 1000.0
            self._record_usage(
                model=dec.model,
                provider=provider.provider_name,
                operation="chat",
                prompt_tokens=dec.input_tokens,
                completion_tokens=0,
                cached_tokens=0,
                latency_ms=latency_ms,
                status="ok",
            )
            return DecisionAPIResponse(
                model=dec.model,
                answers=dec.answers,
                input_tokens=dec.input_tokens,
                latency_ms=latency_ms,
                server_latency_ms=dec.server_latency_ms,
                request_id=dec.request_id,
                raw=dec.raw,
            )

        client = await self._ensure_client()
        response = await client.post(
            "/systemone",
            json={
                "model": model,
                "state": state,
                "questions": {k: dict(v) for k, v in questions.items()},
            },
        )
        response.raise_for_status()
        data = response.json()
        latency_ms = (time.perf_counter() - start) * 1000.0
        usage = data.get("usage") or {}
        server_lat = data.get("latency_ms")
        return DecisionAPIResponse(
            model=str(data.get("model", model)),
            answers=dict(data.get("answers") or {}),
            input_tokens=int(usage.get("input_tokens", 0)),
            latency_ms=latency_ms,
            server_latency_ms=float(server_lat) if server_lat is not None else None,
            request_id=str(data.get("request_id") or ""),
            raw=data,
        )

    async def models(self) -> dict[str, Any]:
        """Read model metadata without triggering generation."""
        if self._use_norma:
            provider = await self._ensure_provider()
            try:
                items = await provider.list_models()
            except _NormaProviderError as exc:  # type: ignore[misc]
                if isinstance(exc.response, httpx.Response):
                    exc.response.raise_for_status()
                if isinstance(exc.__cause__, httpx.HTTPError):
                    raise exc.__cause__ from exc
                raise
            return {"data": items}
        client = await self._ensure_client()
        response = await client.get("/models")
        response.raise_for_status()
        return response.json()
