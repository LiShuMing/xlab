"""Unified OpenAI/Anthropic/SystemOne LLM client backed by ``norma.llm`` with full API tracing."""

from __future__ import annotations

import contextlib
import contextvars
import json
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from norma.core.errors import ProviderError
from norma.core.types import ChatMessage, UsageRecord
from norma.llm import (
    AsyncAnthropicProvider,
    AsyncOpenAICompatibleProvider,
    SQLiteUsageLedger,
)
from norma.llm.client import (
    _build_anthropic_payload,
    _build_openai_chat_payload,
)
from norma.storage.sqlite import SQLiteBackend

from llm_benchmark.api.retry import classify_retry_error, with_retry
from llm_benchmark.api.trace import (
    AttemptTrace,
    AttemptTraceCollector,
    RequestTrace,
    TraceWriter,
    VerificationContract,
    compute_prefix_hashes,
    redact_preview,
    verify_request_trace,
)
from llm_benchmark.config import ModelConfig

# Sentinel for "inherit value from ModelConfig".
_UNSET: Any = object()

# Per-coroutine active attempt collector (concurrency-safe across shared httpx.AsyncClient).
_ACTIVE_COLLECTOR: contextvars.ContextVar[AttemptTraceCollector | None] = contextvars.ContextVar(
    "_llm_bench_active_attempt_collector", default=None
)


async def _httpx_request_hook(request: httpx.Request) -> None:
    """Capture wire payload size and attach httpcore phase trace callback per attempt."""
    collector = _ACTIVE_COLLECTOR.get()
    if collector is None:
        return
    with contextlib.suppress(httpx.RequestNotRead):
        collector.record_request_bytes(len(request.content))
    request.extensions["trace"] = collector.on_httpcore_event


async def _httpx_response_hook(response: httpx.Response) -> None:
    """Capture HTTP status, server request ID, rate-limit headers, and TTFB timestamp."""
    collector = _ACTIVE_COLLECTOR.get()
    if collector is None:
        return
    collector.record_response_headers(response.status_code, response.headers)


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
    trace: RequestTrace | None = None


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


def _count_images(messages: Sequence[Mapping[str, Any]]) -> int:
    count = 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            for blk in content:
                if isinstance(blk, Mapping) and blk.get("type") in {"image_url", "image"}:
                    count += 1
    return count


def _merge_streamed_tool_calls(
    acc: dict[int, dict[str, Any]], deltas: Sequence[Mapping[str, Any]]
) -> None:
    """Merge OpenAI incremental ``delta.tool_calls`` chunks by index."""
    for item in deltas:
        idx = int(item.get("index", 0))
        slot = acc.setdefault(
            idx,
            {
                "id": "",
                "type": "function",
                "function": {"name": "", "arguments": ""},
            },
        )
        if item.get("id"):
            slot["id"] = str(item["id"])
        if item.get("type"):
            slot["type"] = str(item["type"])
        fn = item.get("function")
        if isinstance(fn, Mapping):
            if fn.get("name"):
                slot["function"]["name"] += str(fn["name"])
            if fn.get("arguments"):
                slot["function"]["arguments"] += str(fn["arguments"])


class LLMClient:
    """Async benchmark client powered directly by ``norma.llm`` providers.

    Supports OpenAI-compatible Chat Completions (sync & SSE streaming, multimodal vision,
    multi-turn tool calling, structured JSON schema, thinking controls), Anthropic Messages
    API, SystemOne structured decision calls, Norma SQLite usage ledger, httpcore wire
    timing hooks, per-attempt retry traces, 6-layer RequestVerifier, and ``trace.jsonl`` sink.
    """

    def __init__(
        self,
        model_config: ModelConfig,
        *,
        ledger_db: Path | str | None = None,
        trace_jsonl: Path | str | None = None,
        namespace: str = "llm-bench",
    ):
        self._config = model_config
        self._namespace = namespace
        self._client: httpx.AsyncClient | None = None
        self._provider: AsyncAnthropicProvider | AsyncOpenAICompatibleProvider | None = None
        self._ledger_db_path = Path(ledger_db) if ledger_db else None
        self._norma_db: SQLiteBackend | None = None
        self._norma_ledger: SQLiteUsageLedger | None = None
        self._trace_writer = TraceWriter(trace_jsonl) if trace_jsonl else None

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

    def _attach_trace_hooks(self, client: httpx.AsyncClient) -> None:
        req_hooks = client.event_hooks.setdefault("request", [])
        if _httpx_request_hook not in req_hooks:
            req_hooks.append(_httpx_request_hook)
        resp_hooks = client.event_hooks.setdefault("response", [])
        if _httpx_response_hook not in resp_hooks:
            resp_hooks.append(_httpx_response_hook)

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
        self._attach_trace_hooks(self._client)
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

    async def _stream_openai_chat(
        self,
        provider: AsyncOpenAICompatibleProvider,
        payload: dict[str, Any],
        collector: AttemptTraceCollector,
        *,
        target_model: str,
    ) -> dict[str, Any]:
        """Execute streaming OpenAI chat completion and capture per-phase SSE timestamps."""
        stream_payload = dict(payload)
        stream_payload["stream"] = True
        stream_payload.setdefault("stream_options", {"include_usage": True})

        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        tc_acc: dict[int, dict[str, Any]] = {}
        finish_reason = "unknown"
        returned_model = target_model
        usage: dict[str, Any] = {}
        timings: dict[str, Any] = {}

        async with provider._client.stream(
            "POST", "/chat/completions", json=stream_payload
        ) as resp:
            if resp.status_code >= 400:
                await resp.aread()
                resp.raise_for_status()
            async for raw_line in resp.aiter_lines():
                line = raw_line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                if chunk.get("model"):
                    returned_model = str(chunk["model"])
                if isinstance(chunk.get("usage"), dict):
                    usage = chunk["usage"]
                if isinstance(chunk.get("timings"), dict):
                    timings = chunk["timings"]
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                ch0 = choices[0]
                if ch0.get("finish_reason"):
                    finish_reason = str(ch0["finish_reason"])
                delta = ch0.get("delta") or {}
                r_delta = delta.get("reasoning_content") or delta.get("reasoning")
                if r_delta:
                    collector.mark_reasoning_chunk()
                    reasoning_parts.append(str(r_delta))
                c_delta = delta.get("content")
                if c_delta:
                    collector.mark_answer_chunk()
                    text_parts.append(str(c_delta))
                tc_deltas = delta.get("tool_calls")
                if tc_deltas:
                    collector.mark_answer_chunk()
                    _merge_streamed_tool_calls(tc_acc, tc_deltas)

        collector.mark_stream_end()
        prompt_details = usage.get("prompt_tokens_details") or {}
        comp_details = usage.get("completion_tokens_details") or {}
        in_tok = int(usage.get("prompt_tokens", 0) or 0)
        out_tok = int(usage.get("completion_tokens", 0) or 0)
        reas_tok = int(comp_details.get("reasoning_tokens", 0) or 0)
        cached_tok = int(prompt_details.get("cached_tokens", 0) or 0)
        image_tok = int(prompt_details.get("image_tokens", 0) or 0)
        return {
            "text": "".join(text_parts),
            "reasoning_content": "".join(reasoning_parts),
            "tool_calls": [tc_acc[k] for k in sorted(tc_acc)],
            "finish_reason": finish_reason,
            "model": returned_model,
            "prompt_tokens": in_tok,
            "completion_tokens": out_tok,
            "reasoning_tokens": reas_tok,
            "cached_tokens": cached_tok,
            "image_tokens": image_tok,
            "total_tokens": int(usage.get("total_tokens", in_tok + out_tok) or (in_tok + out_tok)),
            "timings": timings,
            "raw": {"usage": usage, "model": returned_model, "streamed": True},
        }

    async def _stream_anthropic_chat(
        self,
        provider: AsyncAnthropicProvider,
        payload: dict[str, Any],
        collector: AttemptTraceCollector,
        *,
        target_model: str,
    ) -> dict[str, Any]:
        """Execute streaming Anthropic Messages request and capture SSE phase timestamps."""
        stream_payload = dict(payload)
        stream_payload["stream"] = True

        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        finish_reason = "unknown"
        returned_model = target_model
        in_tok = 0
        out_tok = 0
        cached_tok = 0

        async with provider._client.stream("POST", "/v1/messages", json=stream_payload) as resp:
            if resp.status_code >= 400:
                await resp.aread()
                resp.raise_for_status()
            async for raw_line in resp.aiter_lines():
                line = raw_line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    ev = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                ev_type = ev.get("type")
                if ev_type == "message_start":
                    msg = ev.get("message") or {}
                    if msg.get("model"):
                        returned_model = str(msg["model"])
                    u = msg.get("usage") or {}
                    in_tok = int(u.get("input_tokens", in_tok) or in_tok)
                    cached_tok = int(u.get("cache_read_input_tokens", cached_tok) or cached_tok)
                elif ev_type == "content_block_delta":
                    delta = ev.get("delta") or {}
                    dtype = delta.get("type")
                    if dtype == "thinking_delta" and delta.get("thinking"):
                        collector.mark_reasoning_chunk()
                        reasoning_parts.append(str(delta["thinking"]))
                    elif dtype == "text_delta" and delta.get("text"):
                        collector.mark_answer_chunk()
                        text_parts.append(str(delta["text"]))
                elif ev_type == "message_delta":
                    delta = ev.get("delta") or {}
                    if delta.get("stop_reason"):
                        finish_reason = str(delta["stop_reason"])
                    u = ev.get("usage") or {}
                    if u.get("output_tokens") is not None:
                        out_tok = int(u["output_tokens"])

        collector.mark_stream_end()
        return {
            "text": "".join(text_parts),
            "reasoning_content": "".join(reasoning_parts),
            "tool_calls": [],
            "finish_reason": finish_reason,
            "model": returned_model,
            "prompt_tokens": in_tok,
            "completion_tokens": out_tok,
            "reasoning_tokens": 0,
            "cached_tokens": cached_tok,
            "image_tokens": 0,
            "total_tokens": in_tok + out_tok,
            "timings": {},
            "raw": {"model": returned_model, "streamed": True},
        }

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
        stream: bool = False,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
        turn_idx: int | None = None,
        label: str = "",
        verification_contract: VerificationContract | None = None,
    ) -> APIResponse:
        """Send a chat completion request (sync or SSE streaming) with full API tracing."""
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

        prefix_sha, messages_sha = compute_prefix_hashes(messages)
        endpoint_host = urlparse(self._config.base_url).netloc or self._config.base_url
        rf_type = (
            str(response_format.get("type", "")) if isinstance(response_format, Mapping) else ""
        )
        effective_params: dict[str, Any] = {
            "temperature": eff_temp,
            "seed": eff_seed,
            "max_tokens": eff_max_tokens,
            "reasoning_effort": eff_effort,
            "response_format_type": rf_type or None,
            "tools_count": len(tools) if tools else 0,
            "image_count": _count_images(messages),
            "echoed_reasoning_turns": sum(1 for m in messages if m.get("reasoning_content")),
            "extra_body_keys": sorted(eff_extra.keys()) if eff_extra else [],
        }

        attempt_traces: list[AttemptTrace] = []
        attempt_counter = {"n": 0}
        last_collector: dict[str, AttemptTraceCollector | None] = {"cur": None}
        stream_result_holder: dict[str, dict[str, Any] | None] = {"data": None}

        async def _single_attempt():
            attempt_counter["n"] += 1
            collector = AttemptTraceCollector(attempt_counter["n"])
            last_collector["cur"] = collector
            token = _ACTIVE_COLLECTOR.set(collector)
            try:
                if stream:
                    if isinstance(provider, AsyncAnthropicProvider):
                        anth_payload = _build_anthropic_payload(
                            norma_msgs,
                            model=target_model,
                            temperature=eff_temp,
                            max_tokens=eff_max_tokens or 1024,
                            extra_body=eff_extra,
                        )
                        sdata = await self._stream_anthropic_chat(
                            provider, anth_payload, collector, target_model=target_model
                        )
                    else:
                        oai_payload = _build_openai_chat_payload(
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
                        sdata = await self._stream_openai_chat(
                            provider, oai_payload, collector, target_model=target_model
                        )
                    stream_result_holder["data"] = sdata
                    return sdata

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
            finally:
                _ACTIVE_COLLECTOR.reset(token)

        def _on_attempt(
            attempt_idx: int, elapsed_ms: float, backoff_ms: float, exc: Exception | None
        ) -> None:
            col = last_collector["cur"]
            if col is None:
                col = AttemptTraceCollector(attempt_idx)
            if exc is not None:
                eclass, status, emsg = classify_retry_error(exc)
                if status is not None and col.http_status is None:
                    col.http_status = status
                attempt_traces.append(
                    col.finalize(
                        ok=False,
                        elapsed_ms=elapsed_ms,
                        backoff_ms=backoff_ms,
                        error_class=eclass,
                        error_message=emsg,
                    )
                )
            else:
                sdata = stream_result_holder["data"]
                comp_tok = int(sdata["completion_tokens"]) if sdata else 0
                reas_tok = int(sdata["reasoning_tokens"]) if sdata else 0
                attempt_traces.append(
                    col.finalize(
                        ok=True,
                        elapsed_ms=elapsed_ms,
                        backoff_ms=0.0,
                        completion_tokens=comp_tok,
                        reasoning_tokens=reas_tok,
                    )
                )

        req_trace = RequestTrace(
            trace_id=trace_id or f"tr-{uuid.uuid4().hex[:12]}",
            span_id=f"sp-{uuid.uuid4().hex[:10]}",
            parent_span_id=parent_span_id,
            turn_idx=turn_idx,
            label=label,
            namespace=self._namespace,
            timestamp=datetime.now(UTC).isoformat(),
            provider=provider.provider_name,
            endpoint_host=endpoint_host,
            stream=stream,
            requested_model=target_model,
            prefix_sha256=prefix_sha,
            messages_sha256=messages_sha,
            effective_params=effective_params,
        )

        try:
            raw_result = await with_retry(
                _single_attempt,
                max_retries=self._config.max_retries,
                on_attempt=_on_attempt,
            )
        except Exception:
            latency_ms = (time.perf_counter() - start) * 1000.0
            req_trace.attempts = attempt_traces
            req_trace.retry_count = max(0, len(attempt_traces) - 1)
            req_trace.total_backoff_ms = round(sum(a.backoff_ms for a in attempt_traces), 1)
            req_trace.total_elapsed_ms = round(latency_ms, 1)
            req_trace.finish_reason = "error"
            verify_request_trace(req_trace, contract=verification_contract)
            if self._trace_writer is not None:
                self._trace_writer.append(req_trace)
            self._record_usage(
                model=target_model,
                provider=provider.provider_name,
                operation="chat",
                prompt_tokens=0,
                completion_tokens=0,
                cached_tokens=0,
                latency_ms=latency_ms,
                status="error",
            )
            raise

        latency_ms = (time.perf_counter() - start) * 1000.0
        if stream:
            assert isinstance(raw_result, dict)
            api_resp = APIResponse(
                text=raw_result["text"],
                token_usage=raw_result["total_tokens"],
                latency_ms=latency_ms,
                finish_reason=raw_result["finish_reason"],
                prompt_tokens=raw_result["prompt_tokens"],
                completion_tokens=raw_result["completion_tokens"],
                reasoning_tokens=raw_result["reasoning_tokens"],
                cached_tokens=raw_result["cached_tokens"],
                image_tokens=raw_result["image_tokens"],
                reasoning_content=raw_result["reasoning_content"],
                tool_calls=raw_result["tool_calls"],
                model=raw_result["model"],
                cache_hit=raw_result["cached_tokens"] > 0,
                timings=raw_result["timings"],
                raw=raw_result["raw"],
            )
        else:
            raw = raw_result.raw or {}
            usage = raw.get("usage") or {}
            prompt_details = usage.get("prompt_tokens_details") or {}
            total_tokens = int(
                usage.get("total_tokens", raw_result.input_tokens + raw_result.output_tokens)
            )
            api_resp = APIResponse(
                text=raw_result.content,
                token_usage=total_tokens,
                latency_ms=latency_ms,
                finish_reason=raw_result.finish_reason or "unknown",
                prompt_tokens=raw_result.input_tokens,
                completion_tokens=raw_result.output_tokens,
                reasoning_tokens=raw_result.reasoning_tokens,
                cached_tokens=raw_result.cached_input_tokens,
                image_tokens=int(prompt_details.get("image_tokens", 0)),
                reasoning_content=raw_result.reasoning_content,
                tool_calls=list(raw_result.tool_calls),
                model=raw_result.model,
                cache_hit=raw_result.cache_hit,
                timings=raw.get("timings") or {},
                raw=raw,
            )

        # Backfill non-streaming decode_tps when completion_tokens wasn't known in _on_attempt
        if (
            attempt_traces
            and attempt_traces[-1].decode_tps is None
            and api_resp.completion_tokens > 0
        ):
            last_a = attempt_traces[-1]
            if last_a.read_body_ms > 5.0:
                last_a.decode_tps = round(
                    api_resp.completion_tokens / (last_a.read_body_ms / 1000.0), 1
                )

        # Populate RequestTrace + run 6-layer RequestVerifier
        in_tok = api_resp.prompt_tokens
        comp_tok = api_resp.completion_tokens
        reas_tok = api_resp.reasoning_tokens
        ans_tok = max(0, comp_tok - reas_tok)
        req_trace.returned_model = api_resp.model or target_model
        req_trace.attempts = attempt_traces
        req_trace.retry_count = max(0, len(attempt_traces) - 1)
        req_trace.total_backoff_ms = round(sum(a.backoff_ms for a in attempt_traces), 1)
        req_trace.total_elapsed_ms = round(latency_ms, 1)
        req_trace.finish_reason = api_resp.finish_reason
        req_trace.usage = {
            "prompt_tokens": in_tok,
            "cached_tokens": api_resp.cached_tokens,
            "cache_hit_ratio": round(api_resp.cached_tokens / in_tok, 4) if in_tok > 0 else 0.0,
            "image_tokens": api_resp.image_tokens,
            "completion_tokens": comp_tok,
            "reasoning_tokens": reas_tok,
            "answer_tokens": ans_tok,
            "reasoning_ratio": round(reas_tok / comp_tok, 4) if comp_tok > 0 else 0.0,
            "budget_utilization": (
                round(comp_tok / eff_max_tokens, 4)
                if eff_max_tokens and eff_max_tokens > 0
                else 0.0
            ),
        }
        req_trace.response_preview = redact_preview(api_resp.text, limit=360)
        req_trace.reasoning_preview = redact_preview(api_resp.reasoning_content, limit=260)
        req_trace.tool_call_names = [
            str((tc.get("function") or {}).get("name") or "") for tc in api_resp.tool_calls
        ]

        # Build default allowed_tools contract if tools were supplied and caller didn't override
        eff_contract = verification_contract
        if eff_contract is None and tools:
            allowed = frozenset(
                str((t.get("function") or {}).get("name") or "")
                for t in tools
                if isinstance(t, Mapping)
            )
            eff_contract = VerificationContract(allowed_tools=allowed)

        verify_request_trace(
            req_trace,
            response_text=api_resp.text,
            tool_calls=api_resp.tool_calls,
            contract=eff_contract,
        )
        api_resp.trace = req_trace
        if self._trace_writer is not None:
            self._trace_writer.append(req_trace)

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
