#!/usr/bin/env python3
"""Unified CLI for `labs/verified-kernels`: doctor, tracks, audit, run-examples, bench-compare, export-bench, diff, smoke."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent
LOCAL_DIR = LAB_ROOT / ".local"
TOOLS_DIR = LAB_ROOT / "tools"
LIBS_DIR = LAB_ROOT.parent / "libs"

for _path in (LAB_ROOT, TOOLS_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import axioms_audit  # noqa: E402
import doctor as doctor_mod  # noqa: E402
import export_bench as export_bench_mod  # noqa: E402


@dataclass(frozen=True)
class TrackStep:
    """One concrete experiment or verification milestone in a study track."""

    id: str
    title: str
    phase: str
    status: str  # "ready" | "planned"
    summary: str
    command: str
    artifacts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Track:
    """Ordered study and experiment track for formally verified kernels."""

    id: str
    title: str
    goal: str
    steps: tuple[TrackStep, ...]


@dataclass(frozen=True)
class RattleExample:
    """Executable `.rt` example compiled and verified with the bootstrapped `rattle` binary."""

    name: str
    crate_name: str
    source_rel: str
    expected_stdout_contains: tuple[str, ...]
    expect_audit_clean: bool = True


@dataclass(frozen=True)
class BenchKernel:
    """Paired Rattle and C++20 kernel for head-to-head checksum and latency comparison."""

    id: str
    title: str
    crate_name: str
    rattle_src_rel: str
    cpp_src_rel: str
    metric_line_re: str
    throughput_unit: str
    cpus: int = 1
    cpp_extra_flags: tuple[str, ...] = ()


RATTLE_EXAMPLES: tuple[RattleExample, ...] = (
    RattleExample(
        name="bounds-sum",
        crate_name="bounds_sum",
        source_rel="01-bounds-and-contracts/bounds_sum/src/main.rt",
        expected_stdout_contains=("bounds_sum: checksum=210 len=6 ok",),
        expect_audit_clean=True,
    ),
    RattleExample(
        name="varint-codec",
        crate_name="varint_codec",
        source_rel="01-bounds-and-contracts/varint_codec/src/main.rt",
        expected_stdout_contains=(
            "varint_codec: roundtrip 7 vectors ok",
            "varint_codec: truncated_err=ok",
        ),
        expect_audit_clean=True,
    ),
    RattleExample(
        name="tinykv-walkv",
        crate_name="walkv_core",
        source_rel="02-verified-walkv-core/rattle/src/main.rt",
        expected_stdout_contains=(
            "walkv: self_tests=ok crc_rfc3720=0xe3069283",
            "walkv: frames=4096 live=819 repeats=50 checksum=",
        ),
        expect_audit_clean=True,
    ),
    RattleExample(
        name="hashmap-linear",
        crate_name="hashmap_linear",
        source_rel="03-verified-hashmap/rattle/src/main.rt",
        expected_stdout_contains=(
            "hashmap: self_tests=ok cap=131072 size=65536",
            "hashmap: lookups=3276800 checksum=",
            "hashmap: churn_ops=16384 post_size=65536 ok",
        ),
        expect_audit_clean=True,
    ),
    RattleExample(
        name="cache-sieve-s3fifo",
        crate_name="cache_sieve_s3fifo",
        source_rel="04-verified-cache/rattle/src/main.rt",
        expected_stdout_contains=(
            "cache: self_tests=ok sieve_hits=126516 s3_hits=132203",
            "cache: ops=2000000 checksum=",
        ),
        expect_audit_clean=True,
    ),
    RattleExample(
        name="concurrency-lockfree",
        crate_name="concurrency_lockfree",
        source_rel="05-verified-concurrency/rattle/src/main.rt",
        expected_stdout_contains=(
            "concurrency: deque_tasks=200000",
            "exact_once=ok",
            "concurrency: limit_cap=100000 admitted=100000 rejected=300000 drained=0 exact_limit=ok",
        ),
        expect_audit_clean=True,
    ),
)

BENCH_KERNELS: tuple[BenchKernel, ...] = (
    BenchKernel(
        id="tinykv-walkv",
        title="TinyKV WAL Codec (CRC32C + Replay + Compaction, 4096 frames x 50)",
        crate_name="walkv_core",
        rattle_src_rel="02-verified-walkv-core/rattle/src/main.rt",
        cpp_src_rel="02-verified-walkv-core/cpp/walkv_bench.cc",
        metric_line_re=(
            r"walkv: frames=\d+ live=\d+ repeats=\d+ checksum=(\d+) "
            r"elapsed_ms=([0-9.]+) frames_per_sec=([0-9.]+)"
        ),
        throughput_unit="frames/s",
    ),
    BenchKernel(
        id="hashmap-linear",
        title="HashMap LinearMap (65536 keys, 3.28M 50%-hit lookups + 16k churn)",
        crate_name="hashmap_linear",
        rattle_src_rel="03-verified-hashmap/rattle/src/main.rt",
        cpp_src_rel="03-verified-hashmap/cpp/hashmap_bench.cc",
        metric_line_re=(r"hashmap: lookups=\d+ checksum=(\d+) elapsed_ms=([0-9.]+) mops=([0-9.]+)"),
        throughput_unit="Mops/s",
    ),
    BenchKernel(
        id="cache-sieve-s3fifo",
        title="Cache SIEVE & S3-FIFO (cap=4096, 2.0M trace ops, flat slot pools)",
        crate_name="cache_sieve_s3fifo",
        rattle_src_rel="04-verified-cache/rattle/src/main.rt",
        cpp_src_rel="04-verified-cache/cpp/cache_bench.cc",
        metric_line_re=r"cache: ops=\d+ checksum=(\d+) elapsed_ms=([0-9.]+) mops=([0-9.]+)",
        throughput_unit="Mops/s",
    ),
    BenchKernel(
        id="concurrency-lockfree",
        title="Lock-Free Concurrency (4T Chase-Lev 200k + 4T Atomic Limit Counter 400k)",
        crate_name="concurrency_lockfree",
        rattle_src_rel="05-verified-concurrency/rattle/src/main.rt",
        cpp_src_rel="05-verified-concurrency/cpp/concurrency_bench.cc",
        metric_line_re=(r"concurrency: ops=\d+ checksum=(\d+) elapsed_ms=([0-9.]+) mops=([0-9.]+)"),
        throughput_unit="Mops/s",
        cpus=4,
        cpp_extra_flags=("-pthread",),
    ),
)

LOOPHOLE_DEMO_REL = "01-bounds-and-contracts/spec_loophole_demo/src/lib.rt"


TRACKS: tuple[Track, ...] = (
    Track(
        id="phase0-env",
        title="Phase 0: OCI Rootfs Isolation & Rattle Bootstrap",
        goal="Bring up zero-Docker rust:1-bookworm rootfs with taskset/bazelrc guardrails and verify Rattle.",
        steps=(
            TrackStep(
                id="p0-doctor",
                title="Host hardware, userland, and isolation readiness check",
                phase="phase0",
                status="ready",
                summary="Verify x86_64 AVX2/AVX-512, RAM/disk, unshare/taskset/chroot, and pinned digests.",
                command="python3 labs/verified-kernels/lab.py doctor",
            ),
            TrackStep(
                id="p0-bootstrap",
                title="Fetch and verify pinned rust:1-bookworm OCI rootfs",
                phase="phase0",
                status="ready",
                summary="Download SHA-256 verified OCI layers into .local/rootfs without a Docker daemon.",
                command="python3 labs/verified-kernels/bootstrap.py",
                artifacts=("image.lock.json", ".local/rootfs/.vk-lab-ready", ".local/bazelrc"),
            ),
            TrackStep(
                id="p0-smoke",
                title="Run unshare + taskset + .local/bazelrc smoke inside rootfs",
                phase="phase0",
                status="ready",
                summary="Verify glibc 2.36, Bash 5.2, coreutils 9.1, gcc 12, rustc, CPU affinity, and bazelrc.",
                command="labs/verified-kernels/env.sh",
            ),
            TrackStep(
                id="p0-rattle",
                title="Bootstrap Rattle compiler and smoke-test native x86-64 binary",
                phase="phase0",
                status="ready",
                summary="Run 5-stage self-hosting bootstrap and verify `rattle` compiles and executes `cat`.",
                command="make -C labs/verified-kernels smoke-cat-direct",
                artifacts=("~/xwork/rattle/src/rattle/build/rattle",),
            ),
        ),
    ),
    Track(
        id="phase1-bounds",
        title="Phase 1: Bounds-Check Elimination & Varint/RLE Kernels",
        goal="Compile and run contract-annotated Rattle kernels and audit trust boundaries.",
        steps=(
            TrackStep(
                id="p1-bounds-sum",
                title="Compile & run #[never_panics] bounds_sum Rattle kernel",
                phase="phase1",
                status="ready",
                summary="Verify contract-annotated slice indexing and deterministic checksum via native `rattle`.",
                command="python3 labs/verified-kernels/lab.py run-examples --only bounds-sum",
                artifacts=("01-bounds-and-contracts/bounds_sum/src/main.rt",),
            ),
            TrackStep(
                id="p1-varint-codec",
                title="Compile & run LEB128 Varint encoder/decoder in Rattle",
                phase="phase1",
                status="ready",
                summary="Verify 7 round-trip vectors (0..u64::MAX) and truncated-input error handling.",
                command="python3 labs/verified-kernels/lab.py run-examples --only varint-codec",
                artifacts=("01-bounds-and-contracts/varint_codec/src/main.rt",),
            ),
        ),
    ),
    Track(
        id="phase2-walkv",
        title="Phase 2: TinyKV WAL-KV & HashMap Head-to-Head (Rattle vs C++20)",
        goal="Bridge TinyKV WAL/Compaction & LinearMap HashMap to Rattle -O3 and benchmark against C++20.",
        steps=(
            TrackStep(
                id="p2-wal-frame",
                title="TinyKV CRC32C WAL codec, MVCC snapshot, and Compaction in Rattle vs C++20",
                phase="phase2",
                status="ready",
                summary="Verify RFC 3720 CRC32C, torn-tail healing, compact_preserves_lookup, and -O3 throughput.",
                command="python3 labs/verified-kernels/lab.py run-examples --only tinykv-walkv",
                artifacts=(
                    "02-verified-walkv-core/rattle/src/main.rt",
                    "02-verified-walkv-core/cpp/walkv_bench.cc",
                ),
            ),
            TrackStep(
                id="p2-hashmap",
                title="Open-addressing LinearMap (Mix + tombstones) in Rattle vs C++20",
                phase="phase2",
                status="ready",
                summary="Verify bounds-eliminated slot probing, 3.28M lookups, churn, and -O3 throughput.",
                command="python3 labs/verified-kernels/lab.py run-examples --only hashmap-linear",
                artifacts=(
                    "03-verified-hashmap/rattle/src/main.rt",
                    "03-verified-hashmap/cpp/hashmap_bench.cc",
                ),
            ),
            TrackStep(
                id="p2-cache",
                title="SIEVE & S3-FIFO cache replacement (flat slot pools) in Rattle vs C++20",
                phase="phase2",
                status="ready",
                summary="Verify SIEVE hand termination, S3-FIFO promotions/ghost hits, and 2M-op parity.",
                command="python3 labs/verified-kernels/lab.py run-examples --only cache-sieve-s3fifo",
                artifacts=(
                    "04-verified-cache/rattle/src/main.rt",
                    "04-verified-cache/cpp/cache_bench.cc",
                ),
            ),
            TrackStep(
                id="p2-concurrency",
                title="Lock-free Chase-Lev Deque & Atomic Exact Limit Counter (4 threads)",
                phase="phase2",
                status="ready",
                summary="Verify Exactly-Once task stealing (200k tasks) and exact limit conservation (100k cap).",
                command="python3 labs/verified-kernels/lab.py run-examples --only concurrency-lockfree",
                artifacts=(
                    "05-verified-concurrency/rattle/src/main.rt",
                    "05-verified-concurrency/cpp/concurrency_bench.cc",
                ),
            ),
            TrackStep(
                id="p2-bench-compare",
                title="Run pinned-CPU head-to-head benchmark (Rattle dev / -O3 vs C++20 -O3)",
                phase="phase2",
                status="ready",
                summary="Assert bit-exact checksum parity across all 4 kernels and emit bench-report-v1.1.",
                command="make -C labs/verified-kernels bench-compare",
                artifacts=(".local/bench/verified-kernels-compare.json",),
            ),
        ),
    ),
    Track(
        id="phase3-ffi",
        title="Phase 3: C++20 FFI Trust Boundary, Axiom Audit & Spec Loophole Gallery",
        goal='Expose where formal proofs stop at `extern "C"` boundaries and weak contracts.',
        steps=(
            TrackStep(
                id="p3-audit",
                title="Audit .verdict.axioms and .rt Spec Loopholes",
                phase="phase3",
                status="ready",
                summary="Static gate rejecting `requires/ensures { true }` tautologies and unreviewed FFI axioms.",
                command="python3 labs/verified-kernels/lab.py audit --source labs/verified-kernels/01-bounds-and-contracts/spec_loophole_demo/src/lib.rt --fail-on-warning",
                artifacts=("01-bounds-and-contracts/spec_loophole_demo/src/lib.rt",),
            ),
            TrackStep(
                id="p3-gallery",
                title="C++20 FFI harness & intentional failure gallery",
                phase="phase3",
                status="planned",
                summary="Demonstrate unchecked C callers violating Rattle preconditions and measure x86-model throughput.",
                command="python3 labs/verified-kernels/lab.py tracks --track phase3-ffi",
                artifacts=("03-ffi-and-pitfalls/",),
            ),
        ),
    ),
)


def _import_bench_report():
    if not LIBS_DIR.is_dir():
        raise SystemExit(
            "labs/libs not visible from this environment; run `python3 labs/verified-kernels/lab.py` on the host."
        )
    if str(LIBS_DIR) not in sys.path:
        sys.path.insert(0, str(LIBS_DIR))
    import bench_report  # type: ignore[import-not-found]

    return bench_report


def select_tracks(track_id: str | None = None) -> list[Track]:
    if not track_id:
        return list(TRACKS)
    matched = [t for t in TRACKS if t.id == track_id]
    if not matched:
        valid = ", ".join(t.id for t in TRACKS)
        raise SystemExit(f"Unknown track {track_id!r}; choose from: {valid}")
    return matched


def format_tracks(tracks: list[Track]) -> str:
    lines = ["=== labs/verified-kernels tracks ==="]
    for track in tracks:
        lines.append("")
        lines.append(f"[{track.id}] {track.title}")
        lines.append(f"  Goal: {track.goal}")
        for step in track.steps:
            lines.append(f"  - ({step.status}) {step.id}: {step.title}")
            lines.append(f"      {step.summary}")
            lines.append(f"      cmd: {step.command}")
    return "\n".join(lines)


def build_rattle_command(
    rattle_bin: Path,
    stdlib_dir: Path,
    *,
    crate_name: str,
    source_path: Path,
    output_path: Path,
    optimize_o3: bool = False,
) -> list[str]:
    """Construct an offline `rattle build --unproved` command using the bootstrapped stdlib chain."""
    cmd = [str(rattle_bin), "build", "--unproved"]
    if optimize_o3:
        cmd += ["-O3", "--whole-program", "--no-debug-assertions", crate_name]
    cmd += [
        "--crate-name",
        crate_name,
        "--output",
        str(output_path),
        "--library-crates",
        "core,os,access,heap,global,alloc,std",
        f"core={stdlib_dir / 'core/src/lib.rt'}",
        f"os={stdlib_dir / 'os/src/lib.rt'},core",
        f"access={stdlib_dir / 'access/src/lib.rt'},core,os",
        f"heap={stdlib_dir / 'heap/src/lib.rt'},core,os,access",
        f"global={stdlib_dir / 'global/src/lib.rt'},core,os,access,heap",
        f"alloc={stdlib_dir / 'alloc/src/lib.rt'},core,os,access,heap,global",
        f"std={stdlib_dir / 'std/src/lib.rt'},core,os,access,heap,global,alloc",
        f"{crate_name}={source_path},core,std",
    ]
    return cmd


def parse_kernel_metrics(stdout: str, pattern: str) -> tuple[int, float, float]:
    """Extract `(checksum, elapsed_ms, throughput)` from a kernel benchmark's stdout."""
    match = re.search(pattern, stdout)
    if not match:
        raise ValueError(f"Could not match {pattern!r} in output:\n{stdout}")
    return int(match.group(1)), float(match.group(2)), float(match.group(3))


def run_examples(*, only: str | None = None, as_json: bool = False) -> int:
    """Compile, execute, and contract-audit the lab's `.rt` examples with `rattle`."""
    rattle_bin = doctor_mod.resolve_rattle_binary(LAB_ROOT)
    stdlib_dir = doctor_mod.resolve_rattle_stdlib(LAB_ROOT)
    if rattle_bin is None or stdlib_dir is None:
        raise SystemExit(
            "Rattle compiler or stdlib not found (checked PATH, RATTLE_HOME, ~/xwork/rattle, and .local/rattle)."
        )

    selected = list(RATTLE_EXAMPLES)
    if only:
        selected = [ex for ex in RATTLE_EXAMPLES if ex.name == only]
        if not selected:
            valid = ", ".join(ex.name for ex in RATTLE_EXAMPLES)
            raise SystemExit(f"Unknown example {only!r}; choose from: {valid}")

    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="vk-rattle-") as tmpdir:
        tmp = Path(tmpdir)
        for ex in selected:
            src_path = LAB_ROOT / ex.source_rel
            audit_summary = axioms_audit.audit_inputs(
                contract_source=src_path.read_text(encoding="utf-8")
            )
            if audit_summary.trust_boundary_clean != ex.expect_audit_clean:
                raise SystemExit(
                    f"Audit mismatch for {ex.name}: clean={audit_summary.trust_boundary_clean}"
                )

            bin_path = tmp / ex.crate_name
            cmd = build_rattle_command(
                rattle_bin,
                stdlib_dir,
                crate_name=ex.crate_name,
                source_path=src_path,
                output_path=bin_path,
            )
            t0 = time.perf_counter()
            build_proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            compile_s = round(time.perf_counter() - t0, 4)
            if build_proc.returncode != 0:
                raise SystemExit(
                    f"Failed compiling {ex.name}:\n{build_proc.stdout}\n{build_proc.stderr}"
                )

            t1 = time.perf_counter()
            run_proc = subprocess.run([str(bin_path)], capture_output=True, text=True, check=False)
            run_s = round(time.perf_counter() - t1, 4)
            if run_proc.returncode != 0:
                raise SystemExit(
                    f"Failed running {ex.name} (rc={run_proc.returncode}):\n"
                    f"{run_proc.stdout}\n{run_proc.stderr}"
                )

            for needle in ex.expected_stdout_contains:
                if needle not in run_proc.stdout:
                    raise SystemExit(
                        f"Expected {needle!r} in stdout of {ex.name}, got:\n{run_proc.stdout}"
                    )

            results.append(
                {
                    "name": ex.name,
                    "source": ex.source_rel,
                    "compile_s": compile_s,
                    "run_s": run_s,
                    "binary_bytes": bin_path.stat().st_size,
                    "audit_clean": audit_summary.trust_boundary_clean,
                    "stdout": run_proc.stdout.strip(),
                    "status": "PASS",
                }
            )

    loophole_path = LAB_ROOT / LOOPHOLE_DEMO_REL
    if only is None and loophole_path.is_file():
        loophole_audit = axioms_audit.audit_inputs(
            contract_source=loophole_path.read_text(encoding="utf-8")
        )
        if loophole_audit.trust_boundary_clean:
            raise SystemExit("Expected spec_loophole_demo to trigger audit warnings.")
        results.append(
            {
                "name": "spec-loophole-audit",
                "source": LOOPHOLE_DEMO_REL,
                "audit_clean": False,
                "warnings": loophole_audit.counts["contract_warnings"],
                "infos": loophole_audit.counts["contract_infos"],
                "status": "PASS (expected warning caught)",
            }
        )

    if as_json:
        print(json.dumps({"rattle_bin": str(rattle_bin), "results": results}, indent=2))
    else:
        print(f"=== Rattle examples ({rattle_bin}) ===")
        for item in results:
            if "compile_s" in item:
                print(
                    f"[PASS] {item['name']}: compile={item['compile_s']}s, "
                    f"run={item['run_s']}s, size={item['binary_bytes']}B, "
                    f"audit_clean={item['audit_clean']}"
                )
                for line in str(item["stdout"]).splitlines():
                    print(f"       > {line}")
            else:
                print(
                    f"[PASS] {item['name']}: caught warnings={item['warnings']}, "
                    f"ffi_infos={item['infos']}"
                )
    return 0


def _run_pinned(
    cmd: list[str], *, cpus: int = 1, env_overrides: dict[str, str] | None = None
) -> str:
    cpu_mask = "0" if cpus <= 1 else f"0-{cpus - 1}"
    full_cmd = ["taskset", "-c", cpu_mask, *cmd] if shutil.which("taskset") else cmd
    env = None
    if env_overrides:
        import os

        env = os.environ.copy()
        env.update(env_overrides)
    proc = subprocess.run(full_cmd, capture_output=True, text=True, check=False, env=env)
    if proc.returncode != 0:
        raise SystemExit(
            f"Benchmark command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"{proc.stdout}\n{proc.stderr}"
        )
    return proc.stdout


def run_bench_compare(
    *,
    repeats: int = 3,
    out_path: Path | None = None,
    only: str | None = None,
) -> Path:
    """Compare Rattle dev, Rattle -O3 --whole-program, and C++20 g++ -O3 on tinykv & hashmap."""
    rattle_bin = doctor_mod.resolve_rattle_binary(LAB_ROOT)
    stdlib_dir = doctor_mod.resolve_rattle_stdlib(LAB_ROOT)
    if rattle_bin is None or stdlib_dir is None:
        raise SystemExit("Rattle compiler or stdlib not found.")

    kernels = list(BENCH_KERNELS)
    if only:
        kernels = [k for k in BENCH_KERNELS if k.id == only]
        if not kernels:
            valid = ", ".join(k.id for k in BENCH_KERNELS)
            raise SystemExit(f"Unknown kernel {only!r}; choose from: {valid}")

    br = _import_bench_report()
    sections = []
    t_total_0 = time.perf_counter()

    work_dir = LOCAL_DIR / "tmp" / "bench-compare"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        for kernel in kernels:
            rattle_src = LAB_ROOT / kernel.rattle_src_rel
            cpp_src = LAB_ROOT / kernel.cpp_src_rel
            if not rattle_src.is_file() or not cpp_src.is_file():
                raise SystemExit(f"Missing source files for {kernel.id}")
            rows = []
            checksums: dict[str, int] = {}

            for variant, optimize_o3 in (("rattle-dev", False), ("rattle-O3", True)):
                bin_path = work_dir / f"{kernel.crate_name}_{variant}"
                build_cmd = build_rattle_command(
                    rattle_bin,
                    stdlib_dir,
                    crate_name=kernel.crate_name,
                    source_path=rattle_src,
                    output_path=bin_path,
                    optimize_o3=optimize_o3,
                )
                t0 = time.perf_counter()
                bproc = subprocess.run(build_cmd, capture_output=True, text=True, check=False)
                compile_s = round(time.perf_counter() - t0, 4)
                if bproc.returncode != 0:
                    raise SystemExit(
                        f"Failed compiling {kernel.id}/{variant}:\n{bproc.stdout}\n{bproc.stderr}"
                    )

                ms_samples: list[float] = []
                tput_samples: list[float] = []
                for _ in range(repeats):
                    out = _run_pinned([str(bin_path)], cpus=kernel.cpus)
                    csum, ms, tput = parse_kernel_metrics(out, kernel.metric_line_re)
                    checksums.setdefault(variant, csum)
                    if checksums[variant] != csum:
                        raise SystemExit(f"Non-deterministic checksum in {kernel.id}/{variant}")
                    ms_samples.append(ms)
                    tput_samples.append(tput)

                ms_sorted = sorted(ms_samples)
                tput_sorted = sorted(tput_samples)
                rows.append(
                    br.make_row(
                        variant,
                        {
                            "elapsed_ms": round(ms_sorted[len(ms_sorted) // 2], 3),
                            "min_ms": round(ms_sorted[0], 3),
                            "max_ms": round(ms_sorted[-1], 3),
                            "throughput": round(tput_sorted[len(tput_sorted) // 2], 2),
                            "throughput_unit": kernel.throughput_unit,
                            "compile_s": compile_s,
                            "binary_kib": round(bin_path.stat().st_size / 1024.0, 1),
                            "checksum": str(checksums[variant]),
                        },
                    )
                )

            # C++20 GCC 12.2 -O3 inside OCI rootfs (env.sh)
            cpp_bin_rel = f".local/tmp/bench-compare/{kernel.crate_name}_cpp20"
            cpp_bin = LAB_ROOT / cpp_bin_rel
            t0 = time.perf_counter()
            cproc = subprocess.run(
                [
                    str(LAB_ROOT / "env.sh"),
                    "--",
                    "g++",
                    "-O3",
                    "-std=c++20",
                    *kernel.cpp_extra_flags,
                    "-DNDEBUG",
                    "-o",
                    f"/lab/{cpp_bin_rel}",
                    f"/lab/{kernel.cpp_src_rel}",
                ],
                cwd=LAB_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            cpp_compile_s = round(time.perf_counter() - t0, 4)
            if cproc.returncode != 0:
                raise SystemExit(
                    f"Failed compiling C++20 {kernel.id}:\n{cproc.stdout}\n{cproc.stderr}"
                )

            cpp_ms: list[float] = []
            cpp_tput: list[float] = []
            for _ in range(repeats):
                out = _run_pinned(
                    [str(LAB_ROOT / "env.sh"), "--", f"/lab/{cpp_bin_rel}"],
                    cpus=kernel.cpus,
                    env_overrides={"VK_LAB_CPUS": str(kernel.cpus)},
                )
                csum, ms, tput = parse_kernel_metrics(out, kernel.metric_line_re)
                checksums.setdefault("cpp20-gcc12-O3", csum)
                if checksums["cpp20-gcc12-O3"] != csum:
                    raise SystemExit(f"Non-deterministic checksum in {kernel.id}/cpp20-gcc12-O3")
                cpp_ms.append(ms)
                cpp_tput.append(tput)

            if len(set(checksums.values())) != 1:
                raise SystemExit(
                    f"Checksum mismatch across implementations for {kernel.id}: {checksums}"
                )

            cpp_ms.sort()
            cpp_tput.sort()
            rows.append(
                br.make_row(
                    "cpp20-gcc12-O3",
                    {
                        "elapsed_ms": round(cpp_ms[len(cpp_ms) // 2], 3),
                        "min_ms": round(cpp_ms[0], 3),
                        "max_ms": round(cpp_ms[-1], 3),
                        "throughput": round(cpp_tput[len(cpp_tput) // 2], 2),
                        "throughput_unit": kernel.throughput_unit,
                        "compile_s": cpp_compile_s,
                        "binary_kib": round(cpp_bin.stat().st_size / 1024.0, 1),
                        "checksum": str(checksums["cpp20-gcc12-O3"]),
                    },
                )
            )
            sections.append(br.make_section(kernel.title, rows))
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    env = br.collect_env_info(LAB_ROOT)
    report = br.build_report(
        lab="verified-kernels",
        title="Verified Kernels — TinyKV, HashMap, Cache & Lock-Free Concurrency (Rattle vs C++20 -O3)",
        seed=0,
        env=env,
        suite="verified-kernels-compare",
        schema_version=br.SCHEMA_VERSION_V1_1,
        summary={
            "kernels": len(sections),
            "repeats": repeats,
            "checksum_parity": "bit-exact",
        },
        sections=sections,
        notes=[
            "Single-threaded kernels pinned to CPU 0; 4-thread concurrency kernel pinned to CPUs 0-3.",
            "All variants assert bit-exact output checksum parity; Rattle binaries run natively without glibc while C++20 uses GCC 12.2 -O3 inside env.sh.",
        ],
        run=br.make_run_info(
            command=f"python3 labs/verified-kernels/lab.py bench-compare --repeats {repeats}",
            tags=[
                "verified-kernels",
                "tinykv",
                "hashmap",
                "cache",
                "concurrency",
                "rattle-vs-cpp20",
            ],
            duration_s=round(time.perf_counter() - t_total_0, 3),
            status="ok",
        ),
        metric_specs={
            "elapsed_ms": br.make_metric_spec(
                direction="lower_is_better", unit="ms", warn_pct=15.0, fail_pct=35.0, kind="latency"
            ),
            "throughput": br.make_metric_spec(
                direction="higher_is_better",
                unit="ops",
                warn_pct=15.0,
                fail_pct=35.0,
                kind="throughput",
            ),
            "compile_s": br.make_metric_spec(
                direction="lower_is_better", unit="s", warn_pct=25.0, fail_pct=60.0, kind="latency"
            ),
        },
    )
    br.validate_report(report)
    target = (
        out_path if out_path is not None else LOCAL_DIR / "bench" / "verified-kernels-compare.json"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    br.write_report(target, report)
    br.append_ledger(LOCAL_DIR / "ledger.jsonl", target, report)

    for sec in sections:
        print(f"\n### {sec['heading']}")
        print(
            "| Variant | Median (ms) | Range (ms) | Throughput | Compile (s) | Binary (KiB) | Checksum |"
        )
        print("| --- | ---: | ---: | ---: | ---: | ---: | --- |")
        for row in sec["rows"]:
            m = row["metrics"]
            print(
                f"| {row['label']} | {m['elapsed_ms']:.3f} | "
                f"{m['min_ms']:.3f}–{m['max_ms']:.3f} | "
                f"{m['throughput']} {m['throughput_unit']} | "
                f"{m['compile_s']:.2f} | {m['binary_kib']:.1f} | `{m['checksum']}` |"
            )
    print(f"\nBENCH_REPORT={target}")
    return target


def diff_bench_reports(
    baseline_path: Path,
    candidate_path: Path,
    *,
    as_json: bool = False,
    fail_on_regression: bool = False,
) -> int:
    br = _import_bench_report()
    base_doc = json.loads(baseline_path.read_text(encoding="utf-8"))
    cand_doc = json.loads(candidate_path.read_text(encoding="utf-8"))
    diff_res = br.diff_reports(base_doc, cand_doc)
    if as_json:
        print(json.dumps(asdict(diff_res), indent=2))
    else:
        print(br.render_diff_markdown(diff_res))
    if fail_on_regression and diff_res.status == "REGRESS":
        return 1
    return 0


def run_export_bench(
    *,
    input_path: Path | None,
    demo_offline: bool,
    out_path: Path | None,
    ledger_path: Path | None = None,
) -> Path:
    argv: list[str] = []
    if input_path is not None:
        argv += ["--input", str(input_path)]
    elif demo_offline:
        argv.append("--demo-offline")
    else:
        raise SystemExit("Pass either --input <metrics.json> or --demo-offline.")
    target = (
        out_path if out_path is not None else LOCAL_DIR / "bench" / "verified-kernels-bench.json"
    )
    argv += ["--out", str(target)]
    rc = export_bench_mod.main(argv)
    if rc != 0:
        raise SystemExit(rc)

    br = _import_bench_report()
    rep = json.loads(target.read_text(encoding="utf-8"))
    ledger = ledger_path if ledger_path is not None else LOCAL_DIR / "ledger.jsonl"
    br.append_ledger(ledger, target, rep)
    return target


def run_smoke(*, dry_run: bool = False) -> int:
    cmd = [str(LAB_ROOT / "env.sh")]
    if dry_run:
        cmd.append("--dry-run")
    proc = subprocess.run(cmd, cwd=LAB_ROOT, check=False)
    return proc.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_doctor = subparsers.add_parser(
        "doctor", help="Inspect host, OCI rootfs, and Docker readiness"
    )
    p_doctor.add_argument("--json", action="store_true", help="Emit JSON output")
    p_doctor.add_argument(
        "--strict", action="store_true", help="Fail if any blocker or warning exists"
    )

    p_tracks = subparsers.add_parser("tracks", help="List structured Phase 0–3 experiment tracks")
    p_tracks.add_argument("--track", help="Filter to a single track id")
    p_tracks.add_argument("--json", action="store_true", help="Emit JSON output")

    p_audit = subparsers.add_parser("audit", help="Audit .verdict.axioms and .rt contracts")
    p_audit.add_argument("--axioms", type=Path, help="Path to .verdict.axioms file")
    p_audit.add_argument("--source", type=Path, help="Path to .rt Rattle source file")
    p_audit.add_argument("--json", action="store_true", help="Emit JSON output")
    p_audit.add_argument(
        "--fail-on-warning", action="store_true", help="Exit 1 on FFI/loophole warning"
    )

    p_examples = subparsers.add_parser(
        "run-examples", help="Compile, run, and audit Phase 1–2 `.rt` examples with `rattle`"
    )
    p_examples.add_argument("--only", help="Run a single example by name")
    p_examples.add_argument("--json", action="store_true", help="Emit JSON summary")

    p_compare = subparsers.add_parser(
        "bench-compare",
        help="Benchmark Rattle dev / -O3 vs C++20 -O3 on TinyKV, HashMap, Cache & Concurrency",
    )
    p_compare.add_argument("--repeats", type=int, default=3, help="Measured repeats per variant")
    p_compare.add_argument(
        "--only",
        help="Run only one kernel (tinykv-walkv | hashmap-linear | cache-sieve-s3fifo | concurrency-lockfree)",
    )
    p_compare.add_argument("--out", type=Path, help="Output bench-report-v1.1 JSON path")

    p_export = subparsers.add_parser(
        "export-bench", help="Emit bench-report-v1.1 JSON and update ledger"
    )
    p_export.add_argument("--input", type=Path, help="JSON list of stage measurements")
    p_export.add_argument(
        "--demo-offline", action="store_true", help="Emit deterministic offline smoke"
    )
    p_export.add_argument("--out", type=Path, help="Output JSON report path")

    p_diff = subparsers.add_parser("diff", help="Diff two bench-report-v1.1 JSON reports")
    p_diff.add_argument("baseline", type=Path, help="Baseline bench-report JSON")
    p_diff.add_argument("candidate", type=Path, help="Candidate bench-report JSON")
    p_diff.add_argument("--json", action="store_true", help="Emit structured JSON diff")
    p_diff.add_argument(
        "--fail-on-regression", action="store_true", help="Exit 1 if status == REGRESS"
    )

    p_smoke = subparsers.add_parser("smoke", help="Run ./env.sh toolchain smoke inside OCI rootfs")
    p_smoke.add_argument(
        "--dry-run", action="store_true", help="Print resolved env.sh config without unshare"
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "doctor":
        doc_args: list[str] = []
        if args.json:
            doc_args.append("--json")
        if args.strict:
            doc_args.append("--strict")
        return doctor_mod.main(doc_args)

    if args.command == "tracks":
        tracks = select_tracks(args.track)
        if args.json:
            print(json.dumps([asdict(t) for t in tracks], indent=2, ensure_ascii=False))
        else:
            print(format_tracks(tracks))
        return 0

    if args.command == "audit":
        audit_args: list[str] = []
        if args.axioms is not None:
            audit_args += ["--axioms", str(args.axioms)]
        if args.source is not None:
            audit_args += ["--source", str(args.source)]
        if args.json:
            audit_args.append("--json")
        if args.fail_on_warning:
            audit_args.append("--fail-on-warning")
        return axioms_audit.main(audit_args)

    if args.command == "run-examples":
        return run_examples(only=args.only, as_json=args.json)

    if args.command == "bench-compare":
        run_bench_compare(repeats=max(1, args.repeats), out_path=args.out, only=args.only)
        return 0

    if args.command == "export-bench":
        target = run_export_bench(
            input_path=args.input,
            demo_offline=args.demo_offline,
            out_path=args.out,
        )
        print(f"BENCH_REPORT={target}")
        return 0

    if args.command == "diff":
        return diff_bench_reports(
            args.baseline,
            args.candidate,
            as_json=args.json,
            fail_on_regression=args.fail_on_regression,
        )

    if args.command == "smoke":
        return run_smoke(dry_run=args.dry_run)

    parser.error(f"Unhandled command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
