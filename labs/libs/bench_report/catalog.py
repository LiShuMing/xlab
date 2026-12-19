"""Longitudinal run ledger and cross-lab bench-report discovery helpers."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .envelope import validate_report


def append_ledger(
    ledger_path: Path,
    report_path: Path,
    report: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate report and append a single-line JSONL summary entry to ledger_path."""
    validate_report(report)
    env = report["env"]
    run = report.get("run") if isinstance(report.get("run"), Mapping) else {}
    entry: dict[str, Any] = {
        "generated_at": report.get("generated_at", ""),
        "lab": report["lab"],
        "suite": report.get("suite", ""),
        "title": report["title"],
        "git_sha": env["git_sha"],
        "git_dirty": run.get("git_dirty"),
        "host_fingerprint": env.get("host_fingerprint", ""),
        "run_id": run.get("run_id", ""),
        "report_path": str(report_path),
        "summary": dict(report["summary"]),
    }
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n"
    with ledger_path.open("a", encoding="utf-8") as handle:
        handle.write(line)
    return entry


def load_ledger(ledger_path: Path) -> list[dict[str, Any]]:
    """Read all JSONL entries from a run ledger (returns empty list if missing)."""
    if not ledger_path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for raw_line in ledger_path.read_text(encoding="utf-8").splitlines():
        text = raw_line.strip()
        if text:
            entries.append(json.loads(text))
    return entries


def discover_bench_reports(root: Path) -> list[Path]:
    """Discover bench-report*.json files beneath root (including .local/runs/)."""
    if not root.exists():
        return []
    if root.is_file():
        return [root]
    found: list[Path] = []
    for candidate in sorted(root.rglob("bench-report*.json")):
        if not candidate.is_file():
            continue
        if any(
            part in {".venv", "node_modules", ".git", "target", "rootfs"}
            for part in candidate.parts
        ):
            continue
        found.append(candidate)
    return found
