"""Privacy-preserving export of Cygnus catalog governance metadata to CSV.

Only strictly allowlisted governance status fields are exported so private
notes, file paths, and review prose are never copied into LLM-visible files.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Strict allowlist: governance status fields only. Never include free-text notes
# (tracking_note, next_step, coverage) or repository-internal paths (entry, review).
GOVERNANCE_ALLOWLIST: tuple[str, ...] = (
    "id",
    "kind",
    "topic",
    "status",
    "source_review",
    "technical_verification",
    "rights_review",
    "as_of",
    "last_source_check",
)

SYNTHETIC_ITEMS: tuple[dict[str, Any], ...] = (
    {
        "id": "demo-duckdb-internals",
        "kind": "book",
        "topic": "db-kernel",
        "status": "needs-review",
        "source_review": "recorded",
        "technical_verification": "not-performed",
        "rights_review": "needs-review",
        "as_of": "2026-11-15",
        "last_source_check": None,
    },
    {
        "id": "demo-iceberg-v4-amt",
        "kind": "research",
        "topic": "lakehouse-ivm",
        "status": "in-progress",
        "source_review": "recorded",
        "technical_verification": "partial",
        "rights_review": "recorded",
        "as_of": "2026-10-15",
        "last_source_check": "2026-10-15",
    },
    {
        "id": "demo-datus-agent-runtime",
        "kind": "research",
        "topic": "agent-runtime",
        "status": "in-progress",
        "source_review": "recorded",
        "technical_verification": "verified",
        "rights_review": "recorded",
        "as_of": "2026-12-13",
        "last_source_check": "2026-12-13",
    },
    {
        "id": "demo-kv-cache-paging",
        "kind": "notes",
        "topic": "ai-infra",
        "status": "needs-review",
        "source_review": "recorded",
        "technical_verification": "not-performed",
        "rights_review": "needs-review",
        "as_of": "2026-11-07",
        "last_source_check": None,
    },
    {
        "id": "demo-clickhouse-adaptive-agg",
        "kind": "research",
        "topic": "db-kernel",
        "status": "needs-review",
        "source_review": "recorded",
        "technical_verification": "not-performed",
        "rights_review": "recorded",
        "as_of": "2026-12-12",
        "last_source_check": "2026-12-12",
    },
)


@dataclass(frozen=True)
class ExportResult:
    """Outputs produced by a sanitized governance metadata export."""

    source_mode: str
    csv_path: Path
    workspace_csv_path: Path
    summary_path: Path
    row_count: int
    unverified_count: int
    summary: dict[str, Any]


def sanitize_item(raw: dict[str, Any]) -> dict[str, str]:
    """Project one catalog record onto the governance allowlist."""
    row: dict[str, str] = {}
    for field in GOVERNANCE_ALLOWLIST:
        value = raw.get(field)
        if value is None:
            row[field] = ""
        else:
            row[field] = " ".join(str(value).split())
    return row


def load_catalog_items(cygnus_repo: Path) -> list[dict[str, Any]]:
    """Read catalog/collections.json from a local Cygnus checkout."""
    catalog_path = cygnus_repo.resolve() / "catalog" / "collections.json"
    if not catalog_path.is_file():
        raise FileNotFoundError(f"Cygnus catalog not found at {catalog_path}")
    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    items = payload.get("items")
    if not isinstance(items, list):
        raise ValueError(f"Expected a list in {catalog_path}: items")
    return [item for item in items if isinstance(item, dict)]


def build_summary(rows: list[dict[str, str]], source_mode: str) -> dict[str, Any]:
    """Compute aggregate governance counts for quick verification."""
    total = len(rows)
    by_kind = dict(sorted(Counter(r["kind"] or "unknown" for r in rows).items()))
    by_topic = dict(sorted(Counter(r["topic"] or "unknown" for r in rows).items()))
    by_status = dict(sorted(Counter(r["status"] or "unknown" for r in rows).items()))
    by_verification = dict(
        sorted(Counter(r["technical_verification"] or "unknown" for r in rows).items())
    )
    unverified = sum(1 for r in rows if r["technical_verification"] == "not-performed")
    return {
        "source_mode": source_mode,
        "allowlisted_columns": list(GOVERNANCE_ALLOWLIST),
        "total_items": total,
        "unverified_items": unverified,
        "unverified_ratio": round(unverified / total, 4) if total else 0.0,
        "by_kind": by_kind,
        "by_topic": by_topic,
        "by_status": by_status,
        "by_technical_verification": by_verification,
    }


def export_governance_csv(
    *,
    local_dir: Path,
    cygnus_repo: Path | None = None,
    synthetic: bool = False,
) -> ExportResult:
    """Export sanitized governance metadata CSV into .local/data and .local/workspace."""
    if synthetic:
        raw_items = list(SYNTHETIC_ITEMS)
        source_mode = "synthetic"
    else:
        if cygnus_repo is None:
            raise ValueError("cygnus_repo is required unless synthetic=True")
        raw_items = load_catalog_items(cygnus_repo)
        source_mode = "cygnus_catalog"

    rows = [sanitize_item(item) for item in raw_items]
    resolved_local = local_dir.resolve()
    data_dir = resolved_local / "data"
    workspace_dir = resolved_local / "workspace"
    data_dir.mkdir(parents=True, exist_ok=True)
    workspace_dir.mkdir(parents=True, exist_ok=True)

    csv_path = data_dir / "cygnus_catalog.csv"
    workspace_csv_path = workspace_dir / "cygnus_catalog.csv"
    summary_path = data_dir / "cygnus_catalog.summary.json"

    for target in (csv_path, workspace_csv_path):
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=GOVERNANCE_ALLOWLIST)
            writer.writeheader()
            writer.writerows(rows)

    summary = build_summary(rows, source_mode)
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return ExportResult(
        source_mode=source_mode,
        csv_path=csv_path,
        workspace_csv_path=workspace_csv_path,
        summary_path=summary_path,
        row_count=len(rows),
        unverified_count=summary["unverified_items"],
        summary=summary,
    )
