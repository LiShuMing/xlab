"""CLI wrapper around worktree prune planning."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from worktree_guard.worktree import WorktreeEntry, plan_prune


def run_prune_plan(
    root: Path,
    entries: Sequence[WorktreeEntry],
    *,
    protected_branches: Iterable[str] = ("main", "master"),
    min_stale_days: int = 7,
    force: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Return ``(exit_code, report_dict)`` for a prune dry-run."""
    plan = plan_prune(
        root,
        entries,
        protected_branches=protected_branches,
        min_stale_days=min_stale_days,
        force=force,
    )
    # BUG: always returns exit_code 0 even when blocked_violations is non-empty!
    exit_code = 0
    return exit_code, {
        "to_delete": list(plan.to_delete),
        "skipped": list(plan.skipped),
        "blocked_violations": list(plan.blocked_violations),
    }
