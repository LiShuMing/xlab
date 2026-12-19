#!/usr/bin/env python3
"""Run kernel-lens release microbenchmarks and emit bench-report-v1.1 JSON."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
LIBS_ROOT = LAB_ROOT.parent / "libs"
if str(LIBS_ROOT) not in sys.path:
    sys.path.insert(0, str(LIBS_ROOT))

from bench_report import (  # noqa: E402
    SCHEMA_VERSION_V1_1,
    append_ledger,
    build_report,
    collect_env_info,
    make_metric_spec,
    make_row,
    make_run_info,
    make_section,
    write_report,
)


def main() -> int:
    t0 = time.perf_counter()
    binary = LAB_ROOT / "kernel-lens" / "target" / "release" / "kernel-lens"
    if not binary.is_file():
        subprocess.run(
            [
                "cargo",
                "build",
                "--release",
                "--offline",
                "--locked",
                "--manifest-path",
                str(LAB_ROOT / "kernel-lens" / "Cargo.toml"),
            ],
            check=True,
        )

    kinds = ("cpu", "memory", "scheduler", "tcp-loopback")
    rows = []
    summary: dict[str, object] = {}
    for kind in kinds:
        proc = subprocess.run(
            [
                str(binary),
                "--benchmark",
                kind,
                "--bench-duration-ms",
                "200",
                "--bench-rounds",
                "3",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        doc = json.loads(proc.stdout)
        metrics: dict[str, object] = {}
        for m in doc.get("measurements", []):
            name = str(m["name"])
            val = round(float(m["median"]), 3)
            if kind == "cpu":
                metrics["m_iters_per_s"] = val
                summary["cpu_m_iters_per_s"] = val
            elif kind == "memory":
                metrics["copy_gib_s"] = val
                summary["memory_copy_gib_s"] = val
            elif kind == "tcp-loopback":
                metrics["tcp_gib_s"] = val
                summary["tcp_loopback_gib_s"] = val
            elif kind == "scheduler":
                if "p50" in name:
                    metrics["rtt_p50_us"] = val
                    summary["sched_rtt_p50_us"] = val
                elif "p95" in name:
                    metrics["rtt_p95_us"] = val
                elif "p99" in name:
                    metrics["rtt_p99_us"] = val
                    summary["sched_rtt_p99_us"] = val
                else:
                    metrics["rtt_mean_us"] = val
        rows.append(make_row(kind, metrics))

    env = collect_env_info(LAB_ROOT)
    sha8 = str(env.get("git_sha", "unknown"))[:8]
    run_id = f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{sha8}"
    report = build_report(
        lab="linux",
        title="Linux kernel-lens Microbenchmark Suite (CPU / Memory / Scheduler / TCP)",
        seed=0,
        env=env,
        suite="kernel-lens",
        schema_version=SCHEMA_VERSION_V1_1,
        summary=summary,
        sections=[make_section("kernel-lens Release Benchmarks (3-round median)", rows)],
        notes=[
            "Unpinned CPU/NUMA on shared Linux host; scheduler includes channel sync + wakeup tail latency (p50/p95/p99).",
            "No raw block access, privilege escalation, or external network traffic.",
        ],
        run=make_run_info(
            run_id=run_id,
            command="python3 labs/linux/tools/bench_report_export.py",
            tags=["kernel-lens", "linux"],
            duration_s=round(time.perf_counter() - t0, 3),
            status="ok",
        ),
        metric_specs={
            "m_iters_per_s": make_metric_spec(
                direction="higher_is_better", unit="M iter/s", kind="throughput"
            ),
            "copy_gib_s": make_metric_spec(
                direction="higher_is_better", unit="GiB/s", kind="throughput"
            ),
            "tcp_gib_s": make_metric_spec(
                direction="higher_is_better", unit="GiB/s", kind="throughput"
            ),
            "rtt_mean_us": make_metric_spec(direction="lower_is_better", unit="us", kind="latency"),
            "rtt_p50_us": make_metric_spec(direction="lower_is_better", unit="us", kind="latency"),
            "rtt_p95_us": make_metric_spec(direction="lower_is_better", unit="us", kind="latency"),
            "rtt_p99_us": make_metric_spec(direction="lower_is_better", unit="us", kind="latency"),
        },
    )
    out_path = LAB_ROOT / ".local" / "runs" / run_id / "bench-report.json"
    write_report(out_path, report)
    append_ledger(LAB_ROOT / ".local" / "ledger.jsonl", out_path, report)
    print(f"BENCH_REPORT={out_path}")
    for r in rows:
        print(f"  {r['label']:14s} {r['metrics']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
