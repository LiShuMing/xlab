"""Offline unit tests for Step 2 deep-state, UNSAT-core, and multi-image VLM suites."""

from __future__ import annotations

import itertools
import json

from llm_benchmark.api.client import APIResponse
from llm_benchmark.scenarios.graders import build_chat_grader, eval_constraint_expr
from llm_benchmark.scenarios.loader import (
    DEFAULT_BENCHMARKS_DIR,
    load_case_document,
    load_chat_suite_cases,
    load_suite_manifest,
    validate_benchmarks_dir,
)
from llm_benchmark.scenarios.vision_gen import inspect_png_header


def test_step2_suites_discover_and_validate() -> None:
    summary = validate_benchmarks_dir(DEFAULT_BENCHMARKS_DIR)
    for expected_suite, expected_cnt in (
        ("deep-state-ladder", 6),
        ("unsat-constraint-audit", 6),
        ("vision-boundary-hard", 4),
    ):
        assert expected_suite in summary["cases_per_suite"]
        assert summary["cases_per_suite"][expected_suite] == expected_cnt


def test_unsat_constraint_oracles_mathematically_verified() -> None:
    """Exhaustively prove every UNSAT case has a unique minimal core and every SAT case is feasible."""
    suite_dir = DEFAULT_BENCHMARKS_DIR / "unsat-constraint-audit"
    manifest = load_suite_manifest(suite_dir)
    for case_path in sorted(suite_dir.glob("0*.md")):
        doc = load_case_document(case_path, manifest)
        oracle = doc.oracle
        variables = oracle["variables"]
        constraints = oracle["constraints"]
        names = list(variables.keys())
        ranges = [
            [False, True]
            if spec["type"] == "bool"
            else list(range(int(spec["min"]), int(spec["max"]) + 1))
            for spec in variables.values()
        ]
        envs = [dict(zip(names, vals, strict=True)) for vals in itertools.product(*ranges)]
        full_mask = (1 << len(envs)) - 1
        masks = {}
        for c in constraints:
            m = 0
            for idx, env in enumerate(envs):
                if eval_constraint_expr(c["expr"], env):
                    m |= 1 << idx
            masks[c["id"]] = m

        all_mask = full_mask
        for c in constraints:
            all_mask &= masks[c["id"]]

        grader = build_chat_grader("unsat_or_assignment", oracle)

        if oracle["satisfiable"]:
            assert all_mask != 0, f"{doc.case_id} marked SAT but has 0 solutions"
            sol_idx = (all_mask & -all_mask).bit_length() - 1
            valid_env = envs[sol_idx]
            # Valid assignment -> 1.0
            sc, _ = grader(
                APIResponse(
                    text=json.dumps(
                        {"satisfiable": True, "assignment": valid_env, "unsat_core": []}
                    ),
                    token_usage=10,
                    latency_ms=1.0,
                )
            )
            assert sc == 1.0
            # False-positive UNSAT -> 0.0
            sc_fp, detail_fp = grader(
                APIResponse(
                    text=json.dumps(
                        {"satisfiable": False, "assignment": None, "unsat_core": ["C1"]}
                    ),
                    token_usage=10,
                    latency_ms=1.0,
                )
            )
            assert sc_fp == 0.0 and "false_positive_unsat" in detail_fp
        else:
            assert all_mask == 0, f"{doc.case_id} marked UNSAT but is SAT"
            core = list(oracle["minimal_unsat_core"])
            cmask = full_mask
            for cid in core:
                cmask &= masks[cid]
            assert cmask == 0
            for drop in core:
                sm = full_mask
                for cid in core:
                    if cid != drop:
                        sm &= masks[cid]
                assert sm != 0, f"{doc.case_id}: core {core} is not minimal"

            # Exact core -> 1.0
            sc_ok, _ = grader(
                APIResponse(
                    text=json.dumps(
                        {
                            "satisfiable": False,
                            "assignment": None,
                            "unsat_core": list(reversed(core)),
                        }
                    ),
                    token_usage=10,
                    latency_ms=1.0,
                )
            )
            assert sc_ok == 1.0

            # Bloated superset core -> 0.5
            extra = next(c["id"] for c in constraints if c["id"] not in core)
            sc_bloat, det_bloat = grader(
                APIResponse(
                    text=json.dumps(
                        {"satisfiable": False, "assignment": None, "unsat_core": [*core, extra]}
                    ),
                    token_usage=10,
                    latency_ms=1.0,
                )
            )
            assert sc_bloat == 0.5 and "bloated_unsat_core" in det_bloat

            # Missed contradiction -> 0.0
            sc_miss, _ = grader(
                APIResponse(
                    text=json.dumps({"satisfiable": True, "assignment": envs[0], "unsat_core": []}),
                    token_usage=10,
                    latency_ms=1.0,
                )
            )
            assert sc_miss == 0.0


def test_multi_image_vlm_boundary_cases_render_valid_pngs() -> None:
    import base64

    cases = load_chat_suite_cases("vision-boundary-hard")
    assert len(cases) == 4
    by_id = {c.case_id: c for c in cases}

    # Single high-density image cases
    for cid in ("vlm_dense_flamegraph_6level", "vlm_dense_8x8_matrix"):
        user_content = by_id[cid].messages[-1]["content"]
        img_blocks = [b for b in user_content if b.get("type") == "image_url"]
        assert len(img_blocks) == 1
        raw = base64.b64decode(img_blocks[0]["image_url"]["url"].split(",", 1)[1])
        hdr = inspect_png_header(raw)
        assert hdr["valid"] and hdr["width"] >= 400

    # 4-image multi-panel cases
    for cid in ("vlm_4image_telemetry_rca", "vlm_4image_version_tile_diff"):
        c = by_id[cid]
        assert c.metadata["image_count"] == 4
        assert len(c.metadata["image_sha256s"]) == 4
        user_content = c.messages[-1]["content"]
        img_blocks = [b for b in user_content if b.get("type") == "image_url"]
        assert len(img_blocks) == 4
        for blk in img_blocks:
            raw = base64.b64decode(blk["image_url"]["url"].split(",", 1)[1])
            hdr = inspect_png_header(raw)
            assert hdr["valid"] and hdr["width"] >= 280
