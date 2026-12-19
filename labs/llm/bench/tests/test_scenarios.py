"""Tests for multi-scenario, multi-modal suites, vision PNG generator, and bugfixes."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from llm_benchmark import cli
from llm_benchmark.api.client import APIResponse, DecisionAPIResponse, LLMClient
from llm_benchmark.config import ModelConfig
from llm_benchmark.metrics.math_metrics import math_score
from llm_benchmark.scenarios import (
    list_suites,
    run_chat_suite,
    run_protocol_parity_suite,
    run_systemone_suite,
    write_suite_report,
)
from llm_benchmark.scenarios.suites import (
    build_code_debug_cases,
    build_reasoning_math_cases,
    build_structured_json_cases,
    build_systemone_cases,
    build_tool_calling_cases,
    build_vision_synthetic_cases,
    grade_systemone_case,
)
from llm_benchmark.scenarios.vision_gen import (
    inspect_png_header,
    make_anomaly_grid_png,
    make_bar_chart_png,
    make_digit_matrix_png,
    make_quadrant_color_png,
    make_shape_count_png,
    png_sha256,
)


def test_math_score_handles_thousands_commas():
    """Regression: comma-formatted answers like '#### 1,234' must match '1234'."""
    assert math_score("#### 1,234", "1234") == 1.0
    assert math_score("Total weight is 2,592.", "2592") == 1.0


def test_extract_runnable_code_strips_markdown_fences_and_keeps_imports():
    fenced = "```python\ndef add(a: int, b: int) -> int:\n    return a + b\n```"
    prompt = "from typing import List\n\ndef add(a: int, b: int) -> int:\n    pass\n"
    code = cli._extract_runnable_code(fenced, prompt, {"entry_point": "add"})
    assert "```" not in code
    assert "from typing import List" in code
    assert "return a + b" in code


def test_vision_png_generators_are_valid_and_deterministic():
    images = [
        make_quadrant_color_png(),
        make_shape_count_png(red_squares=3, blue_bars=2),
        make_bar_chart_png([("A", 30, "blue"), ("B", 85, "green")]),
        make_digit_matrix_png([[2, 7, 6], [9, 5, 1], [4, 3, 8]]),
        make_anomaly_grid_png(4, 4, 3, 2),
    ]
    for img in images:
        info = inspect_png_header(img)
        assert info["valid"] is True
        assert info["width"] > 0 and info["height"] > 0
        assert info["color_type"] == 2
    assert png_sha256(make_quadrant_color_png()) == png_sha256(make_quadrant_color_png())


def test_scenario_graders_accept_valid_and_reject_invalid_or_truncated():
    math_case = build_reasoning_math_cases()[0]
    assert math_case.grader(APIResponse(text="#### 2,592", token_usage=10, latency_ms=5))[0] == 1.0
    assert (
        math_case.grader(
            APIResponse(text="#### 2592", token_usage=10, latency_ms=5, finish_reason="length")
        )[0]
        == 0.0
    )

    json_case = build_structured_json_cases()[0]
    ok_payload = json.dumps(
        {
            "service": "query-planner",
            "severity": "P1",
            "oom_killed": True,
            "affected_nodes": 3,
            "error_codes": [502, 504],
        }
    )
    assert json_case.grader(APIResponse(text=ok_payload, token_usage=10, latency_ms=5))[0] == 1.0
    assert json_case.grader(APIResponse(text="not json", token_usage=10, latency_ms=5))[0] == 0.0

    tool_cases = {c.case_id: c for c in build_tool_calling_cases()}
    parallel_resp = APIResponse(
        text="",
        token_usage=20,
        latency_ms=5,
        finish_reason="tool_calls",
        tool_calls=[
            {"function": {"name": "get_weather", "arguments": '{"city":"北京","unit":"celsius"}'}},
            {"function": {"name": "get_weather", "arguments": '{"city":"上海","unit":"celsius"}'}},
        ],
    )
    assert tool_cases["tool_parallel_two_cities"].grader(parallel_resp)[0] == 1.0
    abstain_ok = APIResponse(
        text="MVCC（多版本并发控制）通过维护数据多版本快照避免读写互相阻塞。",
        token_usage=20,
        latency_ms=5,
    )
    assert tool_cases["tool_negative_abstention"].grader(abstain_ok)[0] == 1.0
    assert tool_cases["tool_negative_abstention"].grader(parallel_resp)[0] == 0.0

    debug_case = build_code_debug_cases()[1]
    debug_ok = json.dumps(
        {"bug_line": 1, "bug_type": "mutable_default", "fix_summary": "Use None default"}
    )
    assert debug_case.grader(APIResponse(text=debug_ok, token_usage=10, latency_ms=5))[0] == 1.0

    vision_cases = build_vision_synthetic_cases()
    assert len(vision_cases) == 5
    quad_ok = json.dumps(
        {"top_left": "red", "top_right": "green", "bottom_left": "blue", "bottom_right": "yellow"}
    )
    assert vision_cases[0].grader(APIResponse(text=quad_ok, token_usage=10, latency_ms=5))[0] == 1.0


def test_systemone_grader():
    case = build_systemone_cases()[0]
    resp = DecisionAPIResponse(
        model="decision-model",
        answers={
            "category": {"type": "choice", "choice": "qa", "confidence": 0.96},
            "escalate": {"type": "noul", "noul": 0.04},
            "severity": {"type": "score", "score": 0.2},
        },
        input_tokens=80,
        latency_ms=42.0,
        server_latency_ms=25.0,
    )
    score, info = grade_systemone_case(case, resp)
    assert score == 1.0
    assert info["choice_ok"] is True
    assert info["escalate_ok"] is True


@pytest.mark.asyncio
async def test_auto_omits_temperature_and_glm54_safe_thinking(httpx_mock, tmp_path):
    base = "https://mock.example/compatible-mode/v1"
    # auto model: must omit temperature
    httpx_mock.add_response(
        url=base + "/chat/completions",
        json={
            "model": "auto",
            "choices": [{"message": {"content": "#### 2592"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        },
    )
    auto_client = LLMClient(
        ModelConfig(name="auto", base_url=base, api_key="k", trust_env=False, max_retries=0)
    )
    try:
        resp = await auto_client.chat([{"role": "user", "content": "hi"}])
        assert resp.text == "#### 2592"
        body = json.loads(httpx_mock.get_requests()[-1].content)
        assert "temperature" not in body
    finally:
        await auto_client.close()

    # glm-5.4 with thinking_mode='off' must send reasoning_effort='low', NOT enable_thinking=False
    for _ in range(5):
        httpx_mock.add_response(
            url=base + "/chat/completions",
            json={
                "model": "glm-5.4",
                "choices": [
                    {
                        "message": {"content": "#### 2592", "reasoning_content": "plan"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 8,
                    "completion_tokens_details": {"reasoning_tokens": 4},
                    "total_tokens": 18,
                },
            },
        )
    glm_cfg = ModelConfig(
        name="glm-5.4", base_url=base, api_key="k", trust_env=False, max_retries=0
    )
    ledger_db = tmp_path / "usage.db"
    summary = await run_chat_suite(
        glm_cfg, "reasoning-math", thinking_mode="off", ledger_db=ledger_db
    )
    assert summary["cases"] == 5
    assert summary["reasoning_tokens"] == 20
    req_body = json.loads(httpx_mock.get_requests()[-1].content)
    assert "enable_thinking" not in req_body
    assert req_body.get("reasoning_effort") == "low"


@pytest.mark.asyncio
async def test_protocol_parity_and_systemone_suites_with_mock_http(httpx_mock, tmp_path):
    oa_base = "https://mock.example/compatible-mode/v1"
    an_base = "https://mock.example/apps/anthropic"
    expected_answers = ["1086", "yes", "55"]
    for ans in expected_answers:
        httpx_mock.add_response(
            url=oa_base + "/chat/completions",
            json={
                "model": "qwen4-max",
                "choices": [{"message": {"content": ans}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            },
        )
        httpx_mock.add_response(
            url=an_base + "/v1/messages",
            json={
                "model": "qwen4-max",
                "stop_reason": "end_turn",
                "content": [
                    {"type": "thinking", "thinking": "checked"},
                    {"type": "text", "text": ans},
                ],
                "usage": {"input_tokens": 10, "output_tokens": 2},
            },
        )
    cfg = ModelConfig(
        name="qwen4-max", base_url=oa_base, api_key="k", trust_env=False, max_retries=0
    )
    parity = await run_protocol_parity_suite(cfg)
    assert parity["score"] == 1.0
    assert parity["passed"] == 3

    sys1_answers = [
        ("qa", 0.05, 0.2),
        ("billing", 0.15, 1.0),
        ("outage", 0.85, 2.3),
        ("outage", 0.99, 2.9),
    ]
    for choice, noul, sev in sys1_answers:
        httpx_mock.add_response(
            url=oa_base + "/systemone",
            json={
                "model": "decision-model",
                "request_id": "req-x",
                "answers": {
                    "category": {"type": "choice", "choice": choice, "confidence": 0.95},
                    "escalate": {"type": "noul", "noul": noul},
                    "severity": {"type": "score", "score": sev},
                },
                "usage": {"input_tokens": 60},
                "latency_ms": 30.0,
            },
        )
    sys1 = await run_systemone_suite(cfg)
    assert sys1["score"] == 1.0
    assert sys1["monotonic_severity"] is True

    jpath, mpath = write_suite_report(
        [parity, sys1], endpoint_base_url=oa_base, output_dir=tmp_path
    )
    assert jpath.is_file() and mpath.is_file()
    assert "protocol-parity" in mpath.read_text(encoding="utf-8")


def test_suite_cli_list():
    runner = CliRunner()
    res = runner.invoke(cli.main, ["suite", "--list"])
    assert res.exit_code == 0
    for name in list_suites():
        assert name in res.output
