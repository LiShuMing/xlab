"""Branch normalization and root-contained path resolution."""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path


class PathEscapeError(ValueError):
    """Raised when a worktree path escapes the allowed workspace root."""


def normalize_branch_name(name: str | None) -> str:
    """Normalize git branch references for canonical comparison."""
    if not name:
        return ""
    # BUG: fails to strip refs/heads/, origin/, or trailing slashes.
    return name.strip()


def is_protected_branch(branch: str | None, protected: Iterable[str]) -> bool:
    """Return True if ``branch`` matches any protected branch name or prefix."""
    norm = normalize_branch_name(branch)
    if not norm:
        return False
    protected_norms = {normalize_branch_name(p) for p in protected if normalize_branch_name(p)}
    return norm in protected_norms


def resolve_under_root(root: Path, candidate: str | Path) -> Path:
    """Resolve ``candidate`` inside ``root`` or raise ``PathEscapeError``."""
    root_abs = Path(os.path.abspath(root))
    cand_path = Path(candidate)
    if not cand_path.is_absolute():
        cand_path = root_abs / cand_path
    # BUG: uses naive string prefix check on unnormalized/unresolved path (misses .. and symlinks).
    if not str(cand_path).startswith(str(root_abs)):
        raise PathEscapeError(f"{candidate!r} escapes root {root_abs}")
    return cand_path
