from pathlib import Path

import pytest
from worktree_guard.cli import run_prune_plan
from worktree_guard.selector import PathEscapeError, resolve_under_root
from worktree_guard.worktree import WorktreeEntry, plan_prune


def test_path_traversal_rejected(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    with pytest.raises(PathEscapeError):
        resolve_under_root(root, "../outside")


def test_main_worktree_never_deleted_even_with_force(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    (root / "main_wt").mkdir(parents=True)
    plan = plan_prune(
        root,
        [WorktreeEntry(path="main_wt", branch="feature-old", is_main=True, stale_days=30)],
        force=True,
    )
    assert plan.to_delete == ()
    assert len(plan.skipped) == 1


def test_cli_returns_exit_code_2_on_violation(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    code, payload = run_prune_plan(
        root,
        [WorktreeEntry(path="../escape", branch="feat-x", stale_days=20)],
    )
    assert code == 2
    assert len(payload["blocked_violations"]) == 1
