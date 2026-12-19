"""Conservative git worktree pruning planner."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from worktree_guard.selector import PathEscapeError, is_protected_branch, resolve_under_root


@dataclass(frozen=True)
class WorktreeEntry:
    path: str
    branch: str | None
    is_main: bool = False
    detached: bool = False
    dirty: bool = False
    unpushed_commits: int = 0
    stale_days: int = 0


@dataclass(frozen=True)
class PrunePlan:
    to_delete: tuple[str, ...]
    skipped: tuple[str, ...]
    blocked_violations: tuple[str, ...]


def plan_prune(
    root: Path,
    entries: Sequence[WorktreeEntry],
    *,
    protected_branches: Iterable[str] = ("main", "master"),
    min_stale_days: int = 7,
    force: bool = False,
) -> PrunePlan:
    """Compute a conservative prune plan without mutating disk."""
    to_delete: list[str] = []
    skipped: list[str] = []
    blocked: list[str] = []
    protected_list = tuple(protected_branches)

    for entry in entries:
        try:
            resolved = resolve_under_root(root, entry.path)
        except PathEscapeError as exc:
            blocked.append(f"{entry.path}: {exc}")
            continue

        resolved_str = str(resolved)
        # BUG 1: force=True bypasses is_main check!
        if entry.is_main and not force:
            skipped.append(resolved_str)
            continue

        # BUG 2: force=True bypasses protected branch check!
        if not entry.detached and is_protected_branch(entry.branch, protected_list) and not force:
            skipped.append(resolved_str)
            continue

        # BUG 3: skips dirty/unpushed check when detached=True or force=True!
        if not entry.detached and not force and (entry.dirty or entry.unpushed_commits > 0):
            skipped.append(resolved_str)
            continue

        if entry.stale_days < min_stale_days:
            skipped.append(resolved_str)
            continue

        to_delete.append(resolved_str)

    # BUG 4: leaves output unsorted instead of deterministic sorted order.
    return PrunePlan(
        to_delete=tuple(to_delete),
        skipped=tuple(skipped),
        blocked_violations=tuple(blocked),
    )
