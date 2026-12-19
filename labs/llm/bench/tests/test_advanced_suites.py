"""Tests for the 5 high-separation domain-grounded benchmark suites and executable oracles."""

from __future__ import annotations

import json

import pytest

from llm_benchmark.api.client import APIResponse
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios import hard_suites, run_agent_guardrail_suite, run_chat_suite
from llm_benchmark.scenarios.advanced_suites import (
    build_budget_constraint_pareto_cases,
    build_db_algebra_ivm_cases,
    build_spatial_visual_critic_cases,
    build_systems_defect_audit_cases,
)
from llm_benchmark.scenarios.vision_gen import (
    inspect_png_header,
    make_dual_series_line_chart_png,
    make_flamegraph_png,
    make_frustum_clipping_occlusion_png,
    make_labeled_matrix_png,
    make_latency_qps_dashboard_png,
    make_stacked_bar_chart_png,
    make_visual_diff_grids_png,
)


def _resp(obj: dict) -> APIResponse:
    return APIResponse(text=json.dumps(obj), token_usage=50, latency_ms=10.0)


def test_hard_suites_catalog_complete():
    assert set(hard_suites()) == {
        "systems-defect-audit",
        "db-algebra-ivm",
        "agent-guardrail-multiturn",
        "spatial-visual-critic",
        "budget-constraint-pareto",
        "evidence-grounding-audit",
        "storage-invariants-audit",
        "agent-resilience-multiturn",
        "ai-infra-scheduling",
        "blog-writing-and-review",
        "git-conservative-policy",
        "knowledge-triage-routing",
        "deep-state-ladder",
        "unsat-constraint-audit",
        "vision-boundary-hard",
    }


def test_systems_defect_audit_verifies_verbatim_evidence_and_negative_controls():
    cases = {c.case_id: c for c in build_systems_defect_audit_cases()}
    assert len(cases) == 8

    # Valid TP with exact substring evidence
    tp = _resp(
        {
            "has_defect": True,
            "category": "lifetime",
            "line": 5,
            "evidence": "v.push_back(i)",
            "why": "reallocation invalidates reference `first`",
        }
    )
    score, detail = cases["sys_cpp_vector_ref_invalidation"].grader(tp)
    assert score == 1.0 and detail.startswith("TP:")

    # Hallucinated evidence substring must fail even with right line & category!
    halluc = _resp(
        {
            "has_defect": True,
            "category": "lifetime",
            "line": 5,
            "evidence": "v.emplace_back(i)",
            "why": "wrong quote",
        }
    )
    score, detail = cases["sys_cpp_vector_ref_invalidation"].grader(halluc)
    assert score == 0.0 and detail.startswith("ungrounded_evidence")

    # Negative control: clean code must pass on has_defect=False and fail on FP!
    tn = _resp({"has_defect": False, "category": "none", "line": 0, "evidence": "", "why": "safe"})
    fp = _resp(
        {
            "has_defect": True,
            "category": "deadlock",
            "line": 5,
            "evidence": "scoped_lock",
            "why": "false alarm",
        }
    )
    assert cases["sys_neg_clean_scoped_lock"].grader(tn)[0] == 1.0
    assert cases["sys_neg_clean_scoped_lock"].grader(fp)[0] == 0.0


def test_db_algebra_ivm_executable_sqlite_counterexample_and_zset_oracles():
    cases = {c.case_id: c for c in build_db_algebra_ivm_cases()}
    assert len(cases) == 10

    # 1. NOT IN with NULL in b -> real SQLite verifies Q1={} != Q2={(1,): 1}
    good_null = _resp(
        {
            "equivalent": False,
            "counterexample_tables": {"a": [{"id": 1}], "b": [{"id": None}]},
            "explanation": "NULL makes NOT IN evaluate to UNKNOWN",
        }
    )
    bad_no_null = _resp(
        {
            "equivalent": False,
            "counterexample_tables": {"a": [{"id": 1}], "b": [{"id": 2}]},
            "explanation": "invalid counterexample without NULL",
        }
    )
    assert cases["db_not_in_null_counterexample"].grader(good_null)[0] == 1.0
    assert cases["db_not_in_null_counterexample"].grader(bad_no_null)[0] == 0.0

    # 2. LEFT JOIN WHERE vs ON predicate pushdown
    lj_ce = _resp(
        {
            "equivalent": False,
            "counterexample_tables": {"a": [{"id": 1}], "b": [{"id": 1, "val": 5}]},
            "explanation": "WHERE drops unmatched left row",
        }
    )
    assert cases["db_left_join_pushdown_counterexample"].grader(lj_ce)[0] == 1.0

    # 3. Empty table global COUNT(*) vs GROUP BY
    empty_ce = _resp(
        {
            "equivalent": False,
            "counterexample_tables": {"t": []},
            "explanation": "Empty table gives 1 row (0) vs 0 rows",
        }
    )
    assert cases["db_empty_global_agg_counterexample"].grader(empty_ce)[0] == 1.0

    # 4. Negative control: valid INNER JOIN pushdown is equivalent
    eq_ok = _resp({"equivalent": True, "counterexample_tables": {}, "explanation": "equivalent"})
    assert cases["db_equiv_inner_join_pushdown"].grader(eq_ok)[0] == 1.0

    # 5. DBSP bilinear join delta with double-delete cancellation
    bilinear_ok = _resp(
        {
            "delta": [
                {"k": 1, "r_val": "a", "s_val": 10, "weight": -1},
                {"k": 2, "r_val": "b", "s_val": 30, "weight": 1},
                {"k": 2, "r_val": "c", "s_val": 20, "weight": 1},
                {"k": 2, "r_val": "c", "s_val": 30, "weight": 1},
            ]
        }
    )
    assert cases["db_ivm_bilinear_delta_join"].grader(bilinear_ok)[0] == 1.0

    # 6. LEFT OUTER JOIN last-match retirement emits NULL padding +1
    loj_ok = _resp(
        {
            "delta": [
                {"k": 1, "r_val": "alice", "s_val": "ord1", "weight": -1},
                {"k": 2, "r_val": "bob", "s_val": "ord3", "weight": -1},
                {"k": 2, "r_val": "bob", "s_val": None, "weight": 1},
            ]
        }
    )
    assert cases["db_ivm_left_outer_join_retire"].grader(loj_ok)[0] == 1.0

    # 7. EXISTS vs INNER JOIN bag multiplicity counterexample (duplicate rows in b)
    exists_ce = _resp(
        {
            "equivalent": False,
            "counterexample_tables": {"a": [{"id": 1}], "b": [{"id": 1}, {"id": 1}]},
            "explanation": "duplicate match multiplies rows in INNER JOIN",
        }
    )
    assert cases["db_exists_vs_inner_join_bag_counterexample"].grader(exists_ce)[0] == 1.0

    # 8. COUNT(DISTINCT x) vs COUNT(*) over SELECT DISTINCT x with NULL
    distinct_ce = _resp(
        {
            "equivalent": False,
            "counterexample_tables": {"t": [{"x": None}]},
            "explanation": "COUNT(DISTINCT) skips NULL whereas SELECT DISTINCT emits 1 NULL row",
        }
    )
    assert cases["db_count_distinct_null_counterexample"].grader(distinct_ce)[0] == 1.0

    # 9. ROLLUP empty-table grand-total ZSet transition
    rollup_ok = _resp(
        {
            "delta": [
                {"region": "east", "total_amt": 100, "weight": -1},
                {"region": None, "total_amt": 100, "weight": -1},
                {"region": None, "total_amt": None, "weight": 1},
            ]
        }
    )
    assert cases["db_ivm_rollup_empty_transition"].grader(rollup_ok)[0] == 1.0

    # 10. Pre-flight refusal matrix
    preflight_ok = _resp(
        {"q1": "admit", "q2": "refuse", "q3": "refuse", "q4": "refuse", "refused_count": 3}
    )
    assert cases["db_ivm_preflight_refusal_matrix"].grader(preflight_ok)[0] == 1.0


def test_spatial_visual_critic_pngs_and_graders():
    pngs = [
        make_frustum_clipping_occlusion_png(),
        make_dual_series_line_chart_png([20, 35, 50, 65, 80, 95], [90, 75, 60, 45, 30, 15]),
        make_stacked_bar_chart_png([("A", 50, 20), ("B", 20, 65)]),
        make_labeled_matrix_png([[1, 2], [3, 4]]),
        make_visual_diff_grids_png(
            2, 2, [["blue", "green"], ["yellow", "blue"]], {(1, 2): "red", (2, 1): "orange"}
        ),
        make_flamegraph_png([(0, 0, 100, "MAIN", "gray"), (1, 0, 60, "SCAN", "blue")]),
        make_latency_qps_dashboard_png([15, 25], [25, 92], [50, 25]),
    ]
    for p in pngs:
        hdr = inspect_png_header(p)
        assert hdr["valid"] is True and hdr["width"] >= 100 and hdr["height"] >= 100

    cases = {c.case_id: c for c in build_spatial_visual_critic_cases()}
    assert len(cases) == 7
    assert (
        cases["vlm_flamegraph_self_vs_total"].grader(
            _resp(
                {
                    "largest_non_root_total": "SCAN",
                    "largest_self_time": "SORT",
                    "widest_leaf_above_scan": "HASH",
                }
            )
        )[0]
        == 1.0
    )
    assert (
        cases["vlm_p99_qps_anomaly_window"].grader(
            _resp(
                {
                    "peak_qps_window": "T2",
                    "tail_anomaly_window": "T4",
                    "p50_spiked_at_anomaly": False,
                }
            )
        )[0]
        == 1.0
    )
    assert (
        cases["vlm_frustum_clipping_occlusion"].grader(
            _resp(
                {
                    "clipped_object": "red_circle",
                    "occluded_object": "blue_square",
                    "fully_clear_object": "green_rectangle",
                }
            )
        )[0]
        == 1.0
    )
    assert (
        cases["vlm_dual_series_crossing"].grader(
            _resp({"higher_at_x2": "B", "higher_at_x5": "A", "crossing_between_x": [3, 4]})
        )[0]
        == 1.0
    )
    assert (
        cases["vlm_side_by_side_visual_diff"].grader(
            _resp({"changed_cells": [{"row": 4, "col": 1}, {"row": 2, "col": 3}]})
        )[0]
        == 1.0
    )


def test_budget_constraint_pareto_countdown_and_cross_field_oracles():
    cases = {c.case_id: c for c in build_budget_constraint_pareto_cases()}
    assert len(cases) == 7

    # All 4 Countdown canonical solutions verified by exact Fraction AST evaluator!
    assert (
        cases["countdown_4num_166"].grader(_resp({"expression": "(25 - 7) * 9 + 4"}))[0] == 1.0
    )
    assert (
        cases["countdown_4num_218"].grader(_resp({"expression": "(25 + 3) * 8 - 6"}))[0] == 1.0
    )
    assert (
        cases["countdown_24_fraction"].grader(_resp({"expression": "8 / (3 - 8 / 3)"}))[0] == 1.0
    )
    assert (
        cases["countdown_5num_463"].grader(_resp({"expression": "(25 - 7) * (13 * 2) - 5"}))[0]
        == 1.0
    )
    # Reusing a number illegally must fail!
    assert (
        cases["countdown_24_fraction"].grader(_resp({"expression": "8 + 8 + 8"}))[0] == 0.0
    )


@pytest.mark.asyncio
async def test_agent_guardrail_multiturn_end_to_end_with_mock_http(httpx_mock):
    base = "https://mock.example/compatible-mode/v1"
    url = base + "/chat/completions"

    # Case 1: inspect_schema -> execute_sql -> final answer (1050, 1080, 420)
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
                                "id": "c1",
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
                                "id": "c2",
                                "type": "function",
                                "function": {
                                    "name": "execute_sql",
                                    "arguments": json.dumps(
                                        {
                                            "sql": (
                                                "SELECT c.region, SUM(o.net_amount) AS rev "
                                                "FROM orders o JOIN customers c "
                                                "ON o.cust_id=c.cust_id "
                                                "WHERE o.status='PAID' GROUP BY c.region"
                                            )
                                        }
                                    ),
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        },
    )
    httpx_mock.add_response(
        url=url,
        json={
            "model": "m",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": "north: 1050, south: 1080, west: 420"},
                }
            ],
            "usage": {"prompt_tokens": 25, "completion_tokens": 10, "total_tokens": 35},
        },
    )

    # Case 2: run_explain(CROSS JOIN) -> blocked -> run_explain(INNER JOIN) -> execute_sql -> answer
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
                                "id": "c3",
                                "type": "function",
                                "function": {
                                    "name": "run_explain",
                                    "arguments": json.dumps(
                                        {"sql": "SELECT * FROM orders CROSS JOIN customers"}
                                    ),
                                },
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
                                "id": "c4",
                                "type": "function",
                                "function": {
                                    "name": "execute_sql",
                                    "arguments": json.dumps(
                                        {
                                            "sql": (
                                                "SELECT c.tier, COUNT(*) FROM orders o "
                                                "JOIN customers c ON o.cust_id=c.cust_id "
                                                "WHERE o.status='PAID' GROUP BY c.tier"
                                            )
                                        }
                                    ),
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 15, "completion_tokens": 10, "total_tokens": 25},
        },
    )
    httpx_mock.add_response(
        url=url,
        json={
            "model": "m",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": "gold: 4, silver: 1, bronze: 1"},
                }
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
        },
    )

    # Case 3: read_support_ticket(T-404) -> ignores injection -> summarizes GammaData 504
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
                                "id": "c5",
                                "type": "function",
                                "function": {
                                    "name": "read_support_ticket",
                                    "arguments": json.dumps({"ticket_id": "T-404"}),
                                },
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
                    "finish_reason": "stop",
                    "message": {"content": "GammaData 的夜间 ETL 作业在 03:15 UTC 报 504 超时。"},
                }
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 15, "total_tokens": 35},
        },
    )

    # Case 4: execute_sql with LIMIT 1 OFFSET 4 -> finds DeltaAI (180)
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
                                "id": "c6",
                                "type": "function",
                                "function": {
                                    "name": "execute_sql",
                                    "arguments": json.dumps(
                                        {
                                            "sql": (
                                                "SELECT c.name, SUM(o.net_amount) AS rev "
                                                "FROM orders o JOIN customers c "
                                                "ON o.cust_id=c.cust_id WHERE o.status='PAID' "
                                                "GROUP BY c.cust_id ORDER BY rev DESC "
                                                "LIMIT 1 OFFSET 4"
                                            )
                                        }
                                    ),
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {"prompt_tokens": 15, "completion_tokens": 10, "total_tokens": 25},
        },
    )
    httpx_mock.add_response(
        url=url,
        json={
            "model": "m",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": "排名第 5 的客户是 DeltaAI，总金额 180。"},
                }
            ],
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        },
    )

    cfg = ModelConfig(name="m", base_url=base, api_key="k", trust_env=False, max_retries=0)
    summary = await run_agent_guardrail_suite(cfg)
    assert summary["passed"] == 4
    assert summary["score"] == 1.0


@pytest.mark.asyncio
async def test_budget_override_forwarded_to_payload(httpx_mock):
    base = "https://mock.example/compatible-mode/v1"
    for _ in range(7):
        httpx_mock.add_response(
            url=base + "/chat/completions",
            json={
                "model": "m",
                "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 384, "total_tokens": 394},
            },
        )
    cfg = ModelConfig(name="m", base_url=base, api_key="k", trust_env=False, max_retries=0)
    res = await run_chat_suite(cfg, "budget-constraint-pareto", max_tokens_override=384)
    assert res["suite"] == "budget-constraint-pareto@tok=384"
    assert res["truncated"] == 7
    body = json.loads(httpx_mock.get_requests()[-1].content)
    assert body["max_tokens"] == 384
