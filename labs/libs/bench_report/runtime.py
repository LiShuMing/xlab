"""Pure-stdlib runtime helpers shared across xlab benchmark scripts."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import random
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

LIBS_ROOT: Path = Path(__file__).resolve().parent.parent
REPORT_UI_JS_PATH: Path = LIBS_ROOT / "report_ui" / "report.js"
CST_TZ: timezone = timezone(timedelta(hours=8))

_TRACKED_SIMD_FLAGS: tuple[str, ...] = (
    "sse4_2",
    "avx",
    "avx2",
    "fma",
    "avx512f",
    "avx512dq",
    "avx512bw",
    "avx512vl",
    "asimd",
    "neon",
    "sve",
)


def sha256_file(path: Path) -> str:
    """Return the lowercase SHA-256 hex digest of a file using streaming reads."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def iso_now(tz: timezone = CST_TZ) -> str:
    """Return an ISO-8601 timestamp string in the given timezone."""
    return datetime.now(tz).isoformat()


def stamp_now(tz: timezone = CST_TZ) -> str:
    """Return a filesystem-safe timestamp directory name."""
    return datetime.now(tz).strftime("%Y%m%d-%H%M%S-%f")


def run_text_command(
    command: Sequence[str],
    cwd: Path | None = None,
    *,
    timeout: float = 20.0,
) -> str | None:
    """Run a command with an explicit timeout and return stripped stdout on rc == 0."""
    result = subprocess.run(
        list(command),
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def run_checked_command(
    command: Sequence[str],
    cwd: Path | None = None,
    *,
    timeout: float = 60.0,
) -> subprocess.CompletedProcess[str]:
    """Run a command with explicit check=True and timeout, capturing text output."""
    return subprocess.run(
        list(command),
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
    )


def run_logged_command(
    command: Sequence[str],
    log_path: Path,
    *,
    cwd: Path,
    timeout: float,
) -> None:
    """Run a command with explicit check=True and timeout, writing stdout+stderr to log_path."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8") as handle:
        subprocess.run(
            list(command),
            cwd=cwd,
            stdout=handle,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=True,
        )


def write_json_atomic(
    path: Path,
    value: Any,
    *,
    indent: int = 2,
    allow_nan: bool = False,
) -> Path:
    """Serialize value to UTF-8 JSON with trailing newline and atomically replace path."""
    serialized = json.dumps(value, ensure_ascii=False, indent=indent, allow_nan=allow_nan) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
    except BaseException:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise
    return path


def seed_random(seed: int, *, set_global: bool = False) -> random.Random:
    """Validate an integer seed and return an isolated deterministic PRNG."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError(f"seed must be an integer, got {type(seed).__name__}")
    if set_global:
        random.seed(seed)
    return random.Random(seed)


def detect_cpu_model() -> str:
    """Return a concise non-empty CPU description using stdlib/OS probes only."""
    proc_cpuinfo = Path("/proc/cpuinfo")
    if proc_cpuinfo.is_file():
        for line in proc_cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("model name"):
                _, _, value = line.partition(":")
                model = value.strip()
                if model:
                    return model
    if platform.system() == "Darwin":
        try:
            brand = run_text_command(["sysctl", "-n", "machdep.cpu.brand_string"], timeout=5.0)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            brand = None
        if brand:
            return brand
    processor = platform.processor().strip() or platform.machine().strip() or "unknown"
    cores = os.cpu_count()
    return f"{processor} ({cores} cores)" if cores else processor


def detect_simd_flags() -> str:
    """Detect key SIMD instruction sets from /proc/cpuinfo when on Linux."""
    proc_cpuinfo = Path("/proc/cpuinfo")
    if not proc_cpuinfo.is_file():
        return ""
    for line in proc_cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("flags") or line.startswith("Features"):
            _, _, value = line.partition(":")
            present = set(value.strip().split())
            matched = [flag for flag in _TRACKED_SIMD_FLAGS if flag in present]
            return ",".join(matched)
    return ""


def detect_ram_gib() -> float | None:
    """Return approximate total physical RAM in GiB using stdlib/OS probes only."""
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MemTotal:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    return round(int(parts[1]) / (1024 * 1024), 1)
    if platform.system() == "Darwin":
        try:
            raw = run_text_command(["sysctl", "-n", "hw.memsize"], timeout=5.0)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            raw = None
        if raw and raw.isdigit():
            return round(int(raw) / (1024**3), 1)
    return None


def detect_git_branch(cwd: Path | None = None) -> str | None:
    """Return the active Git branch name (or None outside Git / detached HEAD)."""
    try:
        branch = run_text_command(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd, timeout=5.0
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return branch or None


def detect_git_dirty(cwd: Path | None = None) -> bool | None:
    """Return True if the Git worktree has uncommitted tracked modifications."""
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=5.0,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return bool(proc.stdout.strip())


def compute_host_fingerprint(env: Mapping[str, Any]) -> str:
    """Compute a deterministic 12-hex-char hardware profile fingerprint."""
    parts = [
        str(env.get("arch") or platform.machine() or ""),
        str(env.get("cpu") or ""),
        str(env.get("cpu_cores_logical") or ""),
        str(env.get("simd_flags") or ""),
        str(env.get("gpu") or ""),
        str(env.get("os") or "").split(" ", 1)[0],
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return digest[:12]


def sanitize_os_release(release: str) -> str:
    """Strip vendor/distro kernel localversion suffixes (e.g. '4.19.91-011.vendor' -> '4.19.91')."""
    cleaned = release.strip()
    if "-" in cleaned:
        prefix, _, _ = cleaned.partition("-")
        if prefix and any(ch.isdigit() for ch in prefix):
            return prefix
    return cleaned


def collect_env_info(
    cwd: Path | None = None,
    *,
    cpu_model: str | None = None,
    git_sha: str | None = None,
    include_hardware_profile: bool = True,
    gpu: str | None = None,
    compiler: str | None = None,
) -> dict[str, Any]:
    """Collect the bench-report-v1 env object (required os/cpu/git_sha + optional fingerprint)."""
    os_parts = [
        part for part in (platform.system(), sanitize_os_release(platform.release())) if part
    ]
    machine = platform.machine().strip()
    os_label = " ".join(os_parts) if os_parts else "unknown"
    if machine:
        os_label = f"{os_label} ({machine})"

    resolved_cpu = (cpu_model or "").strip() or detect_cpu_model()

    resolved_sha = (git_sha or "").strip()
    if not resolved_sha:
        try:
            resolved_sha = (
                run_text_command(["git", "rev-parse", "HEAD"], cwd=cwd, timeout=5.0) or ""
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            resolved_sha = ""
    if not resolved_sha:
        resolved_sha = "unknown"

    env: dict[str, Any] = {
        "os": os_label,
        "cpu": resolved_cpu,
        "git_sha": resolved_sha,
    }
    if include_hardware_profile:
        if machine:
            env["arch"] = machine
        cores = os.cpu_count()
        if cores:
            env["cpu_cores_logical"] = cores
        ram_gib = detect_ram_gib()
        if ram_gib is not None:
            env["ram_gib"] = ram_gib
        simd = detect_simd_flags()
        if simd:
            env["simd_flags"] = simd
        libc_name, libc_ver = platform.libc_ver()
        if libc_name and libc_ver:
            env["glibc"] = f"{libc_name}-{libc_ver}"
        env["runtime"] = f"python-{platform.python_version()}"
        if gpu is not None:
            env["gpu"] = gpu
        if compiler is not None:
            env["compiler"] = compiler
        env["host_fingerprint"] = compute_host_fingerprint(env)
    return env


def load_report_ui_js() -> str:
    """Load the single-source-of-truth offline report explorer JS."""
    return REPORT_UI_JS_PATH.read_text(encoding="utf-8")
