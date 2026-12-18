"""Pure-stdlib runtime helpers shared across xlab benchmark scripts."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import random
import subprocess
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

LIBS_ROOT: Path = Path(__file__).resolve().parent.parent
REPORT_UI_JS_PATH: Path = LIBS_ROOT / "report_ui" / "report.js"
CST_TZ: timezone = timezone(timedelta(hours=8))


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
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(serialized, encoding="utf-8")
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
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


def collect_env_info(
    cwd: Path | None = None,
    *,
    cpu_model: str | None = None,
    git_sha: str | None = None,
) -> dict[str, str]:
    """Collect the required bench-report-v1 env object (os, cpu, git_sha)."""
    os_parts = [part for part in (platform.system(), platform.release()) if part]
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

    return {
        "os": os_label,
        "cpu": resolved_cpu,
        "git_sha": resolved_sha,
    }


def load_report_ui_js() -> str:
    """Load the single-source-of-truth offline report explorer JS."""
    return REPORT_UI_JS_PATH.read_text(encoding="utf-8")
