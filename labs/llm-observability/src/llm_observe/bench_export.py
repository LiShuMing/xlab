"""Offline bench-report-v1.1 exporter, P99/SLO goodput analyzer, and diff CLI.

Pure stdlib + `labs/libs/bench_report` so telemetry analysis and regression
diffing run cleanly even on hosts without `prometheus_client` or `opentelemetry`.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LAB_ROOT = Path(__file__).resolve().parents[2]
LIBS_DIR = LAB_ROOT.parent / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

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


def extended_distribution(values: Sequence[float]) -> dict[str, float | int | None]:
    """Return n, mean, p50, p95, p99, and max over finite float observations."""
    clean = sorted(float(v) for v in values if math.isfinite(float(v)))
    if not clean:
        return {"n": 0, "mean": None, "p50": None, "p95": None, "p99": None, "max": None}

    def pct(q: float) -> float:
        idx = max(0, min(len(clean) - 1, math.ceil(q * len(clean)) - 1))
        return round(clean[idx], 3)

    return {
        "n": len(clean),
        "mean": round(statistics.fmean(clean), 3),
        "p50": round(statistics.median(clean), 3),
        "p95": pct(0.95),
        "p99": pct(0.99),
        "max": round(clean[-1], 3),
    }


def evaluate_goodput(
    rows: Sequence[dict[str, Any]],
    *,
    ttft_slo_ms: float | None = None,
    tpot_slo_ms: float | None = None,
) -> dict[str, float | int]:
    """Evaluate SLO-conforming request count and goodput ratio."""
    total = len(rows)
    if total == 0:
        return {"total_requests": 0, "slo_met": 0, "goodput_ratio": 0.0}
    met = 0
    for row in rows:
        ok = True
        if ttft_slo_ms is not None:
            ttft = row.get("ttft_ms")
            if ttft is None or float(ttft) > ttft_slo_ms:
                ok = False
        if tpot_slo_ms is not None:
            tpot = row.get("tpot_ms")
            if tpot is None or float(tpot) > tpot_slo_ms:
                ok = False
        if ok:
            met += 1
    return {
        "total_requests": total,
        "slo_met": met,
        "goodput_ratio": round(met / total, 4),
    }


def summarize_condition_rows(
    label: str,
    rows: Sequence[dict[str, Any]],
    *,
    ttft_slo_ms: float | None = None,
    tpot_slo_ms: float | None = None,
) -> dict[str, Any]:
    """Summarize raw per-request measurement rows into a single bench-report row."""
    e2e = extended_distribution([r["e2e_ms"] for r in rows if r.get("e2e_ms") is not None])
    ttft = extended_distribution([r["ttft_ms"] for r in rows if r.get("ttft_ms") is not None])
    tpot = extended_distribution([r["tpot_ms"] for r in rows if r.get("tpot_ms") is not None])
    tps = extended_distribution(
        [r["e2e_tokens_s"] for r in rows if r.get("e2e_tokens_s") is not None]
    )
    slo = evaluate_goodput(rows, ttft_slo_ms=ttft_slo_ms, tpot_slo_ms=tpot_slo_ms)

    metrics: dict[str, Any] = {
        "requests": slo["total_requests"],
        "goodput_ratio": slo["goodput_ratio"],
    }
    for prefix, dist in (("e2e", e2e), ("ttft", ttft), ("tpot", tpot)):
        for stat_key in ("p50", "p95", "p99"):
            if dist[stat_key] is not None:
                metrics[f"{prefix}_{stat_key}_ms"] = dist[stat_key]
    if tps["p50"] is not None:
        metrics["e2e_tokens_s_p50"] = tps["p50"]
    return make_row(label, metrics)


def export_conditions_to_bench_report(
    conditions: dict[str, Sequence[dict[str, Any]]],
    *,
    run_id: str | None = None,
    ttft_slo_ms: float | None = None,
    tpot_slo_ms: float | None = None,
    out_path: Path | None = None,
) -> Path:
    """Export one or more named observability conditions into `bench-report-v1.1`."""
    if not conditions:
        raise ValueError("conditions must be non-empty")
    env = collect_env_info(LAB_ROOT)
    rid = run_id or (datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + env["git_sha"][:8])
    rows = [
        summarize_condition_rows(label, cond_rows, ttft_slo_ms=ttft_slo_ms, tpot_slo_ms=tpot_slo_ms)
        for label, cond_rows in conditions.items()
    ]
    summary: dict[str, Any] = {
        "conditions": len(rows),
        "total_requests": sum(int(r["metrics"]["requests"]) for r in rows),
    }
    if ttft_slo_ms is not None:
        summary["ttft_slo_ms"] = ttft_slo_ms
    if tpot_slo_ms is not None:
        summary["tpot_slo_ms"] = tpot_slo_ms

    report = build_report(
        lab="llm-observability",
        title="LLM Observability Overhead & Tail Latency (P50/P95/P99 + Goodput)",
        seed=0,
        env=env,
        suite="observability-overhead",
        schema_version=SCHEMA_VERSION_V1_1,
        summary=summary,
        sections=[make_section("Condition Comparison (TTFT / TPOT / E2E / Goodput)", rows)],
        notes=[
            "Computes P50/P95/P99 quantiles and SLO goodput from per-request SSE measurement rows.",
            "Compare bare vs monitored vs compact/full tracing overhead with `bench_export.py diff`.",
        ],
        run=make_run_info(
            run_id=rid,
            command="python3 -m llm_observe.bench_export export",
            tags=["llm-observability", "tail-latency", "goodput"],
            status="ok",
        ),
        metric_specs={
            "e2e_p99_ms": make_metric_spec(
                direction="lower_is_better", unit="ms", warn_pct=15.0, fail_pct=35.0, kind="latency"
            ),
            "ttft_p99_ms": make_metric_spec(
                direction="lower_is_better", unit="ms", warn_pct=15.0, fail_pct=35.0, kind="latency"
            ),
            "tpot_p99_ms": make_metric_spec(
                direction="lower_is_better", unit="ms", warn_pct=15.0, fail_pct=35.0, kind="latency"
            ),
            "e2e_tokens_s_p50": make_metric_spec(
                direction="higher_is_better",
                unit="tok/s",
                warn_pct=15.0,
                fail_pct=35.0,
                kind="throughput",
            ),
            "goodput_ratio": make_metric_spec(
                direction="higher_is_better",
                unit="ratio",
                warn_pct=5.0,
                fail_pct=15.0,
                kind="ratio",
            ),
        },
    )
    target = (
        out_path
        if out_path is not None
        else LAB_ROOT / ".local" / "runs" / rid / "bench-report.json"
    )
    write_report(target, report)
    if out_path is None:
        append_ledger(LAB_ROOT / ".local" / "ledger.jsonl", target, report)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export and diff llm-observability benchmarks")
    sub = parser.add_subparsers(dest="cmd", required=True)
    exp = sub.add_parser("export", help="Export JSON condition map into bench-report-v1.1")
    exp.add_argument("input_json", type=Path)
    exp.add_argument("--ttft-slo-ms", type=float, default=None)
    exp.add_argument("--tpot-slo-ms", type=float, default=None)
    exp.add_argument("--out", type=Path, default=None)
    dif = sub.add_parser("diff", help="Compare two bench-report-v1.1 files")
    dif.add_argument("baseline", type=Path)
    dif.add_argument("candidate", type=Path)
    dif.add_argument("--fail-on-regression", action="store_true")
    args = parser.parse_args(argv)
    if args.cmd == "export":
        conditions = json.loads(args.input_json.read_text(encoding="utf-8"))
        out = export_conditions_to_bench_report(
            conditions,
            ttft_slo_ms=args.ttft_slo_ms,
            tpot_slo_ms=args.tpot_slo_ms,
            out_path=args.out,
        )
        print(f"BENCH_REPORT={out}")
        return 0
    base_doc = json.loads(args.baseline.read_text(encoding="utf-8"))
    cand_doc = json.loads(args.candidate.read_text(encoding="utf-8"))
    diff_res = diff_reports(base_doc, cand_doc)
    print(render_diff_markdown(diff_res))
    return 1 if args.fail_on_regression and diff_res.status == "REGRESS" else 0


if __name__ == "__main__":
    raise SystemExit(main())
