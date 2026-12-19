"""Offline unit tests for Step 1 API boundary ladders and observability HTML reporter."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from llm_benchmark.api.client import APIResponse
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios.ladder import (
    build_grammar_stress_cases,
    build_multihop_corpus,
    build_tool_catalog,
    classify_exception,
    run_api_boundary_ladders,
    run_context_hop_ladder,
    run_tool_scale_ladder,
    save_ladder_report,
)
from llm_benchmark.scenarios.observability import (
    render_suite_observability_html,
    render_svg_grouped_bars,
    render_svg_line_chart,
)
from llm_benchmark.scenarios.profiles import (
    discover_profiles,
    parse_model_profile_specs,
)


def _http_err(status: int, body: str) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    resp = httpx.Response(status, text=body, request=req)
    return httpx.HTTPStatusError(f"HTTP {status}", request=req, response=resp)


def test_tool_catalog_uniqueness_and_scaling() -> None:
    cat80 = build_tool_catalog(80)
    assert len(cat80) == 80
    names80 = [t["function"]["name"] for t in cat80]
    assert len(set(names80)) == 80
    assert all(
        set(t["function"]["parameters"]["required"])
        == {"cluster_id", "target_name", "max_retries", "dry_run"}
        for t in cat80
    )

    cat120 = build_tool_catalog(120)
    assert len(cat120) == 120
    assert len({t["function"]["name"] for t in cat120}) == 120


def test_multihop_corpus_depth_ordering_and_scaling() -> None:
    small = build_multihop_corpus(8000, "a1b2c3d4")
    large = build_multihop_corpus(32000, "e5f6a7b8")
    assert large["char_len"] > small["char_len"] * 3

    text = small["corpus"]
    i_brief = text.index("INCIDENT_BRIEF")
    i_stale = text.index("SUPERSEDED")
    i_active_rt = text.index("ROUTING_MANIFEST (EPOCH-")
    assert i_brief < i_stale
    assert i_active_rt > i_brief
    assert small["expected_cold"]["shard_id"] in text
    assert small["expected_cold"]["trace_code"] in text
    assert small["expected_warm"]["owner_team"] in text
    assert small["stale_markers"]["stale_shard"] in text


def test_classify_exception_taxonomy() -> None:
    assert classify_exception(_http_err(429, "rate limit"))[0] == "http_429"
    assert classify_exception(_http_err(413, "payload too large"))[0] == "context_limit"
    assert (
        classify_exception(_http_err(400, "maximum context length exceeded"))[0] == "context_limit"
    )
    assert (
        classify_exception(_http_err(400, "sandbox grammar compile timed out"))[0]
        == "grammar_compile_timeout"
    )
    assert classify_exception(_http_err(400, "invalid param foo"))[0] == "http_400"
    assert classify_exception(_http_err(503, "backend overloaded"))[0] == "http_5xx"
    assert classify_exception(httpx.ReadTimeout("timed out"))[0] == "timeout"


def test_parse_model_profile_specs() -> None:
    profs = discover_profiles()
    pairs = parse_model_profile_specs(
        "qwen4-max:fair-default,glm-5.4:thinking-low,deepseek-v4.1-flash-1214",
        profs,
        fallback_profile=profs["thinking-low"],
    )
    assert [(m, p.name) for m, p in pairs] == [
        ("qwen4-max", "fair-default"),
        ("glm-5.4", "thinking-low"),
        ("deepseek-v4.1-flash-1214", "thinking-low"),
    ]
    with pytest.raises(ValueError, match="Unknown profile"):
        parse_model_profile_specs(
            "m1:does-not-exist", profs, fallback_profile=profs["fair-default"]
        )


@pytest.mark.asyncio
async def test_tool_scale_ladder_detects_breaking_point() -> None:
    cfg = ModelConfig(name="mock-model", base_url="https://example.invalid/v1", api_key="k")
    prof = discover_profiles()["fair-default"]

    async def fake_chat(self, messages, **kwargs):
        tools = kwargs.get("tools") or []
        n = len(tools)
        user_txt = messages[-1]["content"]
        if "UNSUPPORTED_TOOL" in user_txt:
            # Hallucinate a tool once catalog reaches 24
            if n >= 24:
                return APIResponse(
                    text="",
                    token_usage=120,
                    latency_ms=40.0,
                    prompt_tokens=100,
                    completion_tokens=20,
                    tool_calls=[
                        {"function": {"name": tools[0]["function"]["name"], "arguments": "{}"}}
                    ],
                )
            return APIResponse(
                text="UNSUPPORTED_TOOL",
                token_usage=110,
                latency_ms=30.0,
                prompt_tokens=100,
                completion_tokens=10,
            )
        # Positive probe: call the exact buried tool at 0.68 * n
        target = tools[int(n * 0.68)]["function"]["name"]
        args = {
            "cluster_id": f"eu-west-{(n % 7) + 1}",
            "target_name": f"svc-node-{n:03d}",
            "max_retries": 3 + (n % 4),
            "dry_run": (n % 16) == 0,
        }
        return APIResponse(
            text="",
            token_usage=140,
            latency_ms=50.0,
            prompt_tokens=110,
            completion_tokens=30,
            tool_calls=[{"function": {"name": target, "arguments": json.dumps(args)}}],
        )

    with patch("llm_benchmark.scenarios.ladder.LLMClient.chat", new=fake_chat):
        res = await run_tool_scale_ladder(cfg, profile=prof, rungs=(8, 24))

    assert res["max_clean_rung"] == 8
    assert res["first_breaking_rung"] == 24
    assert res["rungs"][0]["accuracy"] == 1.0
    assert res["rungs"][1]["abstain_class"] == "hallucinated_tool"


@pytest.mark.asyncio
async def test_context_hop_ladder_cache_hit_and_ceiling_skip() -> None:
    cfg = ModelConfig(name="mock-model", base_url="https://example.invalid/v1", api_key="k")
    prof = discover_profiles()["fair-default"]
    seen_prefixes: list[str] = []

    async def fake_chat(self, messages, **kwargs):
        sys_txt = messages[0]["content"]
        user_txt = messages[1]["content"]
        if len(sys_txt) > 50_000:
            raise _http_err(400, "maximum context length exceeded: 65536")
        is_warm = sys_txt in seen_prefixes
        seen_prefixes.append(sys_txt)
        if "owner_team" in user_txt:
            # Extract expected warm values from corpus
            team = sys_txt.split("status: ACTIVE\n")[1].split("owner_team: ")[1].splitlines()[0]
            reg = (
                sys_txt.split("status: ACTIVE\n")[1].split("secondary_region: ")[1].splitlines()[0]
            )
            port = int(
                sys_txt.split("=== SHARD_CONFIG (ACTIVE) ===")[1]
                .split("backup_port: ")[1]
                .splitlines()[0]
            )
            return APIResponse(
                text=json.dumps({"owner_team": team, "secondary_region": reg, "backup_port": port}),
                token_usage=4100,
                latency_ms=120.0,
                prompt_tokens=4000,
                completion_tokens=100,
                cached_tokens=3600 if is_warm else 0,
            )
        shard = sys_txt.split("status: ACTIVE\n")[1].split("shard_id: ")[1].splitlines()[0]
        sec = sys_txt.split("=== SHARD_CONFIG (ACTIVE) ===")[1]
        base = int(sec.split("base_timeout_ms: ")[1].splitlines()[0])
        mult = int(sec.split("retry_multiplier: ")[1].splitlines()[0])
        log_line = [ln for ln in sys_txt.splitlines() if f"shard_id={shard}" in ln][0]
        burst = int(log_line.split("burst_penalty_ms=")[1].split()[0])
        trace = log_line.split("trace_code=")[1].split()[0]
        return APIResponse(
            text=json.dumps(
                {
                    "shard_id": shard,
                    "trace_code": trace,
                    "effective_budget_ms": base * mult + burst,
                }
            ),
            token_usage=4100,
            latency_ms=480.0,
            prompt_tokens=4000,
            completion_tokens=100,
            cached_tokens=0,
        )

    with patch("llm_benchmark.scenarios.ladder.LLMClient.chat", new=fake_chat):
        res = await run_context_hop_ladder(cfg, profile=prof, rungs=(4000, 32000, 64000))

    assert res["max_clean_rung"] == 4000
    assert res["first_breaking_rung"] == 32000
    assert res["peak_warm_cache_hit_pct"] == 90.0
    assert res["rungs"][0]["cache_speedup"] == 4.0
    assert res["rungs"][1]["cold_class"] == "context_limit"
    assert res["rungs"][2]["skipped_above_ceiling"] is True


@pytest.mark.asyncio
async def test_concurrency_grammar_ladder_and_observability_bundle(tmp_path: Path) -> None:
    cfg = ModelConfig(
        name="mock-model",
        base_url="https://example.invalid/compatible-mode/v1",
        api_key="k",
    )
    prof = discover_profiles()["fair-default"]
    call_counter = {"n": 0}

    async def fake_chat(self, messages, **kwargs):
        call_counter["n"] += 1
        rf = kwargs.get("response_format")
        if rf is not None:
            name = rf["json_schema"]["name"]
            if name == "deep_policy_ast":
                raise _http_err(400, "sandbox grammar compile timed out")
            if name == "flat_alert":
                return APIResponse(
                    text=json.dumps(
                        {
                            "service": "checkout-api",
                            "severity": "high",
                            "affected_hosts": 4,
                            "auto_mitigated": False,
                        }
                    ),
                    token_usage=80,
                    latency_ms=65.0,
                    prompt_tokens=40,
                    completion_tokens=40,
                )
            return APIResponse(
                text=json.dumps(
                    {
                        "release": "v2.14.0",
                        "rollback_policy": "auto_on_p99_breach",
                        "stages": [
                            {"region": "us-east-1", "traffic_pct": 10, "gate": "canary_slo"},
                            {"region": "eu-central-1", "traffic_pct": 50, "gate": "error_budget"},
                        ],
                    }
                ),
                token_usage=120,
                latency_ms=95.0,
                prompt_tokens=60,
                completion_tokens=60,
            )

        user_txt = messages[-1]["content"]
        # Trigger a 429 on slot 3 of concurrency burst
        if "Slot 3:" in user_txt and self._config.provider == "openai":
            raise _http_err(429, "Too Many Requests")
        expr = user_txt.split("compute ")[1].rstrip(".")
        val = eval(expr, {"__builtins__": {}}, {})  # noqa: S307 - controlled test fixture
        slot = int(user_txt.split("Slot ")[1].split(":")[0])
        return APIResponse(
            text=json.dumps({"slot": slot, "answer": val}),
            token_usage=50,
            latency_ms=42.0,
            prompt_tokens=30,
            completion_tokens=20,
        )

    with (
        patch("llm_benchmark.scenarios.ladder.LLMClient.chat", new=fake_chat),
        patch("llm_benchmark.scenarios.ladder.LLMClient.close", new=AsyncMock()),
    ):
        report = await run_api_boundary_ladders(
            cfg,
            [("mock-model", prof)],
            ladders=("concurrency-grammar",),
            concurrency_rungs=(1, 4),
            grammar_trials=1,
            include_anthropic=True,
            cooldown_s=0.0,
        )

    kr = report["concurrency_grammar"][0]
    assert kr["first_429_concurrency"] == 4
    assert kr["total_grammar_compile_timeouts"] == 1
    assert len(kr["protocol_comparison"]) == 2
    assert len(build_grammar_stress_cases()) == 3

    json_p, md_p, html_p = save_ladder_report(report, tmp_path)
    assert json_p.exists() and md_p.exists() and html_p.exists()
    html_text = html_p.read_text(encoding="utf-8")
    assert "STEP 1 · API BOUNDARY LADDER" in html_text
    assert "data-report-explorer" in html_text
    assert "<svg" in html_text
    assert "https://cdn." not in html_text


def test_suite_observability_html_and_svg_charts() -> None:
    line_svg = render_svg_line_chart(
        title="Test Curve",
        x_labels=["8", "24", "48"],
        series=[{"label": "m1", "values": [100.0, 90.0, 50.0]}],
        y_unit="%",
    )
    bar_svg = render_svg_grouped_bars(
        title="Test Bars",
        categories=["s1", "s2"],
        series=[{"label": "m1", "values": [100.0, 75.0]}],
    )
    assert "<svg" in line_svg and "<path" in line_svg
    assert "<svg" in bar_svg and "<rect" in bar_svg

    fake_suite_report = {
        "runs": [
            {
                "suite": "demo-suite",
                "model": "qwen4-max",
                "profile": "fair-default",
                "score": 0.5,
                "passed": 1,
                "cases": 2,
                "latency_p50_ms": 120.0,
                "latency_p95_ms": 240.0,
                "items": [
                    {
                        "case_id": "c1",
                        "description": "first <script>alert(1)</script>",
                        "score": 1.0,
                        "detail": "ok",
                        "latency_ms": 120.0,
                        "prompt_tokens": 50,
                        "completion_tokens": 20,
                        "reasoning_tokens": 5,
                        "total_tokens": 70,
                        "finish_reason": "stop",
                        "truncated": False,
                        "error": None,
                    },
                    {
                        "case_id": "c2",
                        "description": "second",
                        "score": 0.0,
                        "detail": "wrong",
                        "latency_ms": 240.0,
                        "prompt_tokens": 60,
                        "completion_tokens": 30,
                        "reasoning_tokens": 10,
                        "total_tokens": 90,
                        "finish_reason": "length",
                        "truncated": True,
                        "error": None,
                    },
                ],
            }
        ]
    }
    html_out = render_suite_observability_html(
        fake_suite_report, title="Suite Obs", subtitle="test"
    )
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "<script>alert(1)</script>" not in html_out
    assert "data-report-explorer" in html_out
    assert "50.0%" in html_out
