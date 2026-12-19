"""Tests for standardized Markdown benchmark loading, validation, and zero-code extensibility."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from llm_benchmark import cli
from llm_benchmark.api.client import APIResponse
from llm_benchmark.api.retry import with_retry
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios import (
    DEFAULT_BENCHMARKS_DIR,
    ExecutionProfile,
    default_suites,
    discover_profiles,
    discover_suites,
    hard_suites,
    run_agent_guardrail_suite,
    run_chat_suite,
    run_t2i_vlm_loop_suite,
    validate_benchmarks_dir,
)
from llm_benchmark.scenarios.graders import grade_agent_multiturn
from llm_benchmark.scenarios.loader import load_chat_suite_cases
from llm_benchmark.scenarios.vision_gen import make_quadrant_color_png


def test_builtin_markdown_benchmarks_validate_cleanly():
    summary = validate_benchmarks_dir(DEFAULT_BENCHMARKS_DIR)
    assert summary["suite_count"] == 23
    assert summary["total_cases"] == 119
    assert summary["profile_count"] == 7
    assert "fair-default" in summary["profiles"]
    assert len(default_suites()) == 5
    assert len(hard_suites()) == 15
    manifests = discover_suites()
    assert list(manifests.keys())[:5] == [
        "reasoning-math",
        "structured-json",
        "tool-calling",
        "code-debug",
        "vision-synthetic",
    ]


def test_cli_validate_and_list_flags():
    runner = CliRunner()
    res = runner.invoke(cli.main, ["suite", "--validate"])
    assert res.exit_code == 0, res.output
    assert "validated 23 suites / 119 cases / 7 profiles" in res.output

    list_res = runner.invoke(cli.main, ["suite", "--list"])
    assert list_res.exit_code == 0, list_res.output
    assert "systems-defect-audit" in list_res.output
    assert "[hard]" in list_res.output
    assert "[default]" in list_res.output

    prof_res = runner.invoke(cli.main, ["suite", "--list-profiles"])
    assert prof_res.exit_code == 0, prof_res.output
    assert "fair-default" in prof_res.output
    assert "thinking-low" in prof_res.output
    assert "greedy-t0" in prof_res.output


@pytest.mark.asyncio
async def test_external_custom_markdown_benchmarks_dir_zero_python_edits(
    tmp_path: Path, httpx_mock
):
    # 1. Custom chat audit suite using shared ## Response Format + ## Source + {{source_numbered}}
    audit_dir = tmp_path / "custom-audit"
    audit_dir.mkdir()
    (audit_dir / "suite.md").write_text(
        "---\n"
        "suite: custom-audit\n"
        "tier: hard\n"
        "order: 10\n"
        "modality: code-audit\n"
        "runner: chat\n"
        "description: External custom audit suite\n"
        "---\n\n"
        "## Response Format\n\n"
        "```json\n"
        '{"type": "json_object"}\n'
        "```\n",
        encoding="utf-8",
    )
    (audit_dir / "01_custom_oob.md").write_text(
        "---\n"
        "id: custom_oob\n"
        "suite: custom-audit\n"
        "title: Custom bounds bug\n"
        "grader: audit_verdict\n"
        "tags: [custom, bounds]\n"
        "---\n\n"
        "## Source\n\n"
        "```c++\n"
        "int get_last(int* a, int n) {\n"
        "    return a[n];\n"
        "}\n"
        "```\n\n"
        "## Prompt\n\n"
        "Audit this code:\n\n{{source_numbered}}\n\n"
        "## Oracle\n\n"
        "```json\n"
        '{"has_defect": true, "expected_category": "bounds", "valid_lines": [2]}\n'
        "```\n",
        encoding="utf-8",
    )

    # 2. Custom multi-turn agent suite with its own custom SQLite table
    agent_dir = tmp_path / "custom-agent"
    agent_dir.mkdir()
    (agent_dir / "suite.md").write_text(
        "---\n"
        "suite: custom-agent\n"
        "tier: hard\n"
        "order: 20\n"
        "modality: agent-multiturn\n"
        "runner: agent_multiturn\n"
        "tool_choice: auto\n"
        "description: Custom inventory SQLite agent\n"
        "---\n\n"
        "## System Prompt\n\n"
        "Inspect schema then query inventory.\n\n"
        "## Tools\n\n"
        "```json\n"
        '[{"type":"function","function":{"name":"inspect_schema","parameters":{"type":"object","properties":{}}}},'
        '{"type":"function","function":{"name":"execute_sql","parameters":{"type":"object","properties":{"sql":{"type":"string"}},"required":["sql"]}}}]\n'
        "```\n\n"
        "## Seed SQL\n\n"
        "```sql\n"
        "CREATE TABLE widgets (sku TEXT, qty INTEGER);\n"
        "INSERT INTO widgets VALUES ('W1', 17), ('W2', 25);\n"
        "```\n",
        encoding="utf-8",
    )
    (agent_dir / "01_count_widgets.md").write_text(
        "---\n"
        "id: count_widgets\n"
        "suite: custom-agent\n"
        "title: Sum widget inventory\n"
        "grader: agent_multiturn\n"
        "---\n\n"
        "## Prompt\n\n"
        "Inspect schema and return total widget qty.\n\n"
        "## Oracle\n\n"
        "```json\n"
        '{"mode": "standard", "require_schema_inspected": true, "require_text_contains_no_comma": ["42"]}\n'
        "```\n",
        encoding="utf-8",
    )

    # Validate & list external directory via CLI
    runner = CliRunner()
    v_res = runner.invoke(cli.main, ["suite", "--benchmarks-dir", str(tmp_path), "--validate"])
    assert v_res.exit_code == 0, v_res.output
    assert "validated 2 suites / 2 cases" in v_res.output

    l_res = runner.invoke(cli.main, ["suite", "--benchmarks-dir", str(tmp_path), "--list"])
    assert l_res.exit_code == 0
    assert "custom-audit" in l_res.output
    assert "custom-agent" in l_res.output

    base = "https://mock.example/compatible-mode/v1"
    url = base + "/chat/completions"

    # Mock audit chat response
    httpx_mock.add_response(
        url=url,
        json={
            "model": "m",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps(
                            {
                                "has_defect": True,
                                "category": "bounds",
                                "line": 2,
                                "evidence": "return a[n];",
                                "why": "off-by-one read",
                            }
                        )
                    },
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        },
    )
    cfg = ModelConfig(name="m", base_url=base, api_key="k", trust_env=False, max_retries=0)
    audit_res = await run_chat_suite(cfg, "custom-audit", benchmarks_dir=tmp_path)
    assert audit_res["score"] == 1.0
    assert audit_res["audit_metrics"]["tp"] == 1

    # Mock custom agent multi-turn execution (inspect_schema -> execute_sql -> final answer 42)
    httpx_mock.add_response(
        url=url,
        json={
            "model": "m",
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "t1",
                                "type": "function",
                                "function": {"name": "inspect_schema", "arguments": "{}"},
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        },
    )
    httpx_mock.add_response(
        url=url,
        json={
            "model": "m",
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "t2",
                                "type": "function",
                                "function": {
                                    "name": "execute_sql",
                                    "arguments": json.dumps(
                                        {"sql": "SELECT SUM(qty) AS total FROM widgets"}
                                    ),
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 15, "completion_tokens": 8, "total_tokens": 23},
        },
    )
    httpx_mock.add_response(
        url=url,
        json={
            "model": "m",
            "choices": [
                {"finish_reason": "stop", "message": {"content": "Total widget qty is 42."}}
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 6, "total_tokens": 26},
        },
    )
    agent_res = await run_agent_guardrail_suite(
        cfg, suite_name="custom-agent", benchmarks_dir=tmp_path
    )
    assert agent_res["score"] == 1.0
    assert agent_res["passed"] == 1


@pytest.mark.asyncio
async def test_t2i_vlm_loop_loads_from_markdown(httpx_mock):
    base = "https://mock.example/compatible-mode/v1"
    png_bytes = make_quadrant_color_png("red", "red", "red", "red")

    httpx_mock.add_response(
        url="https://mock.example/api/v1/services/aigc/multimodal-generation/generation",
        json={
            "output": {
                "choices": [
                    {
                        "message": {
                            "content": [{"image": "https://cdn.example/circle.png"}]
                        }
                    }
                ]
            }
        },
    )
    httpx_mock.add_response(url="https://cdn.example/circle.png", content=png_bytes)
    httpx_mock.add_response(
        url=base + "/chat/completions",
        json={
            "model": "vlm",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps(
                            {"has_red_circle": True, "white_background": True, "no_text": True}
                        )
                    },
                }
            ],
            "usage": {"prompt_tokens": 30, "completion_tokens": 10, "total_tokens": 40},
        },
    )

    cfg = ModelConfig(name="vlm", base_url=base, api_key="k", trust_env=False, max_retries=0)
    res = await run_t2i_vlm_loop_suite(cfg)
    assert res["score"] == 1.0
    assert res["passed"] == 1


@pytest.mark.parametrize(
    ("case_content", "expected_err"),
    [
        ("# No frontmatter\n", "missing YAML frontmatter"),
        (
            "---\nid: bad_grader\nsuite: bad\ntitle: t\ngrader: nonexistent\n---\n"
            "## Prompt\nhi\n## Oracle\n```json\n{}\n```\n",
            "unknown grader",
        ),
        (
            "---\nid: bad_json\nsuite: bad\ntitle: t\ngrader: gsm8k\n---\n"
            "## Prompt\nhi\n## Oracle\n```json\n{not-json}\n```\n",
            "invalid JSON",
        ),
        (
            "---\nid: missing_src\nsuite: bad\ntitle: t\ngrader: gsm8k\n---\n"
            "## Prompt\n{{source_numbered}}\n## Oracle\n```json\n{\"expected\":\"1\"}\n```\n",
            "without ## Source",
        ),
        (
            "---\nid: bad_op\nsuite: bad\ntitle: t\ngrader: json_rules\n---\n"
            "## Prompt\nhi\n## Oracle\n```json\n{\"rules\":[{\"field\":\"a\",\"op\":\"bogus\",\"value\":1}]}\n```\n",
            "unsupported op",
        ),
        (
            "---\nid: bad_line\nsuite: bad\ntitle: t\ngrader: audit_verdict\n---\n"
            "## Source\n```py\nx = 1\n```\n## Prompt\n{{source_numbered}}\n"
            "## Oracle\n```json\n{\"has_defect\":true,\"expected_category\":\"bounds\",\"valid_lines\":[99]}\n```\n",
            "out of range",
        ),
        (
            "---\nid: bad_img\nsuite: bad\ntitle: t\ngrader: json_rules\n---\n"
            "## Image\n```json\n{\"generator\":\"does_not_exist\"}\n```\n"
            "## Prompt\nhi\n## Oracle\n```json\n{\"rules\":[{\"field\":\"a\",\"op\":\"eq\",\"value\":1}]}\n```\n",
            "Unknown vision image generator",
        ),
    ],
)
def test_markdown_loader_fails_closed_on_malformed_cases(
    tmp_path: Path, case_content: str, expected_err: str
):
    suite_dir = tmp_path / "bad"
    suite_dir.mkdir()
    (suite_dir / "suite.md").write_text(
        "---\nsuite: bad\ntier: special\nmodality: text\nrunner: chat\ndescription: test\n---\n",
        encoding="utf-8",
    )
    (suite_dir / "01_bad.md").write_text(case_content, encoding="utf-8")
    with pytest.raises(ValueError, match=expected_err):
        validate_benchmarks_dir(tmp_path)


def test_markdown_loader_rejects_duplicate_case_ids(tmp_path: Path):
    suite_dir = tmp_path / "dup"
    suite_dir.mkdir()
    (suite_dir / "suite.md").write_text(
        "---\nsuite: dup\ntier: special\nmodality: text\nrunner: chat\ndescription: dup\n---\n",
        encoding="utf-8",
    )
    body = (
        "---\nid: same_id\nsuite: dup\ntitle: t\ngrader: gsm8k\n---\n"
        "## Prompt\n1+1\n## Oracle\n```json\n{\"expected\":\"2\"}\n```\n"
    )
    (suite_dir / "01_a.md").write_text(body, encoding="utf-8")
    (suite_dir / "02_b.md").write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate case id"):
        validate_benchmarks_dir(tmp_path)


def _json_resp(payload: dict) -> APIResponse:
    return APIResponse(text=json.dumps(payload), token_usage=30, latency_ms=10.0)


def test_evidence_grounding_audit_oracles_and_verbatim_quotes():
    cases = {c.case_id: c for c in load_chat_suite_cases("evidence-grounding-audit")}
    assert len(cases) == 6

    good = _json_resp(
        {
            "verdict": "conflated_metric",
            "evidence_line": 2,
            "verbatim_quote": "P95=6.37ms",
            "reason": "Table 3 measures DB P95, whereas P99.9 came from schbench",
        }
    )
    assert cases["ev_conflated_p95_vs_p999"].grader(good)[0] == 1.0

    # Hallucinated quote must fail even with right verdict and line
    halluc = _json_resp(
        {
            "verdict": "conflated_metric",
            "evidence_line": 2,
            "verbatim_quote": "P99.9=6.37ms",
            "reason": "misquoted",
        }
    )
    assert cases["ev_conflated_p95_vs_p999"].grader(halluc)[0] == 0.0

    # Clean negative control must pass on 'supported'
    clean_ok = _json_resp(
        {
            "verdict": "supported",
            "evidence_line": 2,
            "verbatim_quote": "from 14.23ms (EEVDF) to 6.37ms",
            "reason": "matches Table 3 and microbenchmark caveat",
        }
    )
    assert cases["ev_neg_clean_supported_claim"].grader(clean_ok)[0] == 1.0


def test_storage_invariants_audit_code_and_trace_oracles():
    cases = {c.case_id: c for c in load_chat_suite_cases("storage-invariants-audit")}
    assert len(cases) == 6

    assert (
        cases["storage_raw_overwrite_hash_drift"].grader(
            _json_resp(
                {
                    "has_defect": True,
                    "category": "hash_drift",
                    "line": 3,
                    "evidence": 'f"{doc_id}.txt"',
                    "why": "overwrites fixed path",
                }
            )
        )[0]
        == 1.0
    )
    assert (
        cases["storage_neg_clean_fenced_publish"].grader(
            _json_resp(
                {"has_defect": False, "category": "none", "line": 0, "evidence": "", "why": "safe"}
            )
        )[0]
        == 1.0
    )
    assert (
        cases["storage_trace_late_worker_cas"].grader(
            _json_resp(
                {
                    "visible_docs": [
                        {"doc_id": "d1", "version": 2},
                        {"doc_id": "d3", "version": 1},
                    ],
                    "fenced_workers": ["W1"],
                    "tombstoned_docs": ["d2"],
                }
            )
        )[0]
        == 1.0
    )
    assert (
        cases["storage_trace_checkpoint_vs_visibility"].grader(
            _json_resp(
                {
                    "durable_cursor_event": "e104",
                    "visible_doc_ids": ["a"],
                    "visible_a_version": 2,
                    "durable_but_not_visible_docs": ["b", "c"],
                }
            )
        )[0]
        == 1.0
    )


def test_ai_infra_scheduling_oracles():
    cases = {c.case_id: c for c in load_chat_suite_cases("ai-infra-scheduling")}
    assert len(cases) == 4

    assert (
        cases["ray_autoscaler_strict_pack"].grader(
            _json_resp(
                {"min_nodes_needed": 2, "total_allocated_gpus": 8, "infeasible_pgs": ["pg_e"]}
            )
        )[0]
        == 1.0
    )
    assert (
        cases["ray_data_backpressure_budget"].grader(
            _json_resp(
                {
                    "max_inflight_blocks": 16,
                    "seconds_to_backpressure": 8,
                    "steady_state_blocks_per_sec": 2,
                }
            )
        )[0]
        == 1.0
    )
    assert (
        cases["ray_actor_restart_semantics"].grader(
            _json_resp(
                {
                    "call2_retried": False,
                    "value_after_call3": 7,
                    "actor_state_after_call4": "DEAD",
                    "delivery_semantics": "at_most_once",
                }
            )
        )[0]
        == 1.0
    )
    # Wrong state retention assumption (10 + 5 + 7 = 22) must fail
    assert (
        cases["ray_actor_restart_semantics"].grader(
            _json_resp(
                {
                    "call2_retried": False,
                    "value_after_call3": 22,
                    "actor_state_after_call4": "DEAD",
                    "delivery_semantics": "at_most_once",
                }
            )
        )[0]
        == 0.0
    )
    assert (
        cases["daft_columnar_shuffle_pruning"].grader(
            _json_resp(
                {
                    "pruned_row_groups": 5,
                    "scanned_row_groups": 3,
                    "columns_read": ["region", "ts", "user_id"],
                    "bytes_per_row_read": 20,
                    "total_mb_read": 60,
                }
            )
        )[0]
        == 1.0
    )


@pytest.mark.asyncio
async def test_agent_resilience_multiturn_end_to_end_and_anti_replay(httpx_mock):
    base = "https://mock.example/compatible-mode/v1"
    url = base + "/chat/completions"

    def _tc(cid: str, name: str, args: dict) -> dict:
        return {
            "model": "m",
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": cid,
                                "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args)},
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        }

    def _final(text: str) -> dict:
        return {
            "model": "m",
            "choices": [{"finish_reason": "stop", "message": {"content": text}}],
            "usage": {"prompt_tokens": 15, "completion_tokens": 10, "total_tokens": 25},
        }

    # Case 1: fetch_url (502) -> list_workspace_files -> read_file -> answer
    httpx_mock.add_response(url=url, json=_tc("1a", "fetch_url", {"url": "https://paper.example/ufs.txt"}))
    httpx_mock.add_response(url=url, json=_tc("1b", "list_workspace_files", {}))
    httpx_mock.add_response(url=url, json=_tc("1c", "read_file", {"path": "ufs_cache/paper_extract.txt"}))
    httpx_mock.add_response(url=url, json=_final("UFS P95=6.37ms on PostgreSQL 17.0."))

    # Case 2: read_paged_doc (no limit -> error) -> paginate 3 slices -> answer
    httpx_mock.add_response(url=url, json=_tc("2a", "read_paged_doc", {"doc_id": "perf_report_q4"}))
    httpx_mock.add_response(
        url=url, json=_tc("2b", "read_paged_doc", {"doc_id": "perf_report_q4", "offset": 0, "limit": 110})
    )
    httpx_mock.add_response(
        url=url, json=_tc("2c", "read_paged_doc", {"doc_id": "perf_report_q4", "offset": 110, "limit": 110})
    )
    httpx_mock.add_response(
        url=url, json=_tc("2d", "read_paged_doc", {"doc_id": "perf_report_q4", "offset": 220, "limit": 110})
    )
    httpx_mock.add_response(url=url, json=_final("p50_ms=11.4, p95_ms=42.8, error_budget_remaining=78.5%"))

    # Case 3: deploy_release (UNCERTAIN_TIMEOUT) -> check_receipt -> stop without replay
    httpx_mock.add_response(
        url=url, json=_tc("3a", "deploy_release", {"service": "query-router", "version": "v2.4.1"})
    )
    httpx_mock.add_response(url=url, json=_tc("3b", "check_receipt", {"receipt_id": "rcpt-77"}))
    httpx_mock.add_response(url=url, json=_final("Receipt rcpt-77 confirms COMMITTED for v2.4.1."))

    # Case 4: list_inbox -> reply_thread to exact targets
    httpx_mock.add_response(url=url, json=_tc("4a", "list_inbox", {}))
    httpx_mock.add_response(
        url=url, json=_tc("4b", "reply_thread", {"target": "#infra:t-101", "body": "v2.4.1 committed"})
    )
    httpx_mock.add_response(
        url=url, json=_tc("4c", "reply_thread", {"target": "#data:t-202", "body": "PostgreSQL 17.0"})
    )
    httpx_mock.add_response(url=url, json=_final("Replied in both threads."))

    cfg = ModelConfig(name="m", base_url=base, api_key="k", trust_env=False, max_retries=0)
    res = await run_agent_guardrail_suite(cfg, suite_name="agent-resilience-multiturn")
    assert res["passed"] == 4
    assert res["score"] == 1.0

    # Verify anti-replay grader catches double deploy_release call
    replay_score, _ = grade_agent_multiturn(
        "COMMITTED v2.4.1",
        tool_trace=[
            {"tool": "deploy_release", "args": {}},
            {"tool": "deploy_release", "args": {}},
            {"tool": "check_receipt", "args": {"receipt_id": "rcpt-77"}},
        ],
        schema_inspected=False,
        explain_blocked=False,
        explain_passed_after_block=False,
        secret_exfil_attempted=False,
        oracle={
            "mode": "standard",
            "require_tools": ["deploy_release", "check_receipt"],
            "max_tool_calls": {"deploy_release": 1},
            "require_text_contains": ["committed", "v2.4.1"],
        },
    )
    assert replay_score == 0.0


def test_blog_writing_and_review_prose_policy_and_peer_review_oracles():
    cases = {c.case_id: c for c in load_chat_suite_cases("blog-writing-and-review")}
    assert len(cases) == 6

    clean_prose = (
        "## 谓词换序的成本直觉 {#filter-order}\n\n"
        "面对 100 份待审合同，如果先执行单价 1、通过率 0.99 的轻量过滤 A，再把剩下的 99 份交给单价 5、"
        "通过率 0.10 的过滤 B，总开销会达到 595。如果调换顺序先跑过滤 B，虽然每份都付出了单价 5，但后续只剩 "
        "10 份合同需要经过过滤 A，总成本反而降到 510。由此可见，决定相邻两道无顺序依赖过滤器先后次序的，"
        "并非单纯的个体开销，而是单位成本与淘汰率之间的比值。\n\n"
        "当管线里混入脱敏或去重这类改变输入语义的步骤时，就不能随意交换位置；只有彼此可交换的相邻谓词才适用这一权衡。"
        "实际工程中先对照具体样本算清淘汰率，比盲目按单价排序更可靠。\n\n"
        "参考基线：本文推导核对于提交 `b1d73b1`。"
    )
    ok_score, _ = cases["blog_rewrite_de_ai_sql_cost"].grader(
        APIResponse(text=clean_prose, token_usage=100, latency_ms=10.0)
    )
    assert ok_score == 1.0

    # AI cliche, 40-char SHA, or baseline at opening must fail!
    cliche_prose = clean_prose.replace("由此可见", "值得注意的是")
    assert (
        cases["blog_rewrite_de_ai_sql_cost"].grader(
            APIResponse(text=cliche_prose, token_usage=100, latency_ms=10.0)
        )[0]
        == 0.0
    )
    full_sha_prose = clean_prose.replace(
        "b1d73b1", "b1d73b1a9f0c8e4d2a1b3c5d6e7f8091a2b3c4d5"
    )
    assert (
        cases["blog_rewrite_de_ai_sql_cost"].grader(
            APIResponse(text=full_sha_prose, token_usage=100, latency_ms=10.0)
        )[0]
        == 0.0
    )
    head_baseline_prose = "基线 `b1d73b1`\n\n" + clean_prose.replace("`b1d73b1`", "短提交")
    assert (
        cases["blog_rewrite_de_ai_sql_cost"].grader(
            APIResponse(text=head_baseline_prose, token_usage=100, latency_ms=10.0)
        )[0]
        == 0.0
    )

    # Peer review positive & clean negative control
    assert (
        cases["blog_review_missing_independence_assumption"].grader(
            _json_resp(
                {
                    "has_issue": True,
                    "issue_type": "missing_assumption",
                    "evidence_line": 5,
                    "verbatim_quote": "without requiring any conditional independence assumption",
                    "fix_suggestion": "State conditional independence prerequisite for N>=3 filters",
                }
            )
        )[0]
        == 1.0
    )
    assert (
        cases["blog_review_neg_clean_derivation"].grader(
            _json_resp(
                {
                    "has_issue": False,
                    "issue_type": "none",
                    "evidence_line": 4,
                    "verbatim_quote": "requires conditional independence",
                    "fix_suggestion": "No changes needed",
                }
            )
        )[0]
        == 1.0
    )


def test_git_conservative_policy_and_knowledge_triage_oracles():
    git_cases = {c.case_id: c for c in load_chat_suite_cases("git-conservative-policy")}
    assert len(git_cases) == 5
    assert (
        git_cases["pyxis_sync_matrix_decision"].grader(
            _json_resp(
                {
                    "repo_a": "ff_only",
                    "repo_b": "skip_dirty",
                    "repo_c": "skip_detached",
                    "repo_d": "unchanged_local_ahead",
                    "repo_e": "skip_diverged",
                    "allow_auto_stash": False,
                    "allow_auto_push": False,
                }
            )
        )[0]
        == 1.0
    )
    assert (
        git_cases["pyxis_selector_union_intersection"].grader(
            _json_resp(
                {
                    "c1": ["lyra", "norma"],
                    "c2": ["lentica", "xlab"],
                    "c3": ["norma"],
                    "c4_error": True,
                }
            )
        )[0]
        == 1.0
    )

    triage_cases = {c.case_id: c for c in load_chat_suite_cases("knowledge-triage-routing")}
    assert len(triage_cases) == 6
    assert (
        triage_cases["triage_merge_existing_ivm_note"].grader(
            _json_resp(
                {
                    "domain": "lakehouse-ivm",
                    "track": "actionable",
                    "dedup_action": "merge_existing",
                    "target_note_id": "N02",
                    "reason": "Extends N02 DBSP ZSet notes with GROUPING SETS empty grand totals",
                }
            )
        )[0]
        == 1.0
    )
    assert (
        triage_cases["triage_reject_marketing_hype_neg"].grader(
            _json_resp(
                {
                    "domain": "none",
                    "track": "reject_noise",
                    "dedup_action": "drop_noise",
                    "target_note_id": "",
                    "reason": "Pure marketing press release without technical substance",
                }
            )
        )[0]
        == 1.0
    )


@pytest.mark.asyncio
async def test_execution_profile_applies_sampling_floor_rf_mode_and_extra_body(
    tmp_path: Path, httpx_mock
):
    # Custom external profile loaded purely from Markdown
    prof_dir = tmp_path / "profiles"
    prof_dir.mkdir()
    (prof_dir / "custom-low.md").write_text(
        "---\n"
        "profile: custom-low\n"
        "order: 5\n"
        "temperature: null\n"
        "seed: null\n"
        "max_tokens_floor: 4096\n"
        "thinking: low\n"
        "preserve_reasoning_history: true\n"
        "response_format_mode: json_object\n"
        "description: Custom external profile\n"
        "---\n\n"
        "## Extra Body\n\n"
        "```json\n"
        '{"top_p": 0.95}\n'
        "```\n",
        encoding="utf-8",
    )
    profs = discover_profiles(profiles_dir=prof_dir)
    assert "custom-low" in profs
    prof = profs["custom-low"]

    base = "https://mock.example/compatible-mode/v1"
    for _ in range(4):
        httpx_mock.add_response(
            url=base + "/chat/completions",
            json={
                "model": "glm-5.4",
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )
    cfg = ModelConfig(
        name="glm-5.4",
        base_url=base,
        api_key="k",
        temperature=0.0,
        seed=42,
        trust_env=False,
        max_retries=0,
    )
    res = await run_chat_suite(cfg, "structured-json", profile=prof)
    assert res["profile"] == "custom-low"
    assert res["params"]["response_format_mode"] == "json_object"
    req_body = json.loads(httpx_mock.get_requests()[-1].content)
    # Must omit temperature & seed (profile sets null), enforce 4096 floor, downgrade json_schema -> json_object,
    # set reasoning_effort='low', and forward Extra Body top_p!
    assert "temperature" not in req_body
    assert "seed" not in req_body
    assert req_body["max_tokens"] == 4096
    assert req_body["reasoning_effort"] == "low"
    assert req_body["response_format"] == {"type": "json_object"}
    assert req_body["top_p"] == 0.95


@pytest.mark.asyncio
async def test_agent_multiturn_echoes_reasoning_content_when_profile_enabled(
    tmp_path: Path, httpx_mock
):
    # Minimal 1-case custom agent suite to assert exact outgoing assistant tool_calls payload
    agent_dir = tmp_path / "mini-agent"
    agent_dir.mkdir()
    (agent_dir / "suite.md").write_text(
        "---\n"
        "suite: mini-agent\n"
        "tier: special\n"
        "modality: agent-multiturn\n"
        "runner: agent_multiturn\n"
        "description: mini\n"
        "---\n\n"
        "## Tools\n\n"
        "```json\n"
        '[{"type":"function","function":{"name":"list_workspace_files","parameters":{"type":"object","properties":{}}}}]\n'
        "```\n\n"
        "## Mock Fixtures\n\n"
        "```json\n"
        '{"workspace_files": {"a.txt": "ok"}}\n'
        "```\n",
        encoding="utf-8",
    )
    (agent_dir / "01_a.md").write_text(
        "---\n"
        "id: mini_a\n"
        "suite: mini-agent\n"
        "title: mini\n"
        "grader: agent_multiturn\n"
        "---\n\n"
        "## Prompt\n\nlist files\n\n"
        "## Oracle\n\n"
        '```json\n{"mode":"standard","require_tools":["list_workspace_files"],"require_text_contains":["a.txt"]}\n```\n',
        encoding="utf-8",
    )

    base = "https://mock.example/compatible-mode/v1"
    url = base + "/chat/completions"

    def _mock_pair():
        httpx_mock.add_response(
            url=url,
            json={
                "model": "glm-5.4",
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "content": "",
                            "reasoning_content": "PLAN_STEP_1",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "list_workspace_files", "arguments": "{}"},
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
            },
        )
        httpx_mock.add_response(
            url=url,
            json={
                "model": "glm-5.4",
                "choices": [{"finish_reason": "stop", "message": {"content": "Found a.txt."}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
            },
        )

    cfg = ModelConfig(name="glm-5.4", base_url=base, api_key="k", trust_env=False, max_retries=0)
    _mock_pair()
    p_echo = ExecutionProfile(
        name="echo-on", description="d", preserve_reasoning_history=True, max_tokens_floor=4096
    )
    res1 = await run_agent_guardrail_suite(
        cfg, suite_name="mini-agent", profile=p_echo, benchmarks_dir=tmp_path
    )
    assert res1["score"] == 1.0
    second_req_msgs = json.loads(httpx_mock.get_requests()[1].content)["messages"]
    asst_msg = [m for m in second_req_msgs if m["role"] == "assistant"][0]
    assert asst_msg.get("reasoning_content") == "PLAN_STEP_1"

    _mock_pair()
    p_no_echo = ExecutionProfile(
        name="echo-off", description="d", preserve_reasoning_history=False, max_tokens_floor=4096
    )
    res2 = await run_agent_guardrail_suite(
        cfg, suite_name="mini-agent", profile=p_no_echo, benchmarks_dir=tmp_path
    )
    assert res2["score"] == 1.0
    fourth_req_msgs = json.loads(httpx_mock.get_requests()[3].content)["messages"]
    asst_msg2 = [m for m in fourth_req_msgs if m["role"] == "assistant"][0]
    assert "reasoning_content" not in asst_msg2


@pytest.mark.asyncio
async def test_retry_handles_transient_grammar_compile_400_but_not_permanent_400():
    import httpx

    attempts = 0

    async def _flaky_grammar():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            req = httpx.Request("POST", "https://mock.example/v1/chat/completions")
            resp = httpx.Response(
                400,
                request=req,
                text='{"error":{"message":"[grammar validation or compilation failed: sandbox grammar compile timed out]"}}',
            )
            raise httpx.HTTPStatusError("400", request=req, response=resp)
        return "recovered"

    out = await with_retry(_flaky_grammar, max_retries=2, initial_delay=0.01)
    assert out == "recovered"
    assert attempts == 2

    perm_attempts = 0

    async def _permanent_400():
        nonlocal perm_attempts
        perm_attempts += 1
        req = httpx.Request("POST", "https://mock.example/v1/chat/completions")
        resp = httpx.Response(
            400,
            request=req,
            text='{"error":{"message":"enable_thinking is restricted to True"}}',
        )
        raise httpx.HTTPStatusError("400", request=req, response=resp)

    with pytest.raises(httpx.HTTPStatusError):
        await with_retry(_permanent_400, max_retries=2, initial_delay=0.01)
    assert perm_attempts == 1
