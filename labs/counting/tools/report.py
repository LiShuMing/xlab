#!/usr/bin/env python3
"""Run or parse `labs/counting` CSV benchmarks and emit `bench-report-v1` JSON."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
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
    run_checked_command,
    write_report,
)

DEFAULT_IMPLS: tuple[str, ...] = (
    "01_atomic",
    "02_stat_perthread",
    "03_stat_end",
    "04_lim_simple",
    "05_lim_atomic",
    "06_lim_sig",
    "07_striped",
    "08_lim_membarrier",
)

SUITES: dict[str, dict[str, object]] = {
    "quick": {
        "threads": (1, 4, 16),
        "duration_ms": 120,
        "warmup_ms": 40,
        "repeats": 1,
        "read_pct": 0.0,
        "batch": 1024,
    },
    "standard": {
        "threads": (1, 2, 4, 8, 16),
        "duration_ms": 300,
        "warmup_ms": 80,
        "repeats": 3,
        "read_pct": 0.0,
        "batch": 1024,
    },
    "manycore": {
        "threads": (1, 4, 16, 48, 96),
        "duration_ms": 250,
        "warmup_ms": 80,
        "repeats": 3,
        "read_pct": 0.0,
        "batch": 1024,
    },
}


@dataclass(frozen=True)
class BenchRecord:
    """One parsed line emitted by `bench_runner.c --csv` or `--json`."""

    name: str
    os_name: str
    arch: str
    cache_line_size: int
    threads: int
    read_pct: float
    batch: int
    total_ops: int
    elapsed_ms: float
    mops_s: float
    ns_per_op: float
    fairness_min_max: float
    cv_pct: float = 0.0
    limit_rejects: int = 0


def parse_json_lines(lines: Iterable[str]) -> list[BenchRecord]:
    """Parse newline-delimited JSON objects from `bench_runner --json`."""
    records: list[BenchRecord] = []
    for line_no, raw_line in enumerate(lines, 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        doc = json.loads(stripped)
        records.append(
            BenchRecord(
                name=str(doc["name"]).strip(),
                os_name=str(doc["os"]).strip(),
                arch=str(doc["arch"]).strip(),
                cache_line_size=int(doc["cache_line_size"]),
                threads=int(doc["threads"]),
                read_pct=_parse_finite_float(str(doc["read_pct"]), "read_pct", line_no),
                batch=int(doc["batch"]),
                total_ops=int(doc["total_ops"]),
                elapsed_ms=_parse_finite_float(str(doc["elapsed_ms"]), "elapsed_ms", line_no),
                mops_s=_parse_finite_float(str(doc["mops_s"]), "mops_s", line_no),
                ns_per_op=_parse_finite_float(str(doc["ns_per_op"]), "ns_per_op", line_no),
                fairness_min_max=_parse_finite_float(
                    str(doc["fairness_min_max"]), "fairness_min_max", line_no
                ),
                cv_pct=_parse_finite_float(str(doc.get("cv_pct", 0.0)), "cv_pct", line_no),
                limit_rejects=int(doc.get("limit_rejects", 0)),
            )
        )
    if not records:
        raise ValueError("no JSON benchmark records found")
    return records


def _parse_finite_float(raw: str, field: str, line_no: int) -> float:
    val = float(raw)
    if not math.isfinite(val):
        raise ValueError(f"line {line_no}: {field} must be finite, got {raw!r}")
    return val


def parse_csv_lines(lines: Iterable[str]) -> list[BenchRecord]:
    """Parse 12-column CSV lines from `bench_runner --csv` into BenchRecord objects."""
    records: list[BenchRecord] = []
    for line_no, raw_line in enumerate(lines, 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = next(csv.reader([stripped]))
        if len(fields) != 12:
            raise ValueError(
                f"line {line_no}: expected 12 CSV columns from bench_runner --csv, got {len(fields)}"
            )
        records.append(
            BenchRecord(
                name=fields[0].strip(),
                os_name=fields[1].strip(),
                arch=fields[2].strip(),
                cache_line_size=int(fields[3]),
                threads=int(fields[4]),
                read_pct=_parse_finite_float(fields[5], "read_pct", line_no),
                batch=int(fields[6]),
                total_ops=int(fields[7]),
                elapsed_ms=_parse_finite_float(fields[8], "elapsed_ms", line_no),
                mops_s=_parse_finite_float(fields[9], "mops_s", line_no),
                ns_per_op=_parse_finite_float(fields[10], "ns_per_op", line_no),
                fairness_min_max=_parse_finite_float(fields[11], "fairness_min_max", line_no),
            )
        )
    if not records:
        raise ValueError("no CSV benchmark records found")
    return records


def build_bench_report(
    records: Sequence[BenchRecord],
    *,
    suite: str = "quick",
    title: str | None = None,
    seed: int = 0,
    env: Mapping[str, object] | None = None,
    generated_at: str | None = None,
    notes: Sequence[str] | None = None,
) -> dict[str, object]:
    """Aggregate counting CSV records into a validated `bench-report-v1` payload."""
    if not records:
        raise ValueError("records must not be empty")

    grouped: dict[tuple[int, float, int, str, int], list[BenchRecord]] = defaultdict(list)
    for rec in records:
        grouped[(rec.threads, rec.read_pct, rec.batch, rec.arch, rec.cache_line_size)].append(rec)

    sections = []
    for key in sorted(grouped.keys()):
        threads, read_pct, batch, arch, cache_line = key
        group = sorted(grouped[key], key=lambda item: item.name)
        baseline = next((item for item in group if item.name == "01_atomic"), None)

        rows = []
        for item in group:
            speedup = (
                round(item.mops_s / baseline.mops_s, 3)
                if baseline is not None and baseline.mops_s > 0
                else None
            )
            rows.append(
                make_row(
                    item.name,
                    {
                        "mops_s": round(item.mops_s, 2),
                        "ns_per_op": round(item.ns_per_op, 2),
                        "fairness_min_max": round(item.fairness_min_max, 3),
                        "cv_pct": round(item.cv_pct, 2),
                        "total_ops": item.total_ops,
                        "elapsed_ms": round(item.elapsed_ms, 2),
                        "speedup_vs_atomic": speedup,
                    },
                )
            )
        heading = (
            f"Threads={threads} | read={read_pct:.2f}% | batch={batch} "
            f"| arch={arch} (cl={cache_line}B)"
        )
        sections.append(make_section(heading, rows))

    peak = max(records, key=lambda item: item.mops_s)
    resolved_env = dict(env) if env is not None else collect_env_info(LAB_ROOT)
    resolved_notes = (
        list(notes)
        if notes is not None
        else [
            "Throughput (mops_s) and latency (ns_per_op) use median across repeats.",
            "speedup_vs_atomic compares each implementation against 01_atomic in the same group.",
        ]
    )
    sha8 = str(resolved_env.get("git_sha", "unknown"))[:8]
    run_id = f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{sha8}"

    return build_report(
        lab="counting",
        title=title or f"Parallel Counter Benchmark ({suite})",
        seed=seed,
        env=resolved_env,
        suite=suite,
        schema_version=SCHEMA_VERSION_V1_1,
        generated_at=generated_at,
        summary={
            "suite": suite,
            "samples": len(records),
            "sections": len(sections),
            "implementations": len({rec.name for rec in records}),
            "peak_mops_s": round(peak.mops_s, 2),
            "peak_impl": peak.name,
        },
        sections=sections,
        notes=resolved_notes,
        metadata={
            "os_targets": sorted({rec.os_name for rec in records}),
            "arches": sorted({rec.arch for rec in records}),
        },
        run=make_run_info(
            run_id=run_id,
            command=f"python3 tools/report.py --run --suite {suite}",
            tags=[suite, "counting"],
            status="ok",
        ),
        metric_specs={
            "mops_s": make_metric_spec(
                direction="higher_is_better",
                unit="Mops/s",
                warn_pct=10,
                fail_pct=25,
                kind="throughput",
            ),
            "ns_per_op": make_metric_spec(
                direction="lower_is_better", unit="ns", warn_pct=10, fail_pct=25, kind="latency"
            ),
            "fairness_min_max": make_metric_spec(
                direction="higher_is_better", unit="ratio", kind="ratio"
            ),
            "cv_pct": make_metric_spec(direction="lower_is_better", unit="%", kind="ratio"),
            "speedup_vs_atomic": make_metric_spec(
                direction="higher_is_better", unit="x", kind="ratio"
            ),
        },
    )


def run_benchmark_matrix(
    bin_dir: Path,
    *,
    impls: Sequence[str],
    threads: Sequence[int],
    duration_ms: int,
    warmup_ms: int,
    repeats: int,
    read_pct: float,
    batch: int,
) -> list[BenchRecord]:
    """Execute compiled `bench_<impl>` binaries with `--csv` and parse their output."""
    csv_lines: list[str] = []
    for impl in impls:
        binary = bin_dir / f"bench_{impl}"
        if not binary.is_file():
            raise FileNotFoundError(
                f"missing benchmark binary: {binary} (run `make -C labs/counting all` first)"
            )
        for th in threads:
            cmd = [
                str(binary),
                "--threads",
                str(th),
                "--duration-ms",
                str(duration_ms),
                "--warmup-ms",
                str(warmup_ms),
                "--repeats",
                str(repeats),
                "--read-pct",
                str(read_pct),
                "--batch",
                str(batch),
                "--json",
            ]
            timeout_s = max(30, int(((duration_ms + warmup_ms) * repeats) / 1000) + 30)
            proc = run_checked_command(cmd, cwd=LAB_ROOT, timeout=timeout_s)
            csv_lines.extend(proc.stdout.splitlines())
    return parse_json_lines(csv_lines)


def _parse_int_csv(raw: str) -> list[int]:
    values = [int(part.strip()) for part in raw.split(",") if part.strip()]
    if not values or any(v < 1 for v in values):
        raise argparse.ArgumentTypeError("expected comma-separated positive integers")
    return values


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--input",
        help="Path to CSV output from bench_runner --csv (or '-' for stdin)",
    )
    mode.add_argument(
        "--run",
        action="store_true",
        help="Run compiled bench_<impl> binaries and collect CSV output",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=LAB_ROOT / ".local/bench-report.json",
        help="Output path for bench-report-v1 JSON",
    )
    parser.add_argument(
        "--suite",
        choices=sorted(SUITES.keys()),
        default="quick",
        help="Benchmark suite preset (used with --run and report metadata)",
    )
    parser.add_argument("--bin-dir", type=Path, default=LAB_ROOT / "bin")
    parser.add_argument("--threads", type=_parse_int_csv, default=None)
    parser.add_argument("--duration-ms", type=int, default=None)
    parser.add_argument("--warmup-ms", type=int, default=None)
    parser.add_argument("--repeats", type=int, default=None)
    parser.add_argument("--read-pct", type=float, default=None)
    parser.add_argument("--batch", type=int, default=None)
    parser.add_argument("--title", default=None)
    args = parser.parse_args(argv)

    if args.run:
        preset = SUITES[args.suite]
        records = run_benchmark_matrix(
            args.bin_dir.resolve(),
            impls=DEFAULT_IMPLS,
            threads=args.threads if args.threads is not None else preset["threads"],  # type: ignore[arg-type]
            duration_ms=args.duration_ms if args.duration_ms is not None else preset["duration_ms"],  # type: ignore[arg-type]
            warmup_ms=args.warmup_ms if args.warmup_ms is not None else preset["warmup_ms"],  # type: ignore[arg-type]
            repeats=args.repeats if args.repeats is not None else preset["repeats"],  # type: ignore[arg-type]
            read_pct=args.read_pct if args.read_pct is not None else preset["read_pct"],  # type: ignore[arg-type]
            batch=args.batch if args.batch is not None else preset["batch"],  # type: ignore[arg-type]
        )
    elif args.input == "-":
        raw_lines = sys.stdin.read().splitlines()
        first = next(
            (ln.strip() for ln in raw_lines if ln.strip() and not ln.strip().startswith("#")), ""
        )
        records = (
            parse_json_lines(raw_lines) if first.startswith("{") else parse_csv_lines(raw_lines)
        )
    else:
        raw_lines = Path(args.input).read_text(encoding="utf-8").splitlines()
        first = next(
            (ln.strip() for ln in raw_lines if ln.strip() and not ln.strip().startswith("#")), ""
        )
        records = (
            parse_json_lines(raw_lines) if first.startswith("{") else parse_csv_lines(raw_lines)
        )

    payload = build_bench_report(records, suite=args.suite, title=args.title)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    out_path = write_report(args.output, payload)
    if args.run:
        append_ledger(LAB_ROOT / ".local" / "ledger.jsonl", out_path, payload)
    print(f"BENCH_REPORT={out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
