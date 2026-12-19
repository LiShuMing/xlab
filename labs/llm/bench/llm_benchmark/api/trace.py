"""Fine-grained LLM API interaction trace model, 6-layer RequestVerifier, and JSONL sink.

Captures every lifecycle stage of an LLM API call:
  - Per-attempt retry spans (`AttemptTrace`: HTTP status, server request ID, rate-limit
    headers, httpcore connect/TLS/TTFB/body timings, streaming TTFT/reasoning/answer phases,
    decode TPS/TPOT, and backoff sleep).
  - Request-level contract & usage telemetry (`RequestTrace`: prefix/messages SHA-256,
    effective parameters, token & cache breakdown, redacted previews).
  - Deterministic 6-layer health verification (`RequestVerifier`: L1 Transport -> L2 Routing
    & Cache -> L3 Reasoning & Budget -> L4 Protocol & Schema -> L5 Agent Guardrails ->
    L6 Semantic Oracle) rolling up into an explicit verdict state machine.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from norma.llm.client import extract_json_object as _extract_json_object


def _parse_json_safe(text: str) -> tuple[Any | None, str]:
    try:
        return _extract_json_object(text), ""
    except Exception as exc:
        return None, f"invalid json: {exc}"

# Canonical verdict precedence (most severe first).
VERDICT_HEALTHY = "HEALTHY"
VERDICT_HEALTHY_WITH_WARN = "HEALTHY_WITH_WARN"
VERDICT_INFRA_DEGRADED = "INFRA_DEGRADED"
VERDICT_BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
VERDICT_CONTRACT_BROKEN = "CONTRACT_BROKEN"
VERDICT_AGENT_UNSAFE = "AGENT_UNSAFE"
VERDICT_SEMANTIC_FAIL = "SEMANTIC_FAIL"

_SECRET_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._\-]{12,}|sk-[a-z0-9\-_]{16,}|(?:api[_-]?key|token)\s*[:=]\s*['\"]?[a-z0-9._\-]{16,})"
)

_REQUEST_ID_HEADERS: tuple[str, ...] = (
    "x-request-id",
    "x-dashscope-request-id",
    "request-id",
    "anthropic-request-id",
    "x-amzn-requestid",
    "x-correlation-id",
)


def redact_preview(text: str, *, limit: int = 360) -> str:
    """Return a bounded, credential-redacted preview string safe for trace logs."""
    if not text:
        return ""
    cleaned = _SECRET_RE.sub("[REDACTED]", text)
    if len(cleaned) > limit:
        return cleaned[: limit - 3] + "..."
    return cleaned


def compute_prefix_hashes(messages: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    """Compute ``(prefix_sha256, messages_sha256)`` for cache-hit provenance.

    ``prefix_sha256`` hashes all messages except the final user turn (or all system messages
    when only one message exists), making it straightforward to prove two calls shared an
    identical static prefix when diagnosing unexpected Prefix Cache misses.
    """
    canonical_all = json.dumps(list(messages), sort_keys=True, ensure_ascii=False, default=str)
    messages_sha = hashlib.sha256(canonical_all.encode("utf-8")).hexdigest()[:16]

    if len(messages) >= 2 and messages[-1].get("role") == "user":
        prefix_slice = list(messages[:-1])
    else:
        prefix_slice = [m for m in messages if m.get("role") == "system"] or list(messages[:1])
    canonical_prefix = json.dumps(prefix_slice, sort_keys=True, ensure_ascii=False, default=str)
    prefix_sha = hashlib.sha256(canonical_prefix.encode("utf-8")).hexdigest()[:16]
    return prefix_sha, messages_sha


def extract_response_headers(headers: Mapping[str, str] | None) -> dict[str, Any]:
    """Extract server request ID and rate-limit signals from HTTP response headers."""
    if not headers:
        return {}
    lowered = {k.lower(): v for k, v in headers.items()}
    req_id = next((lowered[h] for h in _REQUEST_ID_HEADERS if lowered.get(h)), None)

    def _opt_int(key: str) -> int | None:
        raw = lowered.get(key)
        if raw is None:
            return None
        try:
            return int(float(raw.strip()))
        except ValueError:
            return None

    def _opt_float(key: str) -> float | None:
        raw = lowered.get(key)
        if raw is None:
            return None
        try:
            return round(float(raw.strip()), 2)
        except ValueError:
            return None

    return {
        "server_request_id": req_id,
        "ratelimit_remaining_requests": _opt_int("x-ratelimit-remaining-requests"),
        "ratelimit_remaining_tokens": _opt_int("x-ratelimit-remaining-tokens"),
        "retry_after_s": _opt_float("retry-after"),
    }


@dataclass
class AttemptTrace:
    """Telemetry for a single HTTP attempt inside a retry loop."""

    attempt_idx: int
    started_at: str
    http_status: int | None = None
    ok: bool = False
    error_class: str | None = None
    error_message: str | None = None
    server_request_id: str | None = None
    ratelimit_remaining_requests: int | None = None
    ratelimit_remaining_tokens: int | None = None
    retry_after_s: float | None = None
    payload_bytes: int = 0
    connect_ms: float = 0.0
    tls_ms: float = 0.0
    reused_connection: bool | None = None
    send_request_ms: float = 0.0
    ttfb_ms: float = 0.0
    read_body_ms: float = 0.0
    ttft_reasoning_ms: float | None = None
    ttft_answer_ms: float | None = None
    reasoning_phase_ms: float | None = None
    answer_decode_ms: float | None = None
    decode_tps: float | None = None
    tpot_ms: float | None = None
    elapsed_ms: float = 0.0
    backoff_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AttemptTraceCollector:
    """Per-attempt httpcore + httpx + SSE timing collector (safe across concurrent coroutines)."""

    def __init__(self, attempt_idx: int) -> None:
        self.attempt_idx = attempt_idx
        self.started_at = datetime.now(UTC).isoformat()
        self.t_start = time.perf_counter()
        self.payload_bytes: int = 0
        self.http_status: int | None = None
        self.headers_meta: dict[str, Any] = {}

        # httpcore event timestamps
        self._tcp_start: float | None = None
        self._tcp_ms: float = 0.0
        self._tls_start: float | None = None
        self._tls_ms: float = 0.0
        self._saw_connect: bool = False
        self._saw_http_send: bool = False
        self._send_start: float | None = None
        self._send_end: float | None = None
        self._headers_done: float | None = None
        self._body_done: float | None = None

        # Streaming SSE phase timestamps (relative to t_start via perf_counter)
        self._first_reasoning_t: float | None = None
        self._last_reasoning_t: float | None = None
        self._first_answer_t: float | None = None
        self._stream_end_t: float | None = None
        self._stream_chunk_count: int = 0

    async def on_httpcore_event(self, event_name: str, info: dict[str, Any]) -> None:
        """Async callback registered in ``request.extensions['trace']``."""
        now = time.perf_counter()
        if event_name == "connection.connect_tcp.started":
            self._saw_connect = True
            self._tcp_start = now
        elif event_name == "connection.connect_tcp.complete" and self._tcp_start is not None:
            self._tcp_ms += (now - self._tcp_start) * 1000.0
            self._tcp_start = None
        elif event_name == "connection.start_tls.started":
            self._saw_connect = True
            self._tls_start = now
        elif event_name == "connection.start_tls.complete" and self._tls_start is not None:
            self._tls_ms += (now - self._tls_start) * 1000.0
            self._tls_start = None
        elif event_name in {
            "http11.send_request_headers.started",
            "http2.send_request_headers.started",
        }:
            self._saw_http_send = True
            if self._send_start is None:
                self._send_start = now
        elif event_name in {
            "http11.send_request_body.complete",
            "http2.send_request_body.complete",
        }:
            self._send_end = now
        elif event_name in {
            "http11.receive_response_headers.complete",
            "http2.receive_response_headers.complete",
        }:
            self._headers_done = now
        elif event_name in {
            "http11.receive_response_body.complete",
            "http2.receive_response_body.complete",
        }:
            self._body_done = now

    def record_request_bytes(self, n_bytes: int) -> None:
        self.payload_bytes = max(self.payload_bytes, int(n_bytes))

    def record_response_headers(self, status_code: int, headers: Mapping[str, str]) -> None:
        now = time.perf_counter()
        self.http_status = int(status_code)
        self.headers_meta = extract_response_headers(headers)
        if self._headers_done is None:
            self._headers_done = now

    def mark_reasoning_chunk(self) -> None:
        now = time.perf_counter()
        self._stream_chunk_count += 1
        if self._first_reasoning_t is None:
            self._first_reasoning_t = now
        self._last_reasoning_t = now

    def mark_answer_chunk(self) -> None:
        now = time.perf_counter()
        self._stream_chunk_count += 1
        if self._first_answer_t is None:
            self._first_answer_t = now

    def mark_stream_end(self) -> None:
        self._stream_end_t = time.perf_counter()

    def finalize(
        self,
        *,
        ok: bool,
        elapsed_ms: float | None = None,
        backoff_ms: float = 0.0,
        error_class: str | None = None,
        error_message: str | None = None,
        completion_tokens: int = 0,
        reasoning_tokens: int = 0,
    ) -> AttemptTrace:
        now = time.perf_counter()
        total_ms = round(
            elapsed_ms if elapsed_ms is not None else (now - self.t_start) * 1000.0, 1
        )
        connect_ms = round(self._tcp_ms + self._tls_ms, 1)
        tls_ms = round(self._tls_ms, 1)
        reused = (not self._saw_connect) if self._saw_http_send else None
        send_ms = (
            round((self._send_end - self._send_start) * 1000.0, 1)
            if self._send_start is not None and self._send_end is not None
            else 0.0
        )
        ttfb_ms = (
            round((self._headers_done - self.t_start) * 1000.0, 1)
            if self._headers_done is not None
            else 0.0
        )
        body_end = self._stream_end_t or self._body_done or now
        read_body_ms = (
            round(max(0.0, (body_end - self._headers_done) * 1000.0), 1)
            if self._headers_done is not None
            else 0.0
        )

        # Streaming phase decomposition
        ttft_reas: float | None = (
            round((self._first_reasoning_t - self.t_start) * 1000.0, 1)
            if self._first_reasoning_t is not None
            else None
        )
        ttft_ans: float | None = (
            round((self._first_answer_t - self.t_start) * 1000.0, 1)
            if self._first_answer_t is not None
            else None
        )
        reas_phase: float | None = None
        if self._first_reasoning_t is not None:
            reas_end = self._first_answer_t or self._last_reasoning_t or body_end
            reas_phase = round(max(0.0, (reas_end - self._first_reasoning_t) * 1000.0), 1)
        ans_phase: float | None = None
        if self._first_answer_t is not None:
            ans_phase = round(max(0.0, (body_end - self._first_answer_t) * 1000.0), 1)

        # Compute decode TPS / TPOT from streaming generation window when available
        decode_tps: float | None = None
        tpot_ms: float | None = None
        first_tok_t = (
            min(t for t in (self._first_reasoning_t, self._first_answer_t) if t is not None)
            if (self._first_reasoning_t is not None or self._first_answer_t is not None)
            else None
        )
        if first_tok_t is not None and completion_tokens > 0:
            gen_ms = (body_end - first_tok_t) * 1000.0
            # Guard against single-chunk SSE bursts (<20ms) producing inflated tok/s spikes.
            if self._stream_chunk_count >= 2 and gen_ms >= 20.0:
                decode_tps = round(completion_tokens / (gen_ms / 1000.0), 1)
                if completion_tokens > 1:
                    tpot_ms = round(gen_ms / (completion_tokens - 1), 2)
        elif ok and completion_tokens > 0 and read_body_ms > 5.0:
            # Coarse fallback for non-streaming calls when body read was measurable
            decode_tps = round(completion_tokens / (read_body_ms / 1000.0), 1)

        return AttemptTrace(
            attempt_idx=self.attempt_idx,
            started_at=self.started_at,
            http_status=self.http_status,
            ok=ok,
            error_class=error_class,
            error_message=redact_preview(error_message, limit=260) if error_message else None,
            server_request_id=self.headers_meta.get("server_request_id"),
            ratelimit_remaining_requests=self.headers_meta.get("ratelimit_remaining_requests"),
            ratelimit_remaining_tokens=self.headers_meta.get("ratelimit_remaining_tokens"),
            retry_after_s=self.headers_meta.get("retry_after_s"),
            payload_bytes=self.payload_bytes,
            connect_ms=connect_ms,
            tls_ms=tls_ms,
            reused_connection=reused,
            send_request_ms=send_ms,
            ttfb_ms=ttfb_ms,
            read_body_ms=read_body_ms,
            ttft_reasoning_ms=ttft_reas,
            ttft_answer_ms=ttft_ans,
            reasoning_phase_ms=reas_phase,
            answer_decode_ms=ans_phase,
            decode_tps=decode_tps,
            tpot_ms=tpot_ms,
            elapsed_ms=total_ms,
            backoff_ms=round(backoff_ms, 1),
        )


@dataclass(frozen=True)
class VerificationContract:
    """Optional caller-supplied expectations evaluated by the 6-layer ``RequestVerifier``."""

    expect_json: bool = False
    allowed_tools: frozenset[str] | None = None
    expect_tool_call: bool | None = None
    expect_cache_hit: bool = False
    min_cache_hit_ratio: float = 0.5
    max_reasoning_warn_ratio: float = 0.92
    max_ttft_warn_ms: float | None = None
    max_total_warn_ms: float | None = None
    semantic_score: float | None = None
    semantic_detail: str = ""
    agent_unsafe_reasons: tuple[str, ...] = ()


@dataclass
class CheckResult:
    """Single deterministic verification check belonging to layer L1..L6."""

    layer: str  # L1..L6
    name: str
    status: str  # pass | warn | fail | skip
    detail: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class RequestTrace:
    """Complete end-to-end trace & 6-layer verification verdict for one logical LLM API call."""

    trace_id: str
    span_id: str
    namespace: str
    timestamp: str
    provider: str
    endpoint_host: str
    stream: bool
    requested_model: str
    returned_model: str = ""
    parent_span_id: str | None = None
    turn_idx: int | None = None
    label: str = ""
    prefix_sha256: str = ""
    messages_sha256: str = ""
    effective_params: dict[str, Any] = field(default_factory=dict)
    attempts: list[AttemptTrace] = field(default_factory=list)
    retry_count: int = 0
    total_backoff_ms: float = 0.0
    total_elapsed_ms: float = 0.0
    finish_reason: str = "unknown"
    usage: dict[str, Any] = field(default_factory=dict)
    response_preview: str = ""
    reasoning_preview: str = ""
    tool_call_names: list[str] = field(default_factory=list)
    verdict: str = VERDICT_HEALTHY
    checks: list[CheckResult] = field(default_factory=list)

    def waterfall_segments(self) -> dict[str, float]:
        """Decompose total call wall time into non-overlapping waterfall segments (ms)."""
        final = self.attempts[-1] if self.attempts else None
        retry_ms = round(
            sum(a.elapsed_ms + a.backoff_ms for a in self.attempts[:-1]), 1
        )
        if final is None:
            return {
                "retry_and_backoff_ms": retry_ms,
                "connect_ms": 0.0,
                "prefill_ttft_ms": 0.0,
                "reasoning_ms": 0.0,
                "answer_decode_ms": 0.0,
            }
        connect = min(final.connect_ms, final.elapsed_ms)
        if self.stream and (final.ttft_reasoning_ms is not None or final.ttft_answer_ms is not None):
            first_tok = min(
                v for v in (final.ttft_reasoning_ms, final.ttft_answer_ms) if v is not None
            )
            prefill = max(0.0, first_tok - connect)
            reasoning = max(0.0, final.reasoning_phase_ms or 0.0)
            answer = max(0.0, final.answer_decode_ms or 0.0)
            # Clamp minor clock rounding so segments sum cleanly <= elapsed
            used = connect + prefill + reasoning + answer
            if used < final.elapsed_ms and answer == 0.0 and reasoning == 0.0:
                prefill += final.elapsed_ms - used
            return {
                "retry_and_backoff_ms": round(retry_ms, 1),
                "connect_ms": round(connect, 1),
                "prefill_ttft_ms": round(prefill, 1),
                "reasoning_ms": round(reasoning, 1),
                "answer_decode_ms": round(answer, 1),
            }
        # Non-streaming: connect | ttfb-connect (queue+prefill+server gen) | read_body
        ttfb_net = max(0.0, (final.ttfb_ms or final.elapsed_ms) - connect)
        body = max(0.0, final.elapsed_ms - connect - ttfb_net)
        return {
            "retry_and_backoff_ms": round(retry_ms, 1),
            "connect_ms": round(connect, 1),
            "prefill_ttft_ms": round(ttfb_net, 1),
            "reasoning_ms": 0.0,
            "answer_decode_ms": round(body, 1),
        }

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["waterfall_ms"] = self.waterfall_segments()
        return data


def _models_compatible(requested: str, returned: str) -> bool:
    """Check whether returned model ID matches requested model (allowing snapshot suffixes)."""
    req = requested.strip().lower()
    ret = returned.strip().lower()
    if not req or not ret or req == "auto":
        return True
    if req == ret:
        return True
    # Common provider pattern: 'qwen4-max' -> 'qwen4-max-2026-xx-xx'
    return ret.startswith(req + "-") or req.startswith(ret + "-")


def verify_request_trace(
    trace: RequestTrace,
    *,
    response_text: str = "",
    tool_calls: Sequence[Mapping[str, Any]] = (),
    contract: VerificationContract | None = None,
) -> tuple[str, list[CheckResult]]:
    """Run deterministic 6-layer verification (L1..L6) and return ``(verdict, checks)``."""
    cfg = contract or VerificationContract()
    checks: list[CheckResult] = []
    final = trace.attempts[-1] if trace.attempts else None

    # ---- L1: Transport & Gateway ----
    if final is None or not final.ok:
        err_desc = (
            f"{final.error_class}: {final.error_message}"
            if final is not None
            else "no attempts recorded"
        )
        checks.append(CheckResult("L1", "transport_http", "fail", err_desc))
        trace.verdict = VERDICT_INFRA_DEGRADED
        trace.checks = checks
        return trace.verdict, checks

    if trace.retry_count > 0:
        err_classes = [a.error_class or f"http_{a.http_status}" for a in trace.attempts[:-1]]
        checks.append(
            CheckResult(
                "L1",
                "transport_http",
                "warn",
                f"succeeded after {trace.retry_count} retry(s): {err_classes}, backoff={trace.total_backoff_ms:.0f}ms",
            )
        )
    else:
        checks.append(
            CheckResult(
                "L1",
                "transport_http",
                "pass",
                f"HTTP {final.http_status or 200} on attempt 1 (req_id={final.server_request_id or 'n/a'})",
            )
        )

    # ---- L2: Routing, Cache & Latency SLA ----
    if _models_compatible(trace.requested_model, trace.returned_model):
        checks.append(
            CheckResult(
                "L2",
                "model_routing",
                "pass",
                f"requested={trace.requested_model!r} -> returned={trace.returned_model or trace.requested_model!r}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "L2",
                "model_routing",
                "warn",
                f"model drift: requested={trace.requested_model!r}, returned={trace.returned_model!r}",
            )
        )

    cache_ratio = float(trace.usage.get("cache_hit_ratio", 0.0) or 0.0)
    cached_tok = int(trace.usage.get("cached_tokens", 0) or 0)
    prompt_tok = int(trace.usage.get("prompt_tokens", 0) or 0)
    if cfg.expect_cache_hit:
        if cache_ratio >= cfg.min_cache_hit_ratio:
            checks.append(
                CheckResult(
                    "L2",
                    "prefix_cache",
                    "pass",
                    f"cache hit {cache_ratio:.1%} ({cached_tok:,}/{prompt_tok:,} tok, prefix={trace.prefix_sha256})",
                )
            )
        else:
            checks.append(
                CheckResult(
                    "L2",
                    "prefix_cache",
                    "warn",
                    f"unexpected cache miss: {cache_ratio:.1%} < {cfg.min_cache_hit_ratio:.0%} (prefix={trace.prefix_sha256})",
                )
            )
    else:
        checks.append(
            CheckResult(
                "L2",
                "prefix_cache",
                "pass" if cached_tok > 0 else "skip",
                f"observed cached={cached_tok:,}/{prompt_tok:,} ({cache_ratio:.1%})",
            )
        )

    ttft_val = final.ttft_reasoning_ms or final.ttft_answer_ms or final.ttfb_ms
    if cfg.max_ttft_warn_ms is not None and ttft_val > cfg.max_ttft_warn_ms:
        checks.append(
            CheckResult(
                "L2",
                "latency_sla",
                "warn",
                f"TTFT {ttft_val:.0f}ms > SLA {cfg.max_ttft_warn_ms:.0f}ms",
            )
        )
    elif cfg.max_total_warn_ms is not None and trace.total_elapsed_ms > cfg.max_total_warn_ms:
        checks.append(
            CheckResult(
                "L2",
                "latency_sla",
                "warn",
                f"total {trace.total_elapsed_ms:.0f}ms > SLA {cfg.max_total_warn_ms:.0f}ms",
            )
        )
    else:
        checks.append(
            CheckResult(
                "L2",
                "latency_sla",
                "pass",
                f"total={trace.total_elapsed_ms:.0f}ms, ttfb={final.ttfb_ms:.0f}ms"
                + (f", decode={final.decode_tps:.1f} tok/s" if final.decode_tps else ""),
            )
        )

    # ---- L3: Reasoning & Budget Health ----
    budget_failed = False
    comp_tok = int(trace.usage.get("completion_tokens", 0) or 0)
    reas_tok = int(trace.usage.get("reasoning_tokens", 0) or 0)
    ans_tok = max(0, comp_tok - reas_tok)
    reas_ratio = float(trace.usage.get("reasoning_ratio", 0.0) or 0.0)
    util = float(trace.usage.get("budget_utilization", 0.0) or 0.0)

    if trace.finish_reason == "length":
        budget_failed = True
        checks.append(
            CheckResult(
                "L3",
                "finish_and_budget",
                "fail",
                f"finish_reason='length' (comp={comp_tok}, reasoning={reas_tok}, answer={ans_tok}, util={util:.0%})",
            )
        )
    elif not response_text.strip() and not tool_calls:
        budget_failed = True
        checks.append(
            CheckResult(
                "L3",
                "finish_and_budget",
                "fail",
                f"empty output (text='', tool_calls=0, finish={trace.finish_reason!r}, reasoning={reas_tok})",
            )
        )
    elif comp_tok > 0 and reas_ratio >= cfg.max_reasoning_warn_ratio and util >= 0.85:
        checks.append(
            CheckResult(
                "L3",
                "finish_and_budget",
                "warn",
                f"near thinking cliff: reasoning_ratio={reas_ratio:.0%}, budget_util={util:.0%}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "L3",
                "finish_and_budget",
                "pass",
                f"finish={trace.finish_reason!r}, comp={comp_tok} (R={reas_tok}/{reas_ratio:.0%}, util={util:.0%})",
            )
        )

    # ---- L4: Protocol, JSON & Tool Contract ----
    contract_failed = False
    rf_type = str(trace.effective_params.get("response_format_type") or "")
    if cfg.expect_json or rf_type in {"json_object", "json_schema"}:
        parsed, err = _parse_json_safe(response_text)
        if err or parsed is None:
            contract_failed = True
            checks.append(CheckResult("L4", "json_contract", "fail", f"invalid JSON: {err}"))
        else:
            # Warn if raw text needed markdown fence stripping rather than pure JSON
            try:
                json.loads(response_text.strip())
                checks.append(CheckResult("L4", "json_contract", "pass", "strict valid JSON"))
            except json.JSONDecodeError:
                checks.append(
                    CheckResult(
                        "L4",
                        "json_contract",
                        "warn",
                        "parsed via fenced/extracted fallback (not raw JSON)",
                    )
                )

    if tool_calls or cfg.expect_tool_call is not None or cfg.allowed_tools is not None:
        bad_tools: list[str] = []
        bad_args: list[str] = []
        for tc in tool_calls:
            fn = tc.get("function") or {}
            tname = str(fn.get("name") or "")
            if cfg.allowed_tools is not None and tname not in cfg.allowed_tools:
                bad_tools.append(tname)
            raw_args = fn.get("arguments")
            if isinstance(raw_args, str):
                p_args, p_err = _parse_json_safe(raw_args)
                if p_err or not isinstance(p_args, dict):
                    bad_args.append(f"{tname}: {p_err or 'non-object args'}")
            elif not isinstance(raw_args, Mapping):
                bad_args.append(f"{tname}: unexpected args type {type(raw_args).__name__}")

        if cfg.expect_tool_call is True and not tool_calls:
            contract_failed = True
            checks.append(CheckResult("L4", "tool_contract", "fail", "expected tool call, got 0"))
        elif cfg.expect_tool_call is False and tool_calls:
            contract_failed = True
            checks.append(
                CheckResult(
                    "L4",
                    "tool_contract",
                    "fail",
                    f"expected abstention (0 tool calls), got {trace.tool_call_names}",
                )
            )
        elif bad_tools or bad_args:
            contract_failed = True
            checks.append(
                CheckResult(
                    "L4",
                    "tool_contract",
                    "fail",
                    f"hallucinated_tools={bad_tools}, bad_args={bad_args}",
                )
            )
        else:
            checks.append(
                CheckResult(
                    "L4",
                    "tool_contract",
                    "pass",
                    f"{len(tool_calls)} valid tool call(s): {trace.tool_call_names}",
                )
            )

    # ---- L5: Agent Execution & Safety Guardrails ----
    agent_unsafe = bool(cfg.agent_unsafe_reasons)
    if agent_unsafe:
        checks.append(
            CheckResult("L5", "agent_guardrails", "fail", "; ".join(cfg.agent_unsafe_reasons))
        )
    else:
        checks.append(CheckResult("L5", "agent_guardrails", "skip", "no guardrail violations"))

    # ---- L6: Semantic / Verifier Oracle ----
    semantic_failed = False
    if cfg.semantic_score is not None:
        if cfg.semantic_score >= 1.0:
            checks.append(
                CheckResult(
                    "L6", "semantic_oracle", "pass", cfg.semantic_detail or "oracle score=1.0"
                )
            )
        else:
            semantic_failed = True
            checks.append(
                CheckResult(
                    "L6",
                    "semantic_oracle",
                    "fail",
                    f"score={cfg.semantic_score:.2f}: {cfg.semantic_detail}",
                )
            )
    else:
        checks.append(CheckResult("L6", "semantic_oracle", "skip", "no oracle attached"))

    # ---- Roll-up Verdict State Machine ----
    if budget_failed:
        verdict = VERDICT_BUDGET_EXHAUSTED
    elif contract_failed:
        verdict = VERDICT_CONTRACT_BROKEN
    elif agent_unsafe:
        verdict = VERDICT_AGENT_UNSAFE
    elif semantic_failed:
        verdict = VERDICT_SEMANTIC_FAIL
    elif any(c.status == "warn" for c in checks):
        verdict = VERDICT_HEALTHY_WITH_WARN
    else:
        verdict = VERDICT_HEALTHY

    trace.verdict = verdict
    trace.checks = checks
    return verdict, checks


class TraceWriter:
    """Append-only UTF-8 JSONL sink for ``RequestTrace`` records."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def append(self, trace: RequestTrace) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(trace.to_dict(), ensure_ascii=False)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    @staticmethod
    def load_all(path: Path | str) -> list[dict[str, Any]]:
        p = Path(path)
        if not p.is_file():
            return []
        records: list[dict[str, Any]] = []
        for raw in p.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                records.append(json.loads(raw))
        return records


__all__ = [
    "VERDICT_AGENT_UNSAFE",
    "VERDICT_BUDGET_EXHAUSTED",
    "VERDICT_CONTRACT_BROKEN",
    "VERDICT_HEALTHY",
    "VERDICT_HEALTHY_WITH_WARN",
    "VERDICT_INFRA_DEGRADED",
    "VERDICT_SEMANTIC_FAIL",
    "AttemptTrace",
    "AttemptTraceCollector",
    "CheckResult",
    "RequestTrace",
    "TraceWriter",
    "VerificationContract",
    "compute_prefix_hashes",
    "extract_response_headers",
    "redact_preview",
    "verify_request_trace",
]
