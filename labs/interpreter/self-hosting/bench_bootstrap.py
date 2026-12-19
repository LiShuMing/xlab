"""Run self-hosting bootstrap scaling benchmark (layers 1..3) and emit bench-report-v1.1."""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
LAB_DIR = ROOT_DIR.parent
sys.path.insert(0, str((LAB_DIR.parent / "libs").resolve()))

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
    env = collect_env_info(LAB_DIR)
    sha8 = env["git_sha"][:8]
    run_id = datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + sha8
    cmds = [
        ("layer1_direct", ["./xc", "./hello.c"]),
        ("layer2_self_host", ["./xc", "./xc.c", "./hello.c"]),
        ("layer3_double_self_host", ["./xc", "./xc.c", "./xc.c", "./hello.c"]),
    ]

    rows = []
    t_total_start = time.perf_counter()
    for label, cmd in cmds:
        t0 = time.perf_counter()
        out = subprocess.check_output(cmd, cwd=ROOT_DIR, text=True)
        wall_ms = (time.perf_counter() - t0) * 1000.0
        verified = "fibonacci(10) = 89" in out
        if not verified:
            raise RuntimeError(f"{label} failed verification: {out!r}")
        rows.append(
            make_row(
                label,
                {
                    "wall_ms": round(wall_ms, 2),
                    "verified_fib10": verified,
                },
            )
        )
    total_s = time.perf_counter() - t_total_start

    layer1_ms = max(float(rows[0]["metrics"]["wall_ms"]), 0.01)
    for row in rows:
        row["metrics"]["slowdown_vs_layer1"] = round(
            float(row["metrics"]["wall_ms"]) / layer1_ms, 2
        )

    report = build_report(
        lab="interpreter",
        title="Self-Hosting C Interpreter Bootstrap Scaling (Layers 1..3)",
        seed=0,
        env=env,
        suite="self-hosting",
        schema_version=SCHEMA_VERSION_V1_1,
        summary={
            "layer1_ms": rows[0]["metrics"]["wall_ms"],
            "layer2_ms": rows[1]["metrics"]["wall_ms"],
            "layer3_ms": rows[2]["metrics"]["wall_ms"],
            "layer3_vs_layer1_x": rows[2]["metrics"]["slowdown_vs_layer1"],
            "all_verified": all(bool(r["metrics"]["verified_fib10"]) for r in rows),
        },
        sections=[make_section("Self-Hosting Bootstrap Layers", rows)],
        notes=[
            "Layer 1 runs hello.c directly on native-compiled xc.",
            "Layer 2 runs xc.c on native xc to interpret hello.c.",
            "Layer 3 runs xc.c inside xc.c inside native xc to interpret hello.c.",
        ],
        run=make_run_info(
            run_id=run_id,
            command="make -C labs/interpreter/self-hosting bench",
            tags=["self-hosting", "bootstrap"],
            duration_s=round(total_s, 3),
            status="ok",
        ),
        metric_specs={
            "wall_ms": make_metric_spec(
                direction="lower_is_better",
                unit="ms",
                warn_pct=20.0,
                fail_pct=50.0,
                kind="latency",
            ),
            "slowdown_vs_layer1": make_metric_spec(
                direction="lower_is_better",
                unit="x",
                kind="ratio",
            ),
        },
    )

    out_path = LAB_DIR / ".local" / "runs" / run_id / "bench-report.json"
    write_report(out_path, report)
    append_ledger(LAB_DIR / ".local" / "ledger.jsonl", out_path, report)
    print(f"BENCH_REPORT={out_path}")
    for row in rows:
        lbl = row["label"]
        ms = row["metrics"]["wall_ms"]
        ratio = row["metrics"]["slowdown_vs_layer1"]
        print(f"  {lbl:24s} {ms:8.2f} ms ({ratio}x)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
