"""Unified OpenAI/Anthropic/SystemOne LLM client backed directly by ``norma.llm``."""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from norma.core.errors import ProviderError
from norma.core.types import ChatMessage, UsageRecord
from norma.llm import (
    AsyncAnthropicProvider,
    AsyncOpenAICompatibleProvider,
    SQLiteUsageLedger,
)
from norma.storage.sqlite import SQLiteBackend

from llm_benchmark.api.retry import with_retry
from llm_benchmark.config import ModelConfig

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
    """Async benchmark client powered directly by ``norma.llm`` providers.

    Supports OpenAI-compatible Chat Completions (text, multimodal vision, multi-turn
    tool calling, structured JSON schema, thinking controls), Anthropic Messages API,
    and SystemOne structured decision calls, with optional Norma SQLite usage ledger.
    """

    def __init__(
        self,
        model_config: ModelConfig,
        *,
        ledger_db: Path | str | None = None,
        namespace: str = "llm-bench",
    ):
        self._config = model_config
        self._namespace = namespace
        self._client: httpx.AsyncClient | None = None
        self._provider: AsyncAnthropicProvider | AsyncOpenAICompatibleProvider | None = None
        self._ledger_db_path = Path(ledger_db) if ledger_db else None
        self._norma_db: SQLiteBackend | None = None
        self._norma_ledger: SQLiteUsageLedger | None = None

    @property
    def backend(self) -> str:
        """Report the active transport backend (always ``norma``)."""
        return "norma"

    def _ensure_ledger(self) -> SQLiteUsageLedger | None:
        if self._norma_ledger is not None or not self._ledger_db_path:
            return self._norma_ledger
        self._ledger_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._norma_db = SQLiteBackend(self._ledger_db_path)
        self._norma_ledger = SQLiteUsageLedger(self._norma_db)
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
        if ledger is None:
            return
        ledger.record(
            UsageRecord(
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

    async def _ensure_provider(self) -> AsyncAnthropicProvider | AsyncOpenAICompatibleProvider:
        if self._provider is not None and self._client is not None and not self._client.is_closed:
            return self._provider
        if self._config.provider == "anthropic":
            self._provider = AsyncAnthropicProvider(
                api_key=self._config.api_key,
                base_url=derive_anthropic_base_url(self._config.base_url),
                timeout_s=self._config.timeout,
                trust_env=self._config.trust_env,
            )
        else:
            self._provider = AsyncOpenAICompatibleProvider(
                base_url=self._config.base_url.rstrip("/"),
                api_key=self._config.api_key,
                timeout_s=self._config.timeout,
                trust_env=self._config.trust_env,
            )
        self._client = self._provider._client
        return self._provider

    async def _ensure_client(self) -> httpx.AsyncClient:
        provider = await self._ensure_provider()
        return provider._client

    async def close(self) -> None:
        if self._provider is not None:
            await self._provider.aclose()
            self._provider = None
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

    @staticmethod
    def _unwrap_provider_error(exc: ProviderError) -> None:
        if isinstance(exc.response, httpx.Response):
            exc.response.raise_for_status()
        if isinstance(exc.__cause__, httpx.HTTPError):
            raise exc.__cause__ from exc
        raise exc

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
        provider = await self._ensure_provider()
        norma_msgs = [
            ChatMessage(
                role=str(m["role"]),  # type: ignore[arg-type]
                content=m.get("content"),
                name=m.get("name"),
                tool_call_id=m.get("tool_call_id"),
                tool_calls=m.get("tool_calls"),
                reasoning_content=m.get("reasoning_content"),
            )
            for m in messages
        ]

        async def _norma_request():
            try:
                if isinstance(provider, AsyncAnthropicProvider):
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
            except ProviderError as exc:
                self._unwrap_provider_error(exc)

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

    async def systemone(
        self,
        state: Any,
        questions: Mapping[str, Mapping[str, Any]],
        *,
        model: str = "decision-model",
    ) -> DecisionAPIResponse:
        """Invoke a System-1 structured decision endpoint (``POST /systemone``)."""
        start = time.perf_counter()
        provider = await self._ensure_provider()
        if not isinstance(provider, AsyncOpenAICompatibleProvider):
            raise TypeError("systemone requires an OpenAI-compatible provider")
        try:
            dec = await provider.complete_systemone(state, questions, model=model)
        except ProviderError as exc:
            self._unwrap_provider_error(exc)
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

    async def models(self) -> dict[str, Any]:
        """Read model metadata without triggering generation."""
        provider = await self._ensure_provider()
        if not isinstance(provider, AsyncOpenAICompatibleProvider):
            raise TypeError("models listing requires an OpenAI-compatible provider")
        try:
            items = await provider.list_models()
        except ProviderError as exc:
            self._unwrap_provider_error(exc)
        return {"data": items}
