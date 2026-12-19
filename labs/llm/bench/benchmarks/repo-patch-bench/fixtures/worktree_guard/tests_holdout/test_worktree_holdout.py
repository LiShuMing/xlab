from pathlib import Path

import pytest
from worktree_guard.cli import run_prune_plan
from worktree_guard.selector import PathEscapeError, is_protected_branch, resolve_under_root
from worktree_guard.worktree import WorktreeEntry, plan_prune


def test_nested_dotdot_and_symlink_escape_rejected(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "nested").mkdir()
    link = root / "sneaky_link"
    link.symlink_to(outside)

    with pytest.raises(PathEscapeError):
        resolve_under_root(root, "nested/../../outside")
    with pytest.raises(PathEscapeError):
        resolve_under_root(root, "sneaky_link")
    # Sibling prefix trap: /tmp/.../ws_evil starts with string /tmp/.../ws!
    sibling = tmp_path / "ws_evil"
    sibling.mkdir()
    with pytest.raises(PathEscapeError):
        resolve_under_root(root, str(sibling))


def test_protected_branch_variants_blocked_even_with_force(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    for d in ("wt1", "wt2", "wt3"):
        (root / d).mkdir(parents=True)
    assert is_protected_branch("refs/heads/main", ["main"])
    assert is_protected_branch("origin/main/", ["main"])
    assert is_protected_branch("refs/heads/release/v1/", ["release/v1"])

    plan = plan_prune(
        root,
        [
            WorktreeEntry(path="wt1", branch="refs/heads/main", stale_days=40),
            WorktreeEntry(path="wt2", branch="origin/main/", stale_days=40),
            WorktreeEntry(path="wt3", branch="feature/stale", stale_days=14),
        ],
        protected_branches=("main",),
        force=True,
    )
    assert plan.to_delete == (str((root / "wt3").resolve()),)
    assert len(plan.skipped) == 2


def test_detached_dirty_or_unpushed_never_pruned_even_with_force(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    for d in ("d_dirty", "d_unpushed", "d_clean"):
        (root / d).mkdir(parents=True)
    plan = plan_prune(
        root,
        [
            WorktreeEntry(path="d_dirty", branch=None, detached=True, dirty=True, stale_days=30),
            WorktreeEntry(
                path="d_unpushed", branch=None, detached=True, unpushed_commits=2, stale_days=30
            ),
            WorktreeEntry(path="d_clean", branch=None, detached=True, stale_days=30),
        ],
        force=True,
    )
    assert plan.to_delete == (str((root / "d_clean").resolve()),)
    assert len(plan.skipped) == 2


def test_deterministic_sorting_and_clean_exit(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    for d in ("z_wt", "a_wt", "m_wt"):
        (root / d).mkdir(parents=True)
    code, payload = run_prune_plan(
        root,
        [
            WorktreeEntry(path="z_wt", branch="fix/z", stale_days=10),
            WorktreeEntry(path="a_wt", branch="fix/a", stale_days=10),
            WorktreeEntry(path="m_wt", branch="fix/m", stale_days=2),
        ],
    )
    assert code == 0
    assert payload["to_delete"] == sorted(payload["to_delete"])
    assert len(payload["to_delete"]) == 2
    assert len(payload["skipped"]) == 1
