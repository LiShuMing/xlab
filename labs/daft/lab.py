#!/usr/bin/env python3
"""Generate data and run isolated, auditable Daft learning experiments."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import signal
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from bootstrap import verify_ready

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".local"
MATRIX = {
    "plan": [("filter-first", 1024), ("udf-first", 1024)],
    "compute": [("builtin", 1024), ("row", 1024), ("batch", 1024)],
    "batch": [("batch-64", 64), ("batch-1024", 1024), ("batch-16384", 16384)],
    "state": [("stateless-thread", 1024), ("stateful-thread", 1024), ("stateful-process", 1024)],
    "errors": [("intentional-udf-error", 1024)],
}


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def doctor(display: bool = True) -> dict:
    verify_ready(LOCAL / "rootfs", ROOT / "image.lock.json")
    import daft

    information = {
        "python": sys.version,
        "executable": sys.executable,
        "libc": platform.libc_ver(),
        "machine": platform.machine(),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "versions": {
            name: importlib.metadata.version(name)
            for name in ["daft", "pyarrow", "numpy", "psutil"]
        },
        "daft_import": daft.__file__,
        "runtime_kind": "released-wheel",
        "source_reference": json.loads((ROOT / "source-reference.json").read_text()),
        "source_reference_is_runtime_build": False,
        "image": json.loads((ROOT / "image.lock.json").read_text()),
        "lock_sha256": digest(ROOT / "uv.lock"),
    }
    assert information["versions"]["daft"] == "0.7.26"
    assert hasattr(daft, "func") and hasattr(daft, "cls")
    if display:
        print(json.dumps(information, indent=2))
    return information


def generate(rows: int, files: int, skew: bool) -> None:
    import numpy as np
    import pyarrow as pa
    import pyarrow.parquet as pq

    if rows < 0 or not 1 <= files <= 128 or rows > 10_000_000:
        raise SystemExit("Require 0 <= rows <= 10000000 and 1 <= files <= 128")
    directory = LOCAL / "data"
    directory.mkdir(parents=True, exist_ok=True)
    # Only replace this generator's exact owned files, never arbitrary user data.
    old_manifest = directory / "manifest.json"
    if old_manifest.is_symlink():
        raise SystemExit("Generated manifest is a symlink; preserve and inspect it")
    if old_manifest.exists():
        previous = json.loads(old_manifest.read_text())
        owned_names = {record["name"] for record in previous["files"]}
        for existing in directory.glob("part-*.parquet"):
            if existing.is_symlink() or existing.name not in owned_names:
                raise SystemExit(
                    f"Unowned partition or symlink; preserve and inspect it: {existing}"
                )
        for record in previous["files"]:
            owned = directory / record["name"]
            if owned.parent != directory or not owned.name.startswith("part-"):
                raise ValueError("Unexpected file in generated-data manifest")
            if not owned.exists() or digest(owned) != record["sha256"]:
                raise SystemExit(f"Generated file changed; preserve and inspect it: {owned}")
        for record in previous["files"]:
            (directory / record["name"]).unlink()
    elif any(directory.glob("part-*.parquet")):
        raise SystemExit("Unowned Parquet files exist; refusing to replace them")
    records = []
    width = max(1, (rows + files - 1) // files)
    for index, start in enumerate(range(0, max(rows, 1), width)):
        ids = np.arange(start, min(start + width, rows), dtype=np.int64)
        groups = ids % 32
        if skew:
            groups = np.where(ids % 10 != 0, 0, groups)
        table = pa.table({"id": ids, "group": groups, "x": ids % 97})
        path = directory / f"part-{index:04d}.parquet"
        # Exclusive creation also refuses a newly appeared file or symlink.
        with path.open("xb") as output:
            pq.write_table(table, output, row_group_size=8192)
        records.append({"name": path.name, "rows": len(ids), "sha256": digest(path)})
    manifest = {
        "schema_version": 1,
        "rows": rows,
        "skew": skew,
        "generator": "id=arange(rows); x=id%97; group=id%32",
        "files": records,
    }
    old_manifest.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


def run(case: str, mode: str, repeats: int, threads: int | None = None) -> None:
    manifest_path = LOCAL / "data/manifest.json"
    if not manifest_path.exists():
        raise SystemExit("Generate input first: python lab.py generate")
    manifest = json.loads(manifest_path.read_text())
    for record in manifest["files"]:
        if digest(LOCAL / "data" / record["name"]) != record["sha256"]:
            raise SystemExit("Input differs from its generated manifest")
    identifier = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    directory = LOCAL / "runs" / identifier
    directory.mkdir(parents=True)
    environment = doctor(display=False)
    (directory / "environment.json").write_text(json.dumps(environment, indent=2) + "\n")
    (directory / "input.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (directory / "code.json").write_text(
        json.dumps({name: digest(ROOT / name) for name in ["lab.py", "experiments.py"]}, indent=2)
        + "\n"
    )
    child_env = os.environ.copy()
    if threads is not None:
        if threads < 1:
            raise SystemExit("--threads must be >= 1")
        child_env["RAYON_NUM_THREADS"] = str(threads)
    failures = []
    cases = list(MATRIX) if case == "all" else [case]
    for name in cases:
        for variant, batch_size in MATRIX[name]:
            for repeat in range(repeats):
                output = directory / f"{name}-{variant}-{repeat}"
                command = [
                    sys.executable,
                    str(ROOT / "experiments.py"),
                    "--case",
                    name,
                    "--variant",
                    variant,
                    "--batch-size",
                    str(batch_size),
                    "--mode",
                    mode,
                    "--output",
                    str(output),
                ]
                with (directory / f"{output.name}.log").open("w") as log:
                    try:
                        process = subprocess.Popen(
                            command,
                            cwd=ROOT,
                            env=child_env,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                            start_new_session=True,
                        )
                        if process.wait(timeout=180):
                            failures.append(output.name)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                        failures.append(output.name)
                print(f"{'FAIL' if output.name in failures else 'PASS'} {output.name}", flush=True)
                if failures:
                    break
            if failures:
                break
        if failures:
            break
    summary = {
        "run_id": identifier,
        "case": case,
        "mode": mode,
        "repeats": repeats,
        "threads": threads if threads is not None else int(child_env.get("RAYON_NUM_THREADS", "4")),
        "status": "failed" if failures else "passed",
        "failures": failures,
    }
    (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    write_report(directory)
    print(f"Evidence: {directory}")
    if failures:
        raise SystemExit(1)


def write_report(directory: Path) -> None:
    summary = json.loads((directory / "summary.json").read_text())
    input_manifest = json.loads((directory / "input.json").read_text())
    lines = [
        "# Daft native 实验记录",
        "",
        f"运行：`{summary['run_id']}`；状态：**{summary['status']}**。",
        "",
        f"输入 {input_manifest['rows']} 行；模式 `{summary['mode']}`。",
        "实际运行 Daft 0.7.26 发行包；源码参考 checkout 没有参与本次构建。",
        "",
        "| 实验 / 变体 | 结果 | 查询秒数 | 批调用 | UDF 输入行数 | 初始化次数 | UDF PID |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for path in sorted(directory.glob("*/result.json")):
        result = json.loads(path.read_text())
        observation = result["observations"]
        seconds = result.get("query_seconds")
        cells = [
            f"{result['case']} / {result['variant']}",
            result["status"],
            f"{seconds:.4f}" if seconds is not None else "—",
            observation["batch_calls"],
            observation["udf_input_rows"],
            observation["initializations"],
            observation["udf_pids"],
        ]
        lines.append("| " + " | ".join("—" if cell is None else str(cell) for cell in cells) + " |")
    lines += [
        "",
        "事件采集影响耗时；此表用于学习执行机制，不是公平性能基准。",
        "详细版本、代码和输入哈希见同目录 JSON；计划和事件见各变体子目录。",
        "",
    ]
    (directory / "report.md").write_text("\n".join(lines))


def report() -> None:
    runs = LOCAL / "runs"
    if not runs.exists():
        raise SystemExit("No runs recorded")
    for directory in sorted(runs.iterdir()):
        summary_path = directory / "summary.json"
        if not summary_path.exists() or (directory / "audit.json").exists():
            continue
        print(json.dumps(json.loads(summary_path.read_text())))
        for path in sorted(directory.glob("*/result.json")):
            result = json.loads(path.read_text())
            observations = result["observations"]
            print(
                json.dumps(
                    {
                        "case": result["case"],
                        "variant": result["variant"],
                        "status": result["status"],
                        "seconds": result.get("query_seconds"),
                        **observations,
                    }
                )
            )


def _import_bench_report():
    libs_dir = ROOT.parent / "libs"
    if not libs_dir.is_dir():
        raise SystemExit(
            "labs/libs not visible from this chroot; run `python3 labs/daft/lab.py export-bench` on the host."
        )
    if str(libs_dir) not in sys.path:
        sys.path.insert(0, str(libs_dir))
    import bench_report  # type: ignore[import-not-found]

    return bench_report


def export_run_to_bench_report(run_dir: Path, out_path: Path | None = None) -> Path:
    """Export a `.local/runs/<run_id>` directory into `bench-report-v1.1`."""
    br = _import_bench_report()
    summary_path = run_dir / "summary.json"
    if not summary_path.exists():
        raise FileNotFoundError(f"missing summary.json in {run_dir}")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    input_path = run_dir / "input.json"
    input_manifest = (
        json.loads(input_path.read_text(encoding="utf-8")) if input_path.exists() else {}
    )
    rows_count = int(input_manifest.get("rows", 0))

    grouped: dict[tuple[str, str], list[dict]] = {}
    for res_path in sorted(run_dir.glob("*/result.json")):
        payload = json.loads(res_path.read_text(encoding="utf-8"))
        grouped.setdefault((payload["case"], payload["variant"]), []).append(payload)

    sections_by_case: dict[str, list[dict]] = {}
    all_seconds: list[float] = []
    for (case_name, variant), records in sorted(grouped.items()):
        timings = [
            float(r["query_seconds"]) * 1000.0
            for r in records
            if r.get("query_seconds") is not None
        ]
        all_seconds.extend(t / 1000.0 for t in timings)
        obs = records[0].get("observations", {})
        metrics: dict[str, object] = {
            "status": records[0].get("status", "unknown"),
            "repeats": len(records),
        }
        if timings:
            timings_sorted = sorted(timings)
            median_ms = timings_sorted[len(timings_sorted) // 2]
            metrics["query_ms"] = round(median_ms, 3)
            metrics["min_ms"] = round(timings_sorted[0], 3)
            metrics["max_ms"] = round(timings_sorted[-1], 3)
            if rows_count > 0 and median_ms > 0:
                metrics["rows_per_sec"] = round(rows_count / (median_ms / 1000.0), 1)
        if isinstance(obs.get("peak_pss_bytes"), (int, float)):
            metrics["peak_pss_mib"] = round(obs["peak_pss_bytes"] / (1024.0 * 1024.0), 2)
        if isinstance(obs.get("batch_calls"), int):
            metrics["batch_calls"] = obs["batch_calls"]
        if isinstance(obs.get("udf_input_rows"), int):
            metrics["udf_input_rows"] = obs["udf_input_rows"]
        if isinstance(obs.get("initializations"), int):
            metrics["initializations"] = obs["initializations"]
        sections_by_case.setdefault(case_name, []).append(br.make_row(variant, metrics))

    sections = [
        br.make_section(f"Case: {case_name}", case_rows)
        for case_name, case_rows in sorted(sections_by_case.items())
    ]
    if not sections:
        raise ValueError(f"no */result.json files found in {run_dir}")

    env = br.collect_env_info(ROOT)
    run_id = str(summary.get("run_id") or run_dir.name)
    mode = str(summary.get("mode", "evidence"))
    threads = int(summary.get("threads", 4))
    rep = br.build_report(
        lab="daft",
        title=f"Daft Columnar Execution Lab ({mode}, rows={rows_count}, threads={threads})",
        seed=0,
        env=env,
        suite=f"{summary.get('case', 'all')}-{mode}",
        schema_version=br.SCHEMA_VERSION_V1_1,
        summary={
            "mode": mode,
            "rows": rows_count,
            "threads": threads,
            "variants": sum(len(s["rows"]) for s in sections),
            "status": str(summary.get("status", "unknown")),
        },
        sections=sections,
        notes=[
            "Daft native execution experiments comparing builtin expressions, row/batch Python UDFs, and filter pushdown.",
            "Timing mode disables JSONL event instrumentation for cleaner latency measurements.",
        ],
        run=br.make_run_info(
            run_id=run_id,
            command=f"./env.sh python lab.py run --case {summary.get('case', 'all')} --mode {mode} --threads {threads}",
            tags=["daft", "columnar", mode],
            duration_s=round(sum(all_seconds), 3),
            status="ok" if summary.get("status") == "passed" else "failed",
        ),
        metric_specs={
            "query_ms": br.make_metric_spec(
                direction="lower_is_better",
                unit="ms",
                warn_pct=20.0,
                fail_pct=50.0,
                kind="latency",
            ),
            "rows_per_sec": br.make_metric_spec(
                direction="higher_is_better",
                unit="rows/s",
                warn_pct=20.0,
                fail_pct=50.0,
                kind="throughput",
            ),
            "peak_pss_mib": br.make_metric_spec(
                direction="lower_is_better",
                unit="MiB",
                warn_pct=25.0,
                fail_pct=60.0,
                kind="memory",
            ),
        },
    )
    target = out_path if out_path is not None else run_dir / "bench-report.json"
    br.write_report(target, rep)
    br.append_ledger(LOCAL / "ledger.jsonl", target, rep)
    return target


def main() -> None:
    os.chdir(ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("doctor")
    generator = subparsers.add_parser("generate")
    generator.add_argument("--rows", type=int, default=100_000)
    generator.add_argument("--files", type=int, default=4)
    generator.add_argument("--skew", action="store_true")
    runner = subparsers.add_parser("run")
    runner.add_argument("--case", choices=["all", *MATRIX], default="all")
    runner.add_argument("--mode", choices=["evidence", "timing"], default="evidence")
    runner.add_argument("--repeats", type=int, choices=range(1, 11), default=1)
    runner.add_argument("--threads", type=int, default=None, help="RAYON_NUM_THREADS override")
    subparsers.add_parser("report")
    exporter = subparsers.add_parser("export-bench", help="Export run to bench-report-v1.1")
    exporter.add_argument("run_dir", nargs="?", help="Run directory under .local/runs/")
    exporter.add_argument("--out", type=Path, help="Output bench-report.json path")
    differ = subparsers.add_parser("diff", help="Diff two bench-report-v1.1 reports")
    differ.add_argument("baseline", type=Path)
    differ.add_argument("candidate", type=Path)
    differ.add_argument("--fail-on-regression", action="store_true")
    args = parser.parse_args()
    if args.command == "doctor":
        doctor()
    elif args.command == "generate":
        generate(args.rows, args.files, args.skew)
    elif args.command == "run":
        run(args.case, args.mode, args.repeats, args.threads)
    elif args.command == "export-bench":
        if args.run_dir:
            run_path = Path(args.run_dir)
        else:
            candidates = sorted(
                (
                    p
                    for p in (LOCAL / "runs").glob("*")
                    if (p / "summary.json").exists() and not (p / "audit.json").exists()
                ),
                key=lambda p: p.name,
            )
            if not candidates:
                raise SystemExit("No runs found under .local/runs/")
            run_path = candidates[-1]
        out = export_run_to_bench_report(run_path, args.out)
        print(f"BENCH_REPORT={out}")
    elif args.command == "diff":
        br = _import_bench_report()
        base_doc = json.loads(args.baseline.read_text(encoding="utf-8"))
        cand_doc = json.loads(args.candidate.read_text(encoding="utf-8"))
        diff_res = br.diff_reports(base_doc, cand_doc)
        print(br.render_diff_markdown(diff_res))
        if args.fail_on_regression and diff_res.status == "REGRESS":
            raise SystemExit(1)
    else:
        report()


if __name__ == "__main__":
    main()
