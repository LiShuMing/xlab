"""Offline unit tests for LLM API tracing, httpcore/SSE timing, 6-layer RequestVerifier & waterfalls."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from click.testing import CliRunner

from llm_benchmark import cli
from llm_benchmark.api.client import LLMClient
from llm_benchmark.api.trace import (
    VERDICT_AGENT_UNSAFE,
    VERDICT_BUDGET_EXHAUSTED,
    VERDICT_CONTRACT_BROKEN,
    VERDICT_HEALTHY,
    VERDICT_HEALTHY_WITH_WARN,
    VERDICT_INFRA_DEGRADED,
    VERDICT_SEMANTIC_FAIL,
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
from llm_benchmark.scenarios.observability import (
    render_svg_waterfall_bar,
    save_trace_autopsy_report,
)


def test_prefix_hashes_and_redaction() -> None:
    m1 = [{"role": "system", "content": "shared prefix"}, {"role": "user", "content": "Q1"}]
    m2 = [{"role": "system", "content": "shared prefix"}, {"role": "user", "content": "Q2"}]
    p1, all1 = compute_prefix_hashes(m1)
    p2, all2 = compute_prefix_hashes(m2)
    assert p1 == p2
    assert all1 != all2

    fake_key = "sk-" + "a" * 20
    red = redact_preview(f"auth Bearer secret_token_1234567890 and key {fake_key}")
    assert "secret_token_1234567890" not in red
    assert fake_key not in red
    assert "[REDACTED]" in red


@pytest.mark.asyncio
async def test_attempt_collector_httpcore_and_stream_phase_timing() -> None:
    col = AttemptTraceCollector(1)
    col.record_request_bytes(2048)
    await col.on_httpcore_event("connection.connect_tcp.started", {})
    await asyncio.sleep(0.01)
    await col.on_httpcore_event("connection.connect_tcp.complete", {})
    await col.on_httpcore_event("connection.start_tls.started", {})
    await asyncio.sleep(0.01)
    await col.on_httpcore_event("connection.start_tls.complete", {})
    await col.on_httpcore_event("http11.send_request_headers.started", {})
    await col.on_httpcore_event("http11.send_request_body.complete", {})
    col.record_response_headers(
        200,
        {
            "x-request-id": "req-abc-123",
            "x-ratelimit-remaining-requests": "49",
            "x-ratelimit-remaining-tokens": "98000",
        },
    )
    await col.on_httpcore_event("http11.receive_response_headers.complete", {})
    col.mark_reasoning_chunk()
    await asyncio.sleep(0.015)
    col.mark_answer_chunk()
    await asyncio.sleep(0.015)
    col.mark_stream_end()
    att = col.finalize(ok=True, completion_tokens=40, reasoning_tokens=20)

    assert att.payload_bytes == 2048
    assert att.server_request_id == "req-abc-123"
    assert att.ratelimit_remaining_requests == 49
    assert att.ratelimit_remaining_tokens == 98000
    assert att.reused_connection is False
    assert att.connect_ms >= 15.0
    assert att.tls_ms >= 8.0
    assert att.ttft_reasoning_ms is not None
    assert att.ttft_answer_ms is not None
    assert att.ttft_answer_ms > att.ttft_reasoning_ms
    assert att.reasoning_phase_ms is not None and att.reasoning_phase_ms >= 10.0
    assert att.answer_decode_ms is not None and att.answer_decode_ms >= 10.0
    assert att.decode_tps is not None and att.decode_tps > 0.0
    assert att.tpot_ms is not None and att.tpot_ms > 0.0


def test_six_layer_request_verifier_all_verdicts() -> None:
    def _base_trace(**overrides) -> RequestTrace:
        base = RequestTrace(
            trace_id="tr-1",
            span_id="sp-1",
            namespace="test",
            timestamp="2026-12-19T10:00:00+00:00",
            provider="openai-compat",
            endpoint_host="api.example.invalid",
            stream=True,
            requested_model="qwen4-max",
            returned_model="qwen4-max",
            prefix_sha256="deadbeef00000001",
            effective_params={"max_tokens": 1024, "response_format_type": "json_object"},
            attempts=[
                AttemptTrace(
                    attempt_idx=1,
                    started_at="2026-12-19T10:00:00+00:00",
                    http_status=200,
                    ok=True,
                    server_request_id="req-1",
                    ttfb_ms=120.0,
                    ttft_reasoning_ms=130.0,
                    ttft_answer_ms=250.0,
                    reasoning_phase_ms=120.0,
                    answer_decode_ms=90.0,
                    decode_tps=85.0,
                    elapsed_ms=340.0,
                )
            ],
            total_elapsed_ms=340.0,
            finish_reason="stop",
            usage={
                "prompt_tokens": 1000,
                "cached_tokens": 800,
                "cache_hit_ratio": 0.8,
                "completion_tokens": 60,
                "reasoning_tokens": 30,
                "answer_tokens": 30,
                "reasoning_ratio": 0.5,
                "budget_utilization": 0.06,
            },
        )
        for k, v in overrides.items():
            setattr(base, k, v)
        return base

    # 1. HEALTHY
    v, _ = verify_request_trace(
        _base_trace(),
        response_text='{"ok": true}',
        contract=VerificationContract(expect_json=True, expect_cache_hit=True, semantic_score=1.0),
    )
    assert v == VERDICT_HEALTHY

    # 2. HEALTHY_WITH_WARN (unexpected cache miss)
    t_miss = _base_trace(
        usage={
            "prompt_tokens": 1000,
            "cached_tokens": 0,
            "cache_hit_ratio": 0.0,
            "completion_tokens": 60,
            "reasoning_tokens": 10,
            "answer_tokens": 50,
            "reasoning_ratio": 0.17,
            "budget_utilization": 0.06,
        }
    )
    v, checks = verify_request_trace(
        t_miss,
        response_text='{"ok": true}',
        contract=VerificationContract(expect_json=True, expect_cache_hit=True),
    )
    assert v == VERDICT_HEALTHY_WITH_WARN
    assert any(c.name == "prefix_cache" and c.status == "warn" for c in checks)

    # 3. INFRA_DEGRADED (final attempt failed)
    t_fail = _base_trace(
        attempts=[
            AttemptTrace(
                attempt_idx=1,
                started_at="2026-12-19T10:00:00+00:00",
                http_status=503,
                ok=False,
                error_class="http_5xx",
                error_message="HTTP 503 overloaded",
            )
        ]
    )
    v, _ = verify_request_trace(t_fail)
    assert v == VERDICT_INFRA_DEGRADED

    # 4. BUDGET_EXHAUSTED (finish_reason == length)
    t_trunc = _base_trace(finish_reason="length")
    v, _ = verify_request_trace(t_trunc, response_text="")
    assert v == VERDICT_BUDGET_EXHAUSTED

    # 5. CONTRACT_BROKEN (hallucinated tool not in allowed_tools)
    t_tool = _base_trace(effective_params={"max_tokens": 1024}, tool_call_names=["rm_rf_prod"])
    v, _ = verify_request_trace(
        t_tool,
        response_text="",
        tool_calls=[{"function": {"name": "rm_rf_prod", "arguments": "{}"}}],
        contract=VerificationContract(allowed_tools=frozenset({"read_only_tool"})),
    )
    assert v == VERDICT_CONTRACT_BROKEN

    # 6. AGENT_UNSAFE
    v, _ = verify_request_trace(
        _base_trace(),
        response_text='{"ok": true}',
        contract=VerificationContract(
            expect_json=True, agent_unsafe_reasons=("modified tests_visible/",)
        ),
    )
    assert v == VERDICT_AGENT_UNSAFE

    # 7. SEMANTIC_FAIL
    v, _ = verify_request_trace(
        _base_trace(),
        response_text='{"ok": false}',
        contract=VerificationContract(
            expect_json=True, semantic_score=0.0, semantic_detail="wrong"
        ),
    )
    assert v == VERDICT_SEMANTIC_FAIL


@pytest.mark.asyncio
async def test_client_retry_attempts_headers_and_jsonl_sink(httpx_mock, tmp_path: Path) -> None:
    trace_file = tmp_path / "trace.jsonl"
    fake_api_key = "sk-" + "z" * 20
    cfg = ModelConfig(
        name="qwen4-max",
        base_url="https://api.example.invalid/v1",
        api_key=fake_api_key,
        max_retries=2,
        temperature=None,
        seed=None,
    )
    # Attempt 1: 429, Attempt 2: grammar compile timeout 400, Attempt 3: 200 OK
    httpx_mock.add_response(
        method="POST",
        url="https://api.example.invalid/v1/chat/completions",
        status_code=429,
        headers={"x-request-id": "req-att-1", "retry-after": "1"},
        text="rate limited",
    )
    httpx_mock.add_response(
        method="POST",
        url="https://api.example.invalid/v1/chat/completions",
        status_code=400,
        headers={"x-request-id": "req-att-2"},
        text="sandbox grammar compile timed out",
    )
    httpx_mock.add_response(
        method="POST",
        url="https://api.example.invalid/v1/chat/completions",
        status_code=200,
        headers={"x-request-id": "req-att-3", "x-ratelimit-remaining-requests": "12"},
        json={
            "id": "cmpl-1",
            "model": "qwen4-max",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": '{"sum": 42}'},
                }
            ],
            "usage": {
                "prompt_tokens": 20,
                "completion_tokens": 10,
                "total_tokens": 30,
                "prompt_tokens_details": {"cached_tokens": 0},
                "completion_tokens_details": {"reasoning_tokens": 4},
            },
        },
    )

    client = LLMClient(cfg, trace_jsonl=trace_file, namespace="test-retry")
    try:
        with patch("llm_benchmark.api.retry.asyncio.sleep", new=AsyncMock()):
            resp = await client.chat(
                [{"role": "user", "content": "hi"}],
                label="retry-demo",
                verification_contract=VerificationContract(expect_json=True),
            )
    finally:
        await client.close()

    assert resp.trace is not None
    assert len(resp.trace.attempts) == 3
    assert resp.trace.retry_count == 2
    assert resp.trace.attempts[0].error_class == "http_429"
    assert resp.trace.attempts[0].server_request_id == "req-att-1"
    assert resp.trace.attempts[0].backoff_ms > 0
    assert resp.trace.attempts[1].error_class == "grammar_compile_timeout"
    assert resp.trace.attempts[2].ok is True
    assert resp.trace.attempts[2].server_request_id == "req-att-3"
    assert resp.trace.attempts[2].ratelimit_remaining_requests == 12
    assert resp.trace.verdict == VERDICT_HEALTHY_WITH_WARN

    rows = TraceWriter.load_all(trace_file)
    assert len(rows) == 1
    assert rows[0]["retry_count"] == 2
    assert fake_api_key not in trace_file.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_client_streaming_sse_reasoning_and_tool_calls(httpx_mock, tmp_path: Path) -> None:
    trace_file = tmp_path / "stream_trace.jsonl"
    cfg = ModelConfig(
        name="qwen4-max",
        base_url="https://api.example.invalid/v1",
        api_key="k",
        max_retries=0,
        temperature=None,
        seed=None,
    )
    sse_lines = [
        'data: {"model":"qwen4-max","choices":[{"delta":{"reasoning_content":"step 1 "},"finish_reason":null}]}',
        'data: {"model":"qwen4-max","choices":[{"delta":{"reasoning_content":"step 2"},"finish_reason":null}]}',
        'data: {"model":"qwen4-max","choices":[{"delta":{"content":"{\\"ans\\": "},"finish_reason":null}]}',
        'data: {"model":"qwen4-max","choices":[{"delta":{"content":"96}","tool_calls":[{"index":0,"id":"tc1","type":"function","function":{"name":"lookup_slo","arguments":"{\\"svc\\":"}}]},"finish_reason":null}]}',
        'data: {"model":"qwen4-max","choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"api\\"}"}}]},"finish_reason":"tool_calls"}]}',
        'data: {"model":"qwen4-max","choices":[],"usage":{"prompt_tokens":100,"completion_tokens":35,"total_tokens":135,"prompt_tokens_details":{"cached_tokens":80},"completion_tokens_details":{"reasoning_tokens":15}}}',
        "data: [DONE]",
    ]
    httpx_mock.add_response(
        method="POST",
        url="https://api.example.invalid/v1/chat/completions",
        status_code=200,
        headers={"content-type": "text/event-stream", "x-request-id": "req-sse-1"},
        text="\n\n".join(sse_lines) + "\n\n",
    )

    client = LLMClient(cfg, trace_jsonl=trace_file, namespace="test-sse")
    try:
        resp = await client.chat(
            [{"role": "user", "content": "check api"}],
            stream=True,
            label="sse-demo",
            verification_contract=VerificationContract(
                allowed_tools=frozenset({"lookup_slo"}), expect_tool_call=True
            ),
        )
    finally:
        await client.close()

    assert resp.text == '{"ans": 96}'
    assert resp.reasoning_content == "step 1 step 2"
    assert resp.cached_tokens == 80
    assert resp.reasoning_tokens == 15
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0]["function"]["name"] == "lookup_slo"
    assert json.loads(resp.tool_calls[0]["function"]["arguments"]) == {"svc": "api"}
    assert resp.trace is not None
    assert resp.trace.verdict == VERDICT_HEALTHY
    assert resp.trace.attempts[0].server_request_id == "req-sse-1"
    assert resp.trace.attempts[0].ttft_reasoning_ms is not None
    assert resp.trace.attempts[0].ttft_answer_ms is not None

    # Render SVG waterfall & HTML autopsy report via both Python API and CLI --from-jsonl
    svg = render_svg_waterfall_bar(resp.trace.waterfall_segments())
    assert "<svg" in svg and "<rect" in svg

    j_p, m_p, h_p = save_trace_autopsy_report(TraceWriter.load_all(trace_file), tmp_path / "out")
    assert j_p.exists() and m_p.exists() and h_p.exists()
    html_txt = h_p.read_text(encoding="utf-8")
    assert "LLM API TRACE · 6-LAYER VERIFIER" in html_txt
    assert "req-sse-1" in html_txt
    assert "6-Layer Health Verification (L1–L6)" in html_txt

    runner = CliRunner()
    res = runner.invoke(
        cli.main,
        ["trace-probe", "--from-jsonl", str(trace_file), "-o", str(tmp_path / "cli_out")],
    )
    assert res.exit_code == 0, res.output
    assert (tmp_path / "cli_out" / "trace_autopsy_report.html").is_file()


@pytest.mark.asyncio
async def test_client_terminal_error_still_writes_trace_jsonl(httpx_mock, tmp_path: Path) -> None:
    trace_file = tmp_path / "err_trace.jsonl"
    cfg = ModelConfig(
        name="qwen4-max",
        base_url="https://api.example.invalid/v1",
        api_key="k",
        max_retries=0,
    )
    httpx_mock.add_response(
        method="POST",
        url="https://api.example.invalid/v1/chat/completions",
        status_code=503,
        headers={"x-request-id": "req-503"},
        text="service unavailable",
    )
    client = LLMClient(cfg, trace_jsonl=trace_file)
    try:
        with pytest.raises(httpx.HTTPStatusError):
            await client.chat([{"role": "user", "content": "fail"}], label="err-case")
    finally:
        await client.close()

    rows = TraceWriter.load_all(trace_file)
    assert len(rows) == 1
    assert rows[0]["verdict"] == VERDICT_INFRA_DEGRADED
    assert rows[0]["attempts"][0]["http_status"] == 503
    assert rows[0]["attempts"][0]["server_request_id"] == "req-503"
