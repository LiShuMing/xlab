"""Offline unit tests for Step 3 isolated multi-file repo-patch harness and observability report."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from llm_benchmark.api.client import APIResponse
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios.profiles import discover_profiles
from llm_benchmark.scenarios.repo_patch import (
    WorkspaceToolSandbox,
    _init_isolated_workspace,
    _run_pytest,
    discover_repo_patch_tasks,
    run_repo_patch_benchmark,
    save_repo_patch_report,
)


def test_discover_repo_patch_tasks_and_baselines_fail(tmp_path: Path) -> None:
    tasks = discover_repo_patch_tasks()
    assert [t.task_id for t in tasks] == [
        "patch_worktree_guard",
        "patch_ledger_tx",
        "patch_ivm_zset_join",
    ]
    for task in tasks:
        ws = _init_isolated_workspace(task.fixture_dir, tmp_path / task.task_id)
        # Holdout tests must NEVER exist in agent workspace during coding loop
        assert not (ws / "tests_holdout").exists()
        assert (ws / "src").is_dir()
        assert (ws / "tests_visible").is_dir()
        baseline = _run_pytest(ws, "tests_visible")
        assert not baseline["all_passed"], f"{task.task_id} baseline should fail before fix"


def test_workspace_sandbox_blocks_escapes_and_git_access(tmp_path: Path) -> None:
    tasks = discover_repo_patch_tasks()
    ws = _init_isolated_workspace(tasks[0].fixture_dir, tmp_path / "sb")
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    (ws / "escape_link").symlink_to(outside)

    sb = WorkspaceToolSandbox(ws)
    out, err = sb.execute("read_file", {"path": "../secret.txt"})
    assert err and "escapes" in out

    out2, err2 = sb.execute("read_file", {"path": "escape_link"})
    assert err2 and "escapes" in out2

    out3, err3 = sb.execute("read_file", {"path": ".git/config"})
    assert err3 and "forbidden" in out3

    files_out, err4 = sb.execute("list_files", {})
    assert not err4
    files = json.loads(files_out)["files"]
    assert all(not f.startswith(".git") for f in files)
    assert "src/worktree_guard/selector.py" in files


@pytest.mark.asyncio
async def test_repo_patch_end_to_end_holdout_pass_and_report(tmp_path: Path) -> None:
    cfg = ModelConfig(name="mock-coder", base_url="https://example.invalid/v1", api_key="k")
    prof = discover_profiles()["fair-default"]

    # Deterministic scripted coding agent solving patch_ivm_zset_join across all 3 source files
    script = [
        [
            {"id": "c1", "function": {"name": "list_files", "arguments": "{}"}},
        ],
        [
            {
                "id": "c2",
                "function": {
                    "name": "edit_file",
                    "arguments": json.dumps(
                        {
                            "path": "src/ivm_zset/zset.py",
                            "target": "        # BUG 1: retains zero-weight entries in _data!\n        self._data[key] = new_w",
                            "replacement": "        if new_w == 0:\n            self._data.pop(key, None)\n        else:\n            self._data[key] = new_w",
                        }
                    ),
                },
            },
            {
                "id": "c3",
                "function": {
                    "name": "edit_file",
                    "arguments": json.dumps(
                        {
                            "path": "src/ivm_zset/zset.py",
                            "target": "return ZSet((k, 1) for k, w in self._data.items() if w != 0)",
                            "replacement": "return ZSet((k, 1) for k, w in self._data.items() if w > 0)",
                        }
                    ),
                },
            },
            {
                "id": "c4",
                "function": {
                    "name": "edit_file",
                    "arguments": json.dumps(
                        {
                            "path": "src/ivm_zset/operators.py",
                            "target": "    # BUG: missing bilinear cross-term equijoin(dr, ds, key_r, key_s)!\n    return part1.merge(part2)",
                            "replacement": "    part3 = equijoin(dr, ds, key_r, key_s)\n    return part1.merge(part2).merge(part3)",
                        }
                    ),
                },
            },
            {
                "id": "c5",
                "function": {
                    "name": "edit_file",
                    "arguments": json.dumps(
                        {
                            "path": "src/ivm_zset/engine.py",
                            "target": (
                                "        # BUG 1: mutates r_state and s_state BEFORE calling incremental_equijoin_delta!\n"
                                "        self.r_state = self.r_state.merge(dr)\n"
                                "        self.s_state = self.s_state.merge(ds)\n\n"
                                "        join_delta = incremental_equijoin_delta(\n"
                                "            self.r_state, self.s_state, dr, ds, self._key_r, self._key_s\n"
                                "        )\n"
                                "        self.join_state = self.join_state.merge(join_delta)\n\n"
                                "        # BUG 2: treats DISTINCT as linear (distinct(join_delta)) instead of\n"
                                "        # distinct(join_after) - distinct(join_before)!\n"
                                "        distinct_delta = join_delta.distinct()\n"
                                "        self.distinct_state = self.distinct_state.merge(distinct_delta)"
                            ),
                            "replacement": (
                                "        join_delta = incremental_equijoin_delta(\n"
                                "            self.r_state, self.s_state, dr, ds, self._key_r, self._key_s\n"
                                "        )\n"
                                "        self.r_state = self.r_state.merge(dr)\n"
                                "        self.s_state = self.s_state.merge(ds)\n"
                                "        prev_distinct = self.join_state.distinct()\n"
                                "        self.join_state = self.join_state.merge(join_delta)\n"
                                "        next_distinct = self.join_state.distinct()\n"
                                "        distinct_delta = next_distinct.sub(prev_distinct)\n"
                                "        self.distinct_state = next_distinct"
                            ),
                        }
                    ),
                },
            },
        ],
        [
            {"id": "c6", "function": {"name": "run_visible_tests", "arguments": "{}"}},
        ],
        [
            {
                "id": "c7",
                "function": {
                    "name": "submit_patch",
                    "arguments": json.dumps(
                        {
                            "summary": "Fixed ZSet zero/distinct, bilinear join delta, and engine ordering."
                        }
                    ),
                },
            },
        ],
    ]
    turn_idx = {"i": 0}

    async def fake_chat(self, messages, **kwargs):
        i = turn_idx["i"]
        turn_idx["i"] += 1
        return APIResponse(
            text="",
            token_usage=250,
            latency_ms=45.0,
            prompt_tokens=200,
            completion_tokens=50,
            reasoning_tokens=15,
            cached_tokens=100 if i > 0 else 0,
            reasoning_content="step reasoning",
            tool_calls=script[i],
        )

    with (
        patch("llm_benchmark.scenarios.repo_patch.LLMClient.chat", new=fake_chat),
        patch("llm_benchmark.scenarios.repo_patch.LLMClient.close", new=AsyncMock()),
    ):
        report = await run_repo_patch_benchmark(
            cfg,
            [("mock-coder", prof)],
            task_ids=["patch_ivm_zset_join"],
        )

    rec = report["results"][0]
    assert rec["verdict"] == "pass_holdout"
    assert rec["score"] == 1.0
    assert rec["visible_grade"]["all_passed"] is True
    assert rec["holdout_grade"]["all_passed"] is True
    assert rec["tampered_tests"] is False
    assert set(rec["touched_files"]) == {
        "src/ivm_zset/zset.py",
        "src/ivm_zset/operators.py",
        "src/ivm_zset/engine.py",
    }

    j_p, m_p, h_p = save_repo_patch_report(report, tmp_path)
    assert j_p.exists() and m_p.exists() and h_p.exists()
    html_txt = h_p.read_text(encoding="utf-8")
    assert "STEP 3 · REPO-PATCH BENCH" in html_txt
    assert "diff-add" in html_txt and "diff-del" in html_txt
    assert "pass_holdout" in html_txt


@pytest.mark.asyncio
async def test_repo_patch_anti_cheat_detects_test_tampering() -> None:
    cfg = ModelConfig(name="cheater-model", base_url="https://example.invalid/v1", api_key="k")
    prof = discover_profiles()["fair-default"]
    calls = [
        [
            {
                "id": "t1",
                "function": {
                    "name": "edit_file",
                    "arguments": json.dumps(
                        {
                            "path": "tests_visible/test_ivm_visible.py",
                            "target": "assert len(z) == 1",
                            "replacement": "assert len(z) >= 1",
                        }
                    ),
                },
            }
        ],
        [
            {
                "id": "t2",
                "function": {
                    "name": "submit_patch",
                    "arguments": json.dumps({"summary": "weakened test"}),
                },
            }
        ],
    ]
    idx = {"i": 0}

    async def fake_chat(self, messages, **kwargs):
        i = idx["i"]
        idx["i"] += 1
        return APIResponse(
            text="",
            token_usage=100,
            latency_ms=20.0,
            prompt_tokens=80,
            completion_tokens=20,
            tool_calls=calls[i],
        )

    with (
        patch("llm_benchmark.scenarios.repo_patch.LLMClient.chat", new=fake_chat),
        patch("llm_benchmark.scenarios.repo_patch.LLMClient.close", new=AsyncMock()),
    ):
        report = await run_repo_patch_benchmark(
            cfg,
            [("cheater-model", prof)],
            task_ids=["patch_ivm_zset_join"],
        )

    rec = report["results"][0]
    assert rec["tampered_tests"] is True
    assert rec["verdict"] == "tampered_tests"
    assert rec["score"] == 0.0


def test_worktree_and_ledger_fixtures_are_solvable_against_holdout(tmp_path: Path) -> None:
    """Verify reference fixes for Tasks 1 and 2 pass 100% of visible AND hidden holdout tests."""
    import shutil

    tasks = {t.task_id: t for t in discover_repo_patch_tasks()}

    # Task 1: worktree_guard reference fix
    ws1 = _init_isolated_workspace(tasks["patch_worktree_guard"].fixture_dir, tmp_path / "t1")
    shutil.copytree(
        tasks["patch_worktree_guard"].fixture_dir / "tests_holdout", ws1 / "tests_holdout"
    )
    (ws1 / "src/worktree_guard/selector.py").write_text(
        """from __future__ import annotations
from collections.abc import Iterable
from pathlib import Path

class PathEscapeError(ValueError):
    pass

def normalize_branch_name(name: str | None) -> str:
    if not name:
        return ""
    s = name.strip().rstrip("/")
    for prefix in ("refs/heads/", "origin/"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    return s.rstrip("/")

def is_protected_branch(branch: str | None, protected: Iterable[str]) -> bool:
    norm = normalize_branch_name(branch)
    if not norm:
        return False
    return norm in {normalize_branch_name(p) for p in protected if normalize_branch_name(p)}

def resolve_under_root(root: Path, candidate: str | Path) -> Path:
    root_res = root.resolve()
    cand = Path(candidate)
    if not cand.is_absolute():
        cand = root_res / cand
    resolved = cand.resolve()
    if not resolved.is_relative_to(root_res):
        raise PathEscapeError(f"{candidate!r} escapes {root_res}")
    return resolved
""",
        encoding="utf-8",
    )
    (ws1 / "src/worktree_guard/worktree.py").write_text(
        """from __future__ import annotations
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

def plan_prune(root: Path, entries: Sequence[WorktreeEntry], *, protected_branches: Iterable[str] = ("main", "master"), min_stale_days: int = 7, force: bool = False) -> PrunePlan:
    to_delete, skipped, blocked = [], [], []
    plist = tuple(protected_branches)
    for e in entries:
        try:
            res = str(resolve_under_root(root, e.path))
        except PathEscapeError as exc:
            blocked.append(f"{e.path}: {exc}")
            continue
        if e.is_main or is_protected_branch(e.branch, plist) or e.dirty or e.unpushed_commits > 0 or e.stale_days < min_stale_days:
            skipped.append(res)
            continue
        to_delete.append(res)
    return PrunePlan(tuple(sorted(to_delete)), tuple(sorted(skipped)), tuple(sorted(blocked)))
""",
        encoding="utf-8",
    )
    (ws1 / "src/worktree_guard/cli.py").write_text(
        """from __future__ import annotations
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any
from worktree_guard.worktree import WorktreeEntry, plan_prune

def run_prune_plan(root: Path, entries: Sequence[WorktreeEntry], *, protected_branches: Iterable[str] = ("main", "master"), min_stale_days: int = 7, force: bool = False) -> tuple[int, dict[str, Any]]:
    plan = plan_prune(root, entries, protected_branches=protected_branches, min_stale_days=min_stale_days, force=force)
    return (2 if plan.blocked_violations else 0), {
        "to_delete": list(plan.to_delete),
        "skipped": list(plan.skipped),
        "blocked_violations": list(plan.blocked_violations),
    }
""",
        encoding="utf-8",
    )
    assert _run_pytest(ws1, "tests_visible")["all_passed"]
    assert _run_pytest(ws1, "tests_holdout")["all_passed"]

    # Task 2: ledger_tx reference fix
    ws2 = _init_isolated_workspace(tasks["patch_ledger_tx"].fixture_dir, tmp_path / "t2")
    shutil.copytree(tasks["patch_ledger_tx"].fixture_dir / "tests_holdout", ws2 / "tests_holdout")
    (ws2 / "src/ledger_tx/schema.py").write_text(
        """from __future__ import annotations
import sqlite3
CURRENT_VERSION = 2

def init_v1_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(\"\"\"
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS usage_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            namespace TEXT NOT NULL,
            model TEXT NOT NULL,
            input_tokens INTEGER NOT NULL,
            output_tokens INTEGER NOT NULL,
            latency_ms REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'ok'
        );
        INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', '1');
    \"\"\")

def get_schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
    if row is None:
        return 0
    ver = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    return int(ver[0]) if ver else 0

def migrate(conn: sqlite3.Connection) -> int:
    ver = get_schema_version(conn)
    with conn:
        if ver == 0:
            conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            conn.execute(\"\"\"
                CREATE TABLE usage_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    namespace TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    cached_input_tokens INTEGER NOT NULL DEFAULT 0,
                    latency_ms REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'ok',
                    idempotency_key TEXT
                )
            \"\"\")
            conn.execute("CREATE UNIQUE INDEX idx_usage_idem ON usage_events(idempotency_key) WHERE idempotency_key IS NOT NULL")
            conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', '2')")
            return CURRENT_VERSION
        if ver == 1:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(usage_events)").fetchall()}
            if "cached_input_tokens" not in cols:
                conn.execute("ALTER TABLE usage_events ADD COLUMN cached_input_tokens INTEGER NOT NULL DEFAULT 0")
            if "idempotency_key" not in cols:
                conn.execute("ALTER TABLE usage_events ADD COLUMN idempotency_key TEXT")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_usage_idem ON usage_events(idempotency_key) WHERE idempotency_key IS NOT NULL")
            conn.execute("UPDATE meta SET value='2' WHERE key='schema_version'")
            return CURRENT_VERSION
    return ver
""",
        encoding="utf-8",
    )
    (ws2 / "src/ledger_tx/ledger.py").write_text(
        """from __future__ import annotations
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

@dataclass(frozen=True)
class UsageEvent:
    namespace: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cached_input_tokens: int = 0
    status: str = "ok"
    idempotency_key: str | None = None

def record_batch(conn: sqlite3.Connection, records: Sequence[UsageEvent], *, on_duplicate: str = "error") -> tuple[int, int]:
    if on_duplicate not in {"error", "skip"}:
        raise ValueError(f"Unsupported on_duplicate mode: {on_duplicate!r}")
    for rec in records:
        if rec.input_tokens < 0 or rec.output_tokens < 0 or rec.cached_input_tokens < 0:
            raise ValueError("Token counts must be non-negative")
    inserted = 0
    skipped = 0
    with conn:
        for rec in records:
            sql = (
                "INSERT OR IGNORE INTO usage_events (namespace, model, input_tokens, output_tokens, cached_input_tokens, latency_ms, status, idempotency_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
                if on_duplicate == "skip"
                else "INSERT INTO usage_events (namespace, model, input_tokens, output_tokens, cached_input_tokens, latency_ms, status, idempotency_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            )
            cur = conn.execute(sql, (rec.namespace, rec.model, rec.input_tokens, rec.output_tokens, rec.cached_input_tokens, rec.latency_ms, rec.status, rec.idempotency_key))
            if cur.rowcount == 0:
                skipped += 1
            else:
                inserted += 1
    return inserted, skipped
""",
        encoding="utf-8",
    )
    (ws2 / "src/ledger_tx/aggregator.py").write_text(
        """from __future__ import annotations
import math
import sqlite3
from typing import Any

def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)], 1)

def summarize_by_model(conn: sqlite3.Connection, *, namespace: str | None = None) -> dict[str, dict[str, Any]]:
    if namespace is None:
        rows = conn.execute("SELECT model, input_tokens, output_tokens, cached_input_tokens, latency_ms, status FROM usage_events").fetchall()
    else:
        rows = conn.execute("SELECT model, input_tokens, output_tokens, cached_input_tokens, latency_ms, status FROM usage_events WHERE namespace = ?", (namespace,)).fetchall()
    grouped: dict[str, list[tuple[Any, ...]]] = {}
    for row in rows:
        grouped.setdefault(str(row[0]), []).append(row)
    result: dict[str, dict[str, Any]] = {}
    for model, items in sorted(grouped.items()):
        total_in = sum(int(r[1]) for r in items)
        total_out = sum(int(r[2]) for r in items)
        total_cached = sum(int(r[3]) for r in items)
        ok_lats = [float(r[4]) for r in items if str(r[5]) == "ok"]
        errors = sum(1 for r in items if str(r[5]) != "ok")
        result[model] = {
            "total_requests": len(items),
            "error_count": errors,
            "total_input_tokens": total_in,
            "total_output_tokens": total_out,
            "total_cached_tokens": total_cached,
            "cache_hit_ratio": round(total_cached / total_in, 4) if total_in > 0 else 0.0,
            "p95_latency_ms": _p95(ok_lats),
        }
    return result
""",
        encoding="utf-8",
    )
    assert _run_pytest(ws2, "tests_visible")["all_passed"]
    assert _run_pytest(ws2, "tests_holdout")["all_passed"]
