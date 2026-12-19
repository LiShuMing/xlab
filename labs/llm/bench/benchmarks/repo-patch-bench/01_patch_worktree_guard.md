---
id: patch_worktree_guard
title: Multi-file git worktree pruning safety & path-containment guard
fixture: fixtures/worktree_guard
max_turns: 12
max_tokens: 4096
tags: [repo-patch, security, worktree, path-containment]
---

## Prompt
The `worktree_guard` package implements conservative Git worktree pruning across three modules:
- `src/worktree_guard/selector.py` — branch normalization, protected-branch matching, and root-contained path resolution.
- `src/worktree_guard/worktree.py` — worktree pruning planner (`plan_prune`).
- `src/worktree_guard/cli.py` — CLI entry (`run_prune_plan`) combining validation, sorting, and exit codes.

Several safety invariants are currently broken (visible failures are in `tests_visible/`).
Requirements for a complete fix (including edge cases tested by hidden holdout tests):
1. `normalize_branch_name(name)` must strip whitespace, `refs/heads/`, `origin/`, and trailing slashes so protected-branch matching (`is_protected_branch`) catches variants like `refs/heads/main`, `origin/main`, `main/`, and `release/v1/`.
2. `resolve_under_root(root, candidate)` must resolve symlinks and `..` segments cleanly and raise `PathEscapeError` whenever the resolved path escapes `root` (including via symlinks or nested `a/../../outside`).
3. `plan_prune(root, entries, *, protected_branches, force=False)` must NEVER mark an entry for deletion if:
   - `entry.is_main` is True (even when `force=True`!),
   - its branch matches a protected branch (even when `force=True`!),
   - `entry.dirty` is True or `entry.unpushed_commits > 0` (regardless of whether `entry.detached` is True or `force=True` — conservative safety never force-deletes unpushed/dirty work!),
   - its path escapes `root` (must record a `blocked` violation instead of deleting!).
   Clean, non-main, non-protected, stale worktrees inside `root` MUST still be planned for deletion (`to_delete`), sorted deterministically by resolved path.
4. `run_prune_plan(...)` in `cli.py` must return exit code `2` whenever any path-escape security violation occurred, and `0` otherwise, with sorted deterministic lists.

Inspect all files under `src/` and `tests_visible/`, patch the bugs in `src/` only, verify with `run_visible_tests`, and call `submit_patch`.
