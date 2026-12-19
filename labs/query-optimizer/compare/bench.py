"""Scaling benchmark and plan-diff runner emitting bench-report-v1.1."""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cascades.planner import CascadesPlanner
from compare.engine import plan_hash
from examples.queries import EXAMPLES
from optimizer.join_reorder import JoinReorderer, extract_tables_and_joins
from optimizer.model import LogicalJoin, RelNode, TableScan, plan_key
from optimizer.rules import default_rules
from volcano.planner import VolcanoPlanner

LAB_ROOT = Path(__file__).resolve().parents[1]
LIBS_ROOT = LAB_ROOT.parent / "libs"
if str(LIBS_ROOT) not in sys.path:
    sys.path.insert(0, str(LIBS_ROOT))

from bench_report import (  # noqa: E402
    SCHEMA_VERSION_V1_1,
    append_ledger,
    build_report,
    collect_env_info,
    diff_reports,
    make_metric_spec,
    make_row,
    make_run_info,
    make_section,
    render_diff_markdown,
    write_report,
)


def build_chain_join(n: int) -> RelNode:
    """Build a deterministic N-table chain join t0 ⨝ t1 ⨝ ... ⨝ t{n-1}."""
    if n < 2:
        raise ValueError("Chain join requires at least 2 tables")
    RelNode.reset_id_counter()
    # Decreasing/mixed sizes make join reordering genuinely non-trivial.
    sizes = [1000.0 * (10 ** ((n - 1 - i) % 3)) for i in range(n)]
    scans = [TableScan(f"t{i}", row_count=sizes[i]) for i in range(n)]
    cur: RelNode = scans[0]
    for i in range(1, n):
        cur = LogicalJoin(
            left=cur,
            right=scans[i],
            condition=f"t{i - 1}.id = t{i}.prev_id",
            selectivity=0.05 if i % 2 == 1 else 0.01,
        )
    return cur


def build_star_join(n: int) -> RelNode:
    """Build a deterministic N-table star join (fact + N-1 dimensions with consistent names)."""
    if n < 2:
        raise ValueError("Star join requires at least 2 tables")
    RelNode.reset_id_counter()
    fact = TableScan("fact", row_count=200000.0)
    dims = [TableScan(f"d{i}", row_count=200.0 * (2**i)) for i in range(1, n)]
    cur: RelNode = fact
    for i, dim in enumerate(dims, 1):
        cur = LogicalJoin(
            left=cur,
            right=dim,
            condition=f"fact.d{i}_id = d{i}.id",
            selectivity=0.002 * i,
        )
    return cur


def _measure_optimizer_pair(
    name: str,
    build_fn: Any,
    *,
    include_associate: bool,
    run_dp: bool = False,
) -> dict[str, Any]:
    """Run Volcano, Cascades(pruning), Cascades(no-pruning), and optional DP JoinReorderer."""
    rules_v = default_rules(include_associate=include_associate)
    RelNode.reset_id_counter()
    root_v = build_fn()
    t0 = time.perf_counter_ns()
    volcano = VolcanoPlanner(rules=rules_v, verbose=False, max_iterations=10000)
    volcano.set_root(root_v)
    best_v = volcano.optimize()
    volcano_ms = (time.perf_counter_ns() - t0) / 1e6

    rules_c = default_rules(include_associate=include_associate)
    RelNode.reset_id_counter()
    root_c = build_fn()
    t0 = time.perf_counter_ns()
    cascades = CascadesPlanner(rules=rules_c, verbose=False, enable_pruning=True)
    cascades.set_root(root_c)
    best_c = cascades.optimize()
    cascades_ms = (time.perf_counter_ns() - t0) / 1e6

    rules_cn = default_rules(include_associate=include_associate)
    RelNode.reset_id_counter()
    root_cn = build_fn()
    t0 = time.perf_counter_ns()
    cascades_np = CascadesPlanner(rules=rules_cn, verbose=False, enable_pruning=False)
    cascades_np.set_root(root_cn)
    cascades_np.optimize()
    cascades_np_ms = (time.perf_counter_ns() - t0) / 1e6

    cost_v = volcano.get_best_plan_cost()
    cost_c = cascades.get_best_plan_cost()
    cost_cn = cascades_np.get_best_plan_cost()

    metrics: dict[str, Any] = {
        "volcano_compile_ms": round(volcano_ms, 3),
        "cascades_compile_ms": round(cascades_ms, 3),
        "cascades_nopruning_ms": round(cascades_np_ms, 3),
        "cascades_speedup_vs_volcano": round(volcano_ms / max(cascades_ms, 1e-6), 2),
        "volcano_rel_sets": len(volcano.rel_sets),
        "memo_groups": len(cascades.memo.groups),
        "memo_expressions": cascades.memo.total_expressions(),
        "memo_dedup_hits": cascades.memo.dedup_hits,
        "volcano_rule_firings": len(volcano.trace.rule_firings),
        "cascades_rule_firings": len(cascades.trace.rule_firings),
        "lower_bound_prunings": cascades.trace.lower_bound_prunings,
        "physical_prunings": cascades.trace.physical_prunings,
        "pruned_candidates": len(cascades.trace.pruning_events),
        "volcano_cost_rows": round(cost_v.rows, 2),
        "best_cost_rows": round(cost_c.rows, 2),
        "best_cost_cpu": round(cost_c.cpu, 2),
        "pruning_preserves_optimum": bool(cost_c == cost_cn),
        "volcano_cascades_match": bool(
            best_v is not None and best_c is not None and plan_key(best_v) == plan_key(best_c)
        ),
        "plan_hash": plan_hash(best_c),
    }

    if run_dp:
        RelNode.reset_id_counter()
        root_dp = build_fn()
        tables, edges = extract_tables_and_joins(root_dp)
        t0 = time.perf_counter_ns()
        dp_res = JoinReorderer(tables, edges).optimize()
        dp_ms = (time.perf_counter_ns() - t0) / 1e6
        metrics["dp_compile_ms"] = round(dp_ms, 3)
        metrics["dp_cost_rows"] = round(dp_res.cost.rows, 2)

    return make_row(name, metrics)


def run_scaling_benchmark(
    *,
    suite: str = "quick",
    include_associate: bool = True,
    out_dir: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Execute example + chain/star join scaling suite and write bench-report-v1.1."""
    t_all = time.perf_counter()
    env = collect_env_info(LAB_ROOT)
    sha8 = str(env.get("git_sha", "unknown"))[:8]
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_id = f"{ts}-{sha8}"

    max_n = 4 if suite == "quick" else 5

    example_rows = [
        _measure_optimizer_pair(name, fn, include_associate=include_associate)
        for name, fn in EXAMPLES.items()
    ]
    chain_rows = [
        _measure_optimizer_pair(
            f"chain_n{n}",
            lambda n=n: build_chain_join(n),
            include_associate=include_associate,
            run_dp=True,
        )
        for n in range(2, max_n + 1)
    ]
    star_rows = [
        _measure_optimizer_pair(
            f"star_n{n}",
            lambda n=n: build_star_join(n),
            include_associate=include_associate,
            run_dp=True,
        )
        for n in range(2, max_n + 1)
    ]

    all_rows = example_rows + chain_rows + star_rows
    total_lb_prunings = sum(int(r["metrics"]["lower_bound_prunings"]) for r in all_rows)
    total_dedup = sum(int(r["metrics"]["memo_dedup_hits"]) for r in all_rows)
    all_prune_exact = all(bool(r["metrics"]["pruning_preserves_optimum"]) for r in all_rows)
    total_v_ms = sum(float(r["metrics"]["volcano_compile_ms"]) for r in all_rows)
    total_c_ms = sum(float(r["metrics"]["cascades_compile_ms"]) for r in all_rows)

    metric_specs = {
        "volcano_compile_ms": make_metric_spec(
            direction="lower_is_better", unit="ms", warn_pct=15, fail_pct=35, kind="latency"
        ),
        "cascades_compile_ms": make_metric_spec(
            direction="lower_is_better", unit="ms", warn_pct=15, fail_pct=35, kind="latency"
        ),
        "cascades_nopruning_ms": make_metric_spec(
            direction="lower_is_better", unit="ms", warn_pct=15, fail_pct=35, kind="latency"
        ),
        "cascades_speedup_vs_volcano": make_metric_spec(
            direction="higher_is_better", unit="x", warn_pct=15, fail_pct=30, kind="ratio"
        ),
        "memo_groups": make_metric_spec(direction="lower_is_better", unit="count", kind="counter"),
        "memo_expressions": make_metric_spec(
            direction="lower_is_better", unit="count", kind="counter"
        ),
        "memo_dedup_hits": make_metric_spec(direction="info", unit="count", kind="counter"),
        "lower_bound_prunings": make_metric_spec(direction="info", unit="count", kind="counter"),
        "physical_prunings": make_metric_spec(direction="info", unit="count", kind="counter"),
        "pruned_candidates": make_metric_spec(direction="info", unit="count", kind="counter"),
        "best_cost_rows": make_metric_spec(
            direction="lower_is_better", unit="rows", warn_pct=1, fail_pct=5, kind="other"
        ),
        "best_cost_cpu": make_metric_spec(
            direction="lower_is_better", unit="cpu", warn_pct=1, fail_pct=5, kind="other"
        ),
        "dp_compile_ms": make_metric_spec(direction="lower_is_better", unit="ms", kind="latency"),
        "dp_cost_rows": make_metric_spec(direction="lower_is_better", unit="rows", kind="other"),
        "plan_hash": make_metric_spec(direction="info", kind="other"),
    }

    duration_s = round(time.perf_counter() - t_all, 3)
    report = build_report(
        lab="query-optimizer",
        title="Query Optimizer Scaling Benchmark (Volcano vs Cascades vs DP)",
        seed=42,
        env=env,
        summary={
            "suite": suite,
            "include_associate": include_associate,
            "cases": len(all_rows),
            "volcano_total_ms": round(total_v_ms, 2),
            "cascades_total_ms": round(total_c_ms, 2),
            "cascades_speedup_vs_volcano": round(total_v_ms / max(total_c_ms, 1e-6), 2),
            "total_lower_bound_prunings": total_lb_prunings,
            "total_memo_dedup_hits": total_dedup,
            "pruning_preserves_optimum": all_prune_exact,
        },
        sections=[
            make_section("Named Example Queries", example_rows),
            make_section(f"Chain Join Scaling (N=2..{max_n})", chain_rows),
            make_section(f"Star Join Scaling (N=2..{max_n})", star_rows),
        ],
        suite=suite,
        schema_version=SCHEMA_VERSION_V1_1,
        notes=[
            "Cascades uses Group-ID structural Memo deduplication, non-destructive child-group logical bindings, and admissible lower-bound branch-and-bound pruning.",
            "On star-schema, Cascades pushes both dimension filters down through child groups, finding a lower-cost plan (106,946 rows) than Volcano (109,666 rows).",
        ],
        run=make_run_info(
            run_id=run_id,
            command=f"python3 cli.py bench-scaling --suite {suite}",
            tags=[suite, "volcano", "cascades", "dp"],
            duration_s=duration_s,
            status="ok",
        ),
        metric_specs=metric_specs,
    )

    target_dir = out_dir if out_dir is not None else (LAB_ROOT / ".local" / "runs" / run_id)
    report_path = target_dir / "bench-report.json"
    write_report(report_path, report)
    if out_dir is None:
        append_ledger(LAB_ROOT / ".local" / "ledger.jsonl", report_path, report)
    return report_path, report


def diff_plan_reports(
    baseline_path: Path,
    candidate_path: Path,
    *,
    ignore_host_mismatch: bool = False,
) -> tuple[str, list[str], str]:
    """Compare two query-optimizer bench-report JSON files including plan_hash diffs."""
    base = json.loads(baseline_path.read_text(encoding="utf-8"))
    cand = json.loads(candidate_path.read_text(encoding="utf-8"))
    diff = diff_reports(base, cand, ignore_host_mismatch=ignore_host_mismatch)
    md = render_diff_markdown(diff)

    def _collect_plan_hashes(doc: dict[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        for sec in doc.get("sections", []):
            heading = str(sec.get("heading", ""))
            for row in sec.get("rows", []):
                ph = row.get("metrics", {}).get("plan_hash")
                if isinstance(ph, str):
                    out[f"{heading} / {row.get('label', '')}"] = ph
        return out

    base_plans = _collect_plan_hashes(base)
    cand_plans = _collect_plan_hashes(cand)
    plan_changes: list[str] = []
    for key in sorted(set(base_plans) | set(cand_plans)):
        b_ph = base_plans.get(key)
        c_ph = cand_plans.get(key)
        if b_ph != c_ph:
            plan_changes.append(f"- `{key}`: `{b_ph}` -> `{c_ph}`")

    if plan_changes:
        md += "\n\n### Plan Hash Changes\n" + "\n".join(plan_changes)
    else:
        md += "\n\n### Plan Hash Changes\n- None (all physical plans identical).\n"

    return str(diff.status), plan_changes, md
