#!/usr/bin/env python3
"""Emit a validated `bench-report-v1.1` JSON artifact for `labs/verified-kernels`."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
LIBS_ROOT = LAB_ROOT.parent / "libs"
if str(LIBS_ROOT) not in sys.path:
    sys.path.insert(0, str(LIBS_ROOT))

from bench_report import (  # noqa: E402
    SCHEMA_VERSION_V1_1,
    build_report,
    collect_env_info,
    make_metric_spec,
    make_row,
    make_run_info,
    make_section,
    validate_report,
    write_report,
)


def build_phase0_report(
    measurements: list[dict[str, object]],
    *,
    status: str = "ok",
    mode: str = "phase0-offline-smoke",
    duration_s: float = 0.0,
) -> dict:
    env = collect_env_info(LAB_ROOT)
    rows = [
        make_row(
            str(item["label"]),
            {
                "case_id": str(item["case_id"]),
                "engine": str(item.get("engine", "rattle")),
                "phase": str(item.get("phase", "phase0")),
                "wall_s": round(float(item["wall_s"]), 4),
                "axioms_foreign": int(item.get("axioms_foreign", 0)),
            },
        )
        for item in measurements
    ]
    metric_specs = {
        "wall_s": make_metric_spec(direction="lower_is_better", unit="s", kind="latency"),
        "axioms_foreign": make_metric_spec(
            direction="lower_is_better", unit="count", kind="counter"
        ),
    }
    section = make_section("Verification & Toolchain Stages", rows)
    summary = {
        "stages_recorded": len(rows),
        "total_wall_s": round(sum(float(item["wall_s"]) for item in measurements), 4),
        "foreign_ffi_axioms": sum(int(item.get("axioms_foreign", 0)) for item in measurements),
    }
    run_info = make_run_info(
        status=status,
        duration_s=round(duration_s, 4),
        command=f"python3 tools/export_bench.py ({mode})",
        tags=["verified-kernels", mode],
    )
    report = build_report(
        lab="verified-kernels",
        title="Verified Kernels — Toolchain & Proof Stage Report",
        seed=0,
        env=env,
        summary=summary,
        sections=[section],
        run=run_info,
        metric_specs=metric_specs,
        schema_version=SCHEMA_VERSION_V1_1,
    )
    validate_report(report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export bench-report-v1.1 JSON for verified-kernels."
    )
    parser.add_argument("--input", type=Path, help="JSON file containing a list of stage metrics.")
    parser.add_argument(
        "--demo-offline",
        action="store_true",
        help="Generate a deterministic offline schema-smoke report without Docker.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=LAB_ROOT / ".local" / "bench" / "verified-kernels-bench.json",
        help="Output JSON path.",
    )
    args = parser.parse_args(argv)

    t0 = time.perf_counter()
    if args.input:
        measurements = json.loads(args.input.read_text(encoding="utf-8"))
        mode = "measured"
    elif args.demo_offline:
        measurements = [
            {
                "case_id": "offline-axioms-audit",
                "label": "Offline Axioms & Contract Audit Smoke",
                "engine": "python-stdlib",
                "phase": "phase0",
                "wall_s": 0.001,
                "axioms_foreign": 0,
            }
        ]
        mode = "phase0-offline-smoke"
    else:
        parser.error("Pass either --input <metrics.json> or --demo-offline.")

    report = build_phase0_report(
        measurements,
        mode=mode,
        duration_s=time.perf_counter() - t0,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_report(args.out, report)
    print(f"Wrote validated bench-report-v1.1 to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
