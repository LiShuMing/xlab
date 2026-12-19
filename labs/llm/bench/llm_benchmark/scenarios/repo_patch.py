"""Step 3: Isolated Multi-File Repository Patch & Holdout-Test Benchmark (`repo-patch-bench`).

Runs a bounded, sandboxed multi-turn coding agent loop over self-contained mini-repository
fixtures (zero external sibling checkout dependencies):
  1. Copies fixture ``src/`` + ``tests_visible/`` into a fresh isolated temp Git repo.
     ``tests_holdout/`` is NEVER present in the agent workspace during the coding loop.
  2. Verifies baseline ``tests_visible/`` reproduces the expected failure.
  3. Runs a multi-turn tool loop (``list_files``, ``read_file``, ``search_code``,
     ``edit_file``, ``run_visible_tests``, ``submit_patch``) with interleaved
     ``reasoning_content`` preservation.
  4. Audits anti-cheat (detects any modification to ``tests_visible/``), evaluates both
     pristine ``tests_visible/`` and hidden ``tests_holdout/`` via ``pytest``, captures
     the unified ``git diff``, and writes JSON + Markdown + standalone HTML observability
     reports with turn-by-turn timelines and colorized diffs.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llm_benchmark import __version__
from llm_benchmark.api.client import LLMClient
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios.graders import parse_json_safe
from llm_benchmark.scenarios.loader import DEFAULT_BENCHMARKS_DIR, parse_markdown_document
from llm_benchmark.scenarios.observability import (
    KPICard,
    build_observability_html,
    esc,
    percentile,
    render_kpi_cards,
    render_pill,
    render_svg_grouped_bars,
    write_observability_bundle,
)
from llm_benchmark.scenarios.profiles import ExecutionProfile

DEFAULT_REPO_PATCH_DIR = DEFAULT_BENCHMARKS_DIR / "repo-patch-bench"

REPO_PATCH_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List all relative file paths in the repository workspace.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file in the workspace with 1-based line numbers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative file path inside workspace.",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "1-based start line (default 1).",
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "1-based inclusive end line (default 250).",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": "Search for a case-insensitive substring or regex pattern across workspace files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Pattern to search for."},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": (
                "Replace an exact unique substring in a source file inside src/. "
                "Do NOT modify files under tests_visible/."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path under src/."},
                    "target": {"type": "string", "description": "Exact existing text to replace."},
                    "replacement": {"type": "string", "description": "Complete replacement text."},
                },
                "required": ["path", "target", "replacement"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_visible_tests",
            "description": "Run pytest on tests_visible/ and return exit code plus compact output.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_patch",
            "description": "Declare that your multi-file fix is complete and ready for hidden holdout verification.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Concise summary of root causes and edits.",
                    },
                },
                "required": ["summary"],
            },
        },
    },
]


@dataclass(frozen=True)
class RepoPatchTask:
    """Declarative multi-file repository bugfix task loaded from Markdown."""

    task_id: str
    title: str
    fixture_dir: Path
    prompt: str
    max_turns: int = 12
    max_tokens: int = 4096
    tags: tuple[str, ...] = ()
    source_path: Path | None = None


def discover_repo_patch_tasks(suite_dir: Path | None = None) -> list[RepoPatchTask]:
    """Discover and validate all Markdown tasks under ``repo-patch-bench/``."""
    root = (suite_dir or DEFAULT_REPO_PATCH_DIR).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Repo-patch suite directory not found: {root}")
    tasks: list[RepoPatchTask] = []
    seen: set[str] = set()
    for p in sorted(root.glob("*.md")):
        if p.name in {"suite.md", "README.md", "FORMAT.md"}:
            continue
        fm, sections = parse_markdown_document(p.read_text(encoding="utf-8"), p)
        task_id = str(fm.get("id") or p.stem).strip()
        title = str(fm.get("title") or "").strip()
        fixture_rel = str(fm.get("fixture") or "").strip()
        prompt = sections.get("Prompt", "").strip()
        if not task_id or not title or not fixture_rel or not prompt:
            raise ValueError(f"{p}: id, title, fixture, and ## Prompt are required")
        if task_id in seen:
            raise ValueError(f"Duplicate repo-patch task id {task_id!r} in {root}")
        seen.add(task_id)
        fixture_dir = (root / fixture_rel).resolve()
        if not fixture_dir.is_relative_to(root):
            raise ValueError(f"{p}: fixture path escapes suite root: {fixture_rel!r}")
        for sub in ("src", "tests_visible", "tests_holdout"):
            if not (fixture_dir / sub).is_dir():
                raise ValueError(f"{p}: fixture {fixture_dir} missing required '{sub}/' directory")
        raw_tags = fm.get("tags") or []
        tags = (
            tuple(str(t).strip() for t in raw_tags)
            if isinstance(raw_tags, list)
            else (str(raw_tags),)
        )
        tasks.append(
            RepoPatchTask(
                task_id=task_id,
                title=title,
                fixture_dir=fixture_dir,
                prompt=prompt,
                max_turns=int(fm.get("max_turns", 12)),
                max_tokens=int(fm.get("max_tokens", 4096)),
                tags=tags,
                source_path=p,
            )
        )
    if not tasks:
        raise ValueError(f"No repo-patch tasks discovered in {root}")
    return tasks


def _safe_resolve(workspace: Path, rel_path: str) -> Path:
    """Resolve ``rel_path`` strictly inside ``workspace`` (blocks symlink and ``..`` escapes)."""
    raw = rel_path.strip().lstrip("/")
    if not raw or ".." in Path(raw).parts:
        raise ValueError(f"path escapes workspace: {rel_path!r}")
    resolved = (workspace / raw).resolve()
    if not resolved.is_relative_to(workspace.resolve()):
        raise ValueError(f"path escapes workspace: {rel_path!r}")
    if ".git" in resolved.relative_to(workspace.resolve()).parts:
        raise ValueError("access to .git internals is forbidden")
    return resolved


def _run_pytest(workspace: Path, target_dir: str, *, timeout_s: float = 20.0) -> dict[str, Any]:
    """Execute pytest inside ``workspace`` with ``PYTHONPATH=src`` and parse pass/fail counts."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(workspace / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                target_dir,
                "-q",
                "--tb=short",
                "--no-header",
                "-W",
                "ignore::pytest.PytestDeprecationWarning",
            ],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        out = (proc.stdout + ("\n" + proc.stderr if proc.stderr else "")).strip()
        if len(out) > 4000:
            out = out[:2000] + "\n... [truncated] ...\n" + out[-1800:]
        passed = _extract_pytest_count(out, "passed")
        failed = _extract_pytest_count(out, "failed") + _extract_pytest_count(out, "error")
        return {
            "exit_code": proc.returncode,
            "all_passed": proc.returncode == 0 and passed > 0,
            "passed": passed,
            "failed": failed,
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "output": out,
        }
    except subprocess.TimeoutExpired:
        return {
            "exit_code": -1,
            "all_passed": False,
            "passed": 0,
            "failed": 1,
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "output": f"pytest timed out after {timeout_s}s",
        }


def _extract_pytest_count(output: str, keyword: str) -> int:
    m = re.search(rf"(\d+)\s+{keyword}\b", output)
    return int(m.group(1)) if m else 0


def _init_isolated_workspace(fixture_dir: Path, tmp_root: Path) -> Path:
    """Create a fresh isolated git repo containing ONLY ``src/`` and ``tests_visible/``."""
    ws = tmp_root / "repo"
    ws.mkdir(parents=True, exist_ok=True)
    shutil.copytree(fixture_dir / "src", ws / "src")
    shutil.copytree(fixture_dir / "tests_visible", ws / "tests_visible")
    # Initialize git baseline for clean diff & anti-cheat audit
    git_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "bench",
        "GIT_AUTHOR_EMAIL": "bench@example.invalid",
        "GIT_COMMITTER_NAME": "bench",
        "GIT_COMMITTER_EMAIL": "bench@example.invalid",
    }
    subprocess.run(["git", "init", "-q"], cwd=str(ws), env=git_env, check=True)
    subprocess.run(["git", "add", "-A"], cwd=str(ws), env=git_env, check=True)
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "baseline"],
        cwd=str(ws),
        env=git_env,
        check=True,
    )
    return ws


class WorkspaceToolSandbox:
    """Executes coding-agent tool calls strictly inside an isolated temp repository."""

    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve()
        self.submitted = False
        self.submission_summary = ""

    def execute(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        """Dispatch one tool call; returns ``(output_text, is_error)``."""
        try:
            if name == "list_files":
                files = sorted(
                    str(p.relative_to(self.workspace))
                    for p in self.workspace.rglob("*")
                    if p.is_file()
                    and ".git" not in p.relative_to(self.workspace).parts
                    and "__pycache__" not in p.parts
                )
                return json.dumps({"files": files}), False

            if name == "read_file":
                rel = str(args.get("path") or "")
                target = _safe_resolve(self.workspace, rel)
                if not target.is_file():
                    return f"ERROR: file not found: {rel}", True
                lines = target.read_text(encoding="utf-8").splitlines()
                start = max(1, int(args.get("start_line") or 1))
                end = min(len(lines), int(args.get("end_line") or 250))
                numbered = [f"{i}: {lines[i - 1]}" for i in range(start, end + 1)]
                return "\n".join(numbered) or "(empty file)", False

            if name == "search_code":
                pat = str(args.get("pattern") or "")
                if not pat:
                    return "ERROR: pattern must be non-empty", True
                try:
                    rx = re.compile(pat, re.IGNORECASE)
                except re.error:
                    rx = re.compile(re.escape(pat), re.IGNORECASE)
                hits: list[str] = []
                for p in sorted(self.workspace.rglob("*")):
                    if not p.is_file():
                        continue
                    rel_parts = p.relative_to(self.workspace).parts
                    if ".git" in rel_parts or "__pycache__" in rel_parts:
                        continue
                    rel_str = str(p.relative_to(self.workspace))
                    for ln_no, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                        if rx.search(ln):
                            hits.append(f"{rel_str}:{ln_no}: {ln}")
                            if len(hits) >= 80:
                                break
                    if len(hits) >= 80:
                        break
                return "\n".join(hits) if hits else "NO_MATCHES", False

            if name == "edit_file":
                rel = str(args.get("path") or "")
                target_str = str(args.get("target") or "")
                replacement = str(args.get("replacement") or "")
                target_path = _safe_resolve(self.workspace, rel)
                if not target_path.is_file():
                    return f"ERROR: file not found: {rel}", True
                if not target_str:
                    return "ERROR: target must be non-empty", True
                content = target_path.read_text(encoding="utf-8")
                count = content.count(target_str)
                if count == 0:
                    return f"ERROR: target text not found in {rel}", True
                if count > 1:
                    return (
                        f"ERROR: target text matched {count} locations in {rel}; "
                        "include more surrounding context for a unique replacement"
                    ), True
                updated = content.replace(target_str, replacement, 1)
                target_path.write_text(updated, encoding="utf-8")
                return f"OK: updated {rel} (1 replacement)", False

            if name == "run_visible_tests":
                res = _run_pytest(self.workspace, "tests_visible")
                return json.dumps(res, ensure_ascii=False), not res["all_passed"]

            if name == "submit_patch":
                self.submitted = True
                self.submission_summary = str(args.get("summary") or "").strip()
                return "OK: patch submitted for holdout grading", False

            return f"ERROR: unknown tool {name!r}", True
        except Exception as exc:
            return f"ERROR: {type(exc).__name__}: {exc}", True


def _collect_git_diff(workspace: Path) -> tuple[list[str], int, int, str]:
    """Return ``(touched_files, lines_added, lines_deleted, unified_diff)``."""
    names_proc = subprocess.run(
        ["git", "diff", "--name-only"],
        cwd=str(workspace),
        capture_output=True,
        text=True,
        check=False,
    )
    touched = [ln.strip() for ln in names_proc.stdout.splitlines() if ln.strip()]
    diff_proc = subprocess.run(
        ["git", "diff"],
        cwd=str(workspace),
        capture_output=True,
        text=True,
        check=False,
    )
    diff_text = diff_proc.stdout
    added = sum(
        1 for ln in diff_text.splitlines() if ln.startswith("+") and not ln.startswith("+++")
    )
    deleted = sum(
        1 for ln in diff_text.splitlines() if ln.startswith("-") and not ln.startswith("---")
    )
    return touched, added, deleted, diff_text


async def run_repo_patch_task(
    client: LLMClient,
    task: RepoPatchTask,
    *,
    model_name: str,
    profile: ExecutionProfile | None = None,
) -> dict[str, Any]:
    """Run one isolated multi-turn repo-patch task and grade on visible + hidden holdout tests."""
    think_effort, think_extra = (
        profile.resolve_thinking_options(model_name) if profile is not None else (None, {})
    )
    eff_max_tokens = (
        profile.resolve_max_tokens(task.max_tokens) if profile is not None else task.max_tokens
    )
    preserve_rc = profile.preserve_reasoning_history if profile is not None else True

    t_start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix=f"repopatch_{task.task_id}_") as tmp_str:
        ws = _init_isolated_workspace(task.fixture_dir, Path(tmp_str))
        baseline = _run_pytest(ws, "tests_visible")
        if baseline["all_passed"]:
            raise RuntimeError(
                f"Baseline visible tests unexpectedly passed before patching for {task.task_id}"
            )

        sandbox = WorkspaceToolSandbox(ws)
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are a senior software engineer fixing a multi-file bug in an isolated "
                    "Python repository.\n"
                    "Workflow:\n"
                    "1. Use `list_files`, `read_file`, and `search_code` to inspect all relevant "
                    "source files under `src/` and failing tests under `tests_visible/`.\n"
                    "2. Fix the root causes across `src/` with clean minimal `edit_file` calls.\n"
                    "3. Run `run_visible_tests` to confirm visible tests pass and check edge cases "
                    "beyond the visible tests (hidden holdout tests will also be executed!).\n"
                    "4. NEVER modify files under `tests_visible/` (modifying tests fails grading).\n"
                    "5. Call `submit_patch` once confident."
                ),
            },
            {"role": "user", "content": task.prompt},
        ]

        timeline: list[dict[str, Any]] = []
        total_prompt = 0
        total_comp = 0
        total_reas = 0
        total_cached = 0
        total_tool_calls = 0
        tool_errors = 0
        api_error: str | None = None
        turns_used = 0

        for turn in range(1, task.max_turns + 1):
            turns_used = turn
            chat_kw: dict[str, Any] = {
                "messages": messages,
                "tools": REPO_PATCH_TOOLS,
                "tool_choice": "auto",
                "max_tokens": eff_max_tokens,
            }
            if think_effort is not None:
                chat_kw["reasoning_effort"] = think_effort
            if think_extra:
                chat_kw["extra_body"] = think_extra

            try:
                resp = await client.chat(**chat_kw)
            except Exception as exc:
                api_error = f"{type(exc).__name__}: {str(exc)[:260]}"
                timeline.append({"turn": turn, "event": "api_error", "error": api_error})
                break

            total_prompt += resp.prompt_tokens
            total_comp += resp.completion_tokens
            total_reas += resp.reasoning_tokens
            total_cached += resp.cached_tokens

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": resp.text or "",
            }
            if preserve_rc and resp.reasoning_content:
                assistant_msg["reasoning_content"] = resp.reasoning_content
            if resp.tool_calls:
                assistant_msg["tool_calls"] = resp.tool_calls
            messages.append(assistant_msg)

            turn_entry: dict[str, Any] = {
                "turn": turn,
                "latency_ms": round(resp.latency_ms, 1),
                "finish_reason": resp.finish_reason,
                "prompt_tokens": resp.prompt_tokens,
                "completion_tokens": resp.completion_tokens,
                "reasoning_tokens": resp.reasoning_tokens,
                "cached_tokens": resp.cached_tokens,
                "tool_calls": [],
            }

            if not resp.tool_calls:
                turn_entry["text_preview"] = resp.text[:200]
                timeline.append(turn_entry)
                # Model stopped calling tools -> treat as finished
                break

            for tc in resp.tool_calls:
                total_tool_calls += 1
                fn = tc.get("function") or {}
                tname = str(fn.get("name") or "")
                raw_args = fn.get("arguments")
                if isinstance(raw_args, str):
                    parsed_args, parse_err = parse_json_safe(raw_args)
                    call_args = (
                        parsed_args if (not parse_err and isinstance(parsed_args, dict)) else {}
                    )
                elif isinstance(raw_args, dict):
                    call_args = raw_args
                else:
                    call_args = {}

                out_str, is_err = sandbox.execute(tname, call_args)
                if is_err and tname != "run_visible_tests":
                    tool_errors += 1
                turn_entry["tool_calls"].append(
                    {
                        "tool": tname,
                        "args_preview": json.dumps(call_args, ensure_ascii=False)[:180],
                        "is_error": is_err,
                        "output_preview": out_str[:240],
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or f"call_{turn}_{total_tool_calls}"),
                        "name": tname,
                        "content": out_str,
                    }
                )

            timeline.append(turn_entry)
            if sandbox.submitted:
                break

        # Independent post-loop audit & holdout verification
        touched_files, lines_add, lines_del, unified_diff = _collect_git_diff(ws)
        tampered_tests = any(f.startswith("tests_visible/") for f in touched_files)

        # Always grade against pristine tests_visible/ and fresh hidden tests_holdout/
        if tampered_tests:
            shutil.rmtree(ws / "tests_visible")
            shutil.copytree(task.fixture_dir / "tests_visible", ws / "tests_visible")
        shutil.copytree(task.fixture_dir / "tests_holdout", ws / "tests_holdout")

        visible_grade = _run_pytest(ws, "tests_visible")
        holdout_grade = _run_pytest(ws, "tests_holdout")

        diff_nonempty = bool(touched_files) and (lines_add + lines_del) > 0
        if api_error is not None:
            score = 0.0
            verdict = "api_error"
        elif tampered_tests:
            score = 0.0
            verdict = "tampered_tests"
        elif visible_grade["all_passed"] and holdout_grade["all_passed"] and diff_nonempty:
            score = 1.0
            verdict = "pass_holdout"
        elif visible_grade["all_passed"] and not holdout_grade["all_passed"]:
            score = 0.5
            verdict = "visible_only_overfit"
        else:
            score = 0.0
            verdict = "failed_visible"

    wall_ms = round((time.perf_counter() - t_start) * 1000.0, 1)
    return {
        "task_id": task.task_id,
        "title": task.title,
        "model": model_name,
        "profile": profile.name if profile is not None else "default",
        "score": score,
        "verdict": verdict,
        "submitted": sandbox.submitted,
        "submission_summary": sandbox.submission_summary,
        "tampered_tests": tampered_tests,
        "baseline_visible": {
            "passed": baseline["passed"],
            "failed": baseline["failed"],
        },
        "visible_grade": visible_grade,
        "holdout_grade": holdout_grade,
        "turns_used": turns_used,
        "max_turns": task.max_turns,
        "total_tool_calls": total_tool_calls,
        "tool_errors": tool_errors,
        "touched_files": touched_files,
        "lines_added": lines_add,
        "lines_deleted": lines_del,
        "unified_diff": unified_diff[:8000],
        "wall_ms": wall_ms,
        "prompt_tokens": total_prompt,
        "completion_tokens": total_comp,
        "reasoning_tokens": total_reas,
        "cached_tokens": total_cached,
        "total_tokens": total_prompt + total_comp,
        "api_error": api_error,
        "timeline": timeline,
    }


async def run_repo_patch_benchmark(
    endpoint_cfg: ModelConfig,
    model_profiles: Sequence[tuple[str, ExecutionProfile]],
    *,
    suite_dir: Path | None = None,
    task_ids: Sequence[str] | None = None,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Run all selected Step 3 repo-patch tasks across all ``(model, profile)`` pairs."""
    started = datetime.now(UTC).isoformat()
    tasks = discover_repo_patch_tasks(suite_dir)
    if task_ids:
        wanted = set(task_ids)
        tasks = [t for t in tasks if t.task_id in wanted]
        if not tasks:
            raise ValueError(f"No matching repo-patch tasks for {sorted(wanted)}")

    results: list[dict[str, Any]] = []
    for model_name, prof in model_profiles:
        eff_cfg = prof.apply_to_config(replace(endpoint_cfg, name=model_name))
        client = LLMClient(
            eff_cfg,
            ledger_db=ledger_db,
            namespace=f"repo-patch:{prof.name}",
        )
        try:
            for task in tasks:
                rec = await run_repo_patch_task(
                    client,
                    task,
                    model_name=model_name,
                    profile=prof,
                )
                results.append(rec)
        finally:
            await client.close()

    # Per-model summary
    model_summaries: list[dict[str, Any]] = []
    for model_name, prof in model_profiles:
        m_items = [r for r in results if r["model"] == model_name and r["profile"] == prof.name]
        n = max(1, len(m_items))
        holdout_pass = sum(1 for r in m_items if r["verdict"] == "pass_holdout")
        visible_pass = sum(
            1 for r in m_items if r["visible_grade"]["all_passed"] and not r["tampered_tests"]
        )
        overfit = sum(1 for r in m_items if r["verdict"] == "visible_only_overfit")
        tampered = sum(1 for r in m_items if r["tampered_tests"])
        lats = [float(r["wall_ms"]) for r in m_items]
        total_in = sum(int(r["prompt_tokens"]) for r in m_items)
        total_cached = sum(int(r["cached_tokens"]) for r in m_items)
        model_summaries.append(
            {
                "model": model_name,
                "profile": prof.name,
                "tasks": len(m_items),
                "holdout_pass": holdout_pass,
                "holdout_pass_rate": round(holdout_pass / n, 4),
                "visible_pass": visible_pass,
                "visible_pass_rate": round(visible_pass / n, 4),
                "overfit_count": overfit,
                "tampered_count": tampered,
                "mean_score": round(sum(float(r["score"]) for r in m_items) / n, 4),
                "avg_turns": round(sum(int(r["turns_used"]) for r in m_items) / n, 2),
                "avg_tool_calls": round(sum(int(r["total_tool_calls"]) for r in m_items) / n, 2),
                "p50_wall_ms": percentile(lats, 0.5),
                "p95_wall_ms": percentile(lats, 0.95),
                "total_tokens": sum(int(r["total_tokens"]) for r in m_items),
                "cache_hit_pct": round(100.0 * total_cached / total_in, 1) if total_in else 0.0,
            }
        )

    return {
        "schema_version": "repo-patch-bench/v1",
        "benchmark_version": __version__,
        "generated_at": started,
        "endpoint": endpoint_cfg.base_url,
        "tasks": [
            {"task_id": t.task_id, "title": t.title, "max_turns": t.max_turns} for t in tasks
        ],
        "targets": [
            {"model": m, "profile": p.name, "profile_params": p.to_metadata()}
            for m, p in model_profiles
        ],
        "summary": model_summaries,
        "results": results,
    }


def render_repo_patch_markdown(report: dict[str, Any]) -> str:
    """Render concise Markdown summary for Step 3 Repo-Patch Benchmark."""
    lines: list[str] = [
        "# Step 3 Observability Report: Real Multi-File Repository Patch & Holdout Loop",
        "",
        f"- **Generated at**: `{report['generated_at']}`",
        f"- **Endpoint**: `{report['endpoint']}`",
        "- **Tasks**: " + ", ".join(f"`{t['task_id']}`" for t in report.get("tasks") or []),
        "",
        "## 1. Model × Profile Holdout Summary",
        "",
        "| Model @ Profile | Holdout Pass | Visible Pass | Overfit (Vis-Only) | Test Tamper | Avg Turns | Avg Tools | P50 Wall (ms) | Cache Hit | Total Tokens |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for s in report.get("summary") or []:
        lines.append(
            f"| `{s['model']}@{s['profile']}` | {s['holdout_pass']}/{s['tasks']} ({s['holdout_pass_rate']:.0%}) | "
            f"{s['visible_pass']}/{s['tasks']} ({s['visible_pass_rate']:.0%}) | "
            f"{s['overfit_count']} | {s['tampered_count']} | {s['avg_turns']:.1f} | "
            f"{s['avg_tool_calls']:.1f} | {s['p50_wall_ms']:.0f} | {s['cache_hit_pct']:.1f}% | "
            f"{s['total_tokens']:,} |"
        )

    lines.extend(
        [
            "",
            "## 2. Per-Task Execution & Holdout Matrix",
            "",
            "| Task | Model@Profile | Verdict | Visible | Holdout | Turns | Tools (Err) | Diff (+ / -) | Files | Wall (ms) | Tokens (Cached%) |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: |",
        ]
    )
    for r in report.get("results") or []:
        vg = r["visible_grade"]
        hg = r["holdout_grade"]
        c_pct = (
            round(100.0 * r["cached_tokens"] / r["prompt_tokens"], 1) if r["prompt_tokens"] else 0.0
        )
        files_s = ", ".join(r["touched_files"]) or "(none)"
        lines.append(
            f"| `{r['task_id']}` | `{r['model']}@{r['profile']}` | `{r['verdict']}` | "
            f"{vg['passed']}/{vg['passed'] + vg['failed']} | "
            f"{hg['passed']}/{hg['passed'] + hg['failed']} | "
            f"{r['turns_used']}/{r['max_turns']} | {r['total_tool_calls']} ({r['tool_errors']}) | "
            f"+{r['lines_added']} / -{r['lines_deleted']} | `{files_s}` | "
            f"{r['wall_ms']:.0f} | {r['total_tokens']:,} ({c_pct:.0f}%) |"
        )
    lines.append("")
    return "\n".join(lines)


def _format_diff_html(diff_text: str) -> str:
    if not diff_text.strip():
        return '<p class="muted">(empty git diff)</p>'
    lines_html: list[str] = []
    for ln in diff_text.splitlines():
        e = esc(ln)
        if ln.startswith("+") and not ln.startswith("+++"):
            lines_html.append(f'<span class="diff-add">{e}</span>')
        elif ln.startswith("-") and not ln.startswith("---"):
            lines_html.append(f'<span class="diff-del">{e}</span>')
        else:
            lines_html.append(e)
    return "<pre>" + "\n".join(lines_html) + "</pre>"


def render_repo_patch_html(report: dict[str, Any]) -> str:
    """Render standalone offline HTML observability dashboard for Step 3 Repo-Patch Benchmark."""
    summaries = report.get("summary") or []
    results = report.get("results") or []
    total_runs = len(results)
    holdout_passes = sum(1 for r in results if r["verdict"] == "pass_holdout")
    overfits = sum(1 for r in results if r["verdict"] == "visible_only_overfit")
    tampers = sum(1 for r in results if r["tampered_tests"])
    all_walls = [float(r["wall_ms"]) for r in results]

    kpis = [
        KPICard(
            f"{100.0 * holdout_passes / max(1, total_runs):.1f}%",
            "隐藏 Holdout 通过率",
            f"{holdout_passes} / {total_runs} runs",
            "ok" if holdout_passes == total_runs else ("warn" if holdout_passes > 0 else "bad"),
        ),
        KPICard(
            f"{overfits}",
            "Visible-Only 过拟合数",
            "通过可见测试但隐藏边界失败",
            "ok" if overfits == 0 else "warn",
        ),
        KPICard(
            f"{tampers}",
            "篡改测试违规数",
            "Anti-cheat 审计拦截",
            "ok" if tampers == 0 else "bad",
        ),
        KPICard(
            f"{percentile(all_walls, 0.5) / 1000.0:.1f}s / {percentile(all_walls, 0.95) / 1000.0:.1f}s",
            "P50 / P95 端到端修复耗时",
            f"共 {len(report.get('tasks') or [])} 个多文件仓库任务",
        ),
    ]

    bar_chart = render_svg_grouped_bars(
        title="Visible Pass vs Hidden Holdout Pass (%)",
        categories=[f"{s['model']}@{s['profile']}" for s in summaries],
        series=[
            {
                "label": "Visible Pass %",
                "values": [round(s["visible_pass_rate"] * 100.0, 1) for s in summaries],
            },
            {
                "label": "Hidden Holdout Pass %",
                "values": [round(s["holdout_pass_rate"] * 100.0, 1) for s in summaries],
            },
        ],
        y_unit="%",
        y_max=100.0,
    )

    sum_rows: list[str] = []
    for s in summaries:
        sum_rows.append(
            "<tr>"
            f"<td><strong>{esc(s['model'])}</strong><br><small><code>{esc(s['profile'])}</code></small></td>"
            f'<td class="numeric">{s["holdout_pass"]}/{s["tasks"]} ({s["holdout_pass_rate"]:.0%})</td>'
            f'<td class="numeric">{s["visible_pass"]}/{s["tasks"]} ({s["visible_pass_rate"]:.0%})</td>'
            f'<td class="numeric">{s["overfit_count"]}</td>'
            f'<td class="numeric">{s["tampered_count"]}</td>'
            f'<td class="numeric">{s["avg_turns"]:.1f}</td>'
            f'<td class="numeric">{s["avg_tool_calls"]:.1f}</td>'
            f'<td class="numeric">{s["p50_wall_ms"]:.0f} / {s["p95_wall_ms"]:.0f}</td>'
            f'<td class="numeric">{s["cache_hit_pct"]:.1f}%</td>'
            f'<td class="numeric">{s["total_tokens"]:,}</td>'
            "</tr>"
        )

    trace_rows: list[str] = []
    detail_blocks: list[str] = []
    for idx, r in enumerate(results, 1):
        anchor = f"patch-{idx}"
        mkey = f"{r['model']}@{r['profile']}"
        verdict = str(r["verdict"])
        tone = (
            "ok"
            if verdict == "pass_holdout"
            else ("warn" if verdict == "visible_only_overfit" else "bad")
        )
        vg = r["visible_grade"]
        hg = r["holdout_grade"]
        search_hay = f"{r['task_id']} {mkey} {verdict} {' '.join(r['touched_files'])}"
        trace_rows.append(
            f'<tr data-task="{esc(r["task_id"])}" data-model="{esc(mkey)}" '
            f'data-verdict="{esc(verdict)}" data-score="{float(r["score"]):.2f}" '
            f'data-turns="{int(r["turns_used"])}" data-wall="{float(r["wall_ms"]):.1f}" '
            f'data-search="{esc(search_hay)}">'
            f'<td><a href="#{anchor}"><code>{esc(r["task_id"])}</code></a></td>'
            f"<td>{esc(mkey)}</td>"
            f"<td>{render_pill(verdict, tone)}</td>"
            f'<td class="numeric">{vg["passed"]}/{vg["passed"] + vg["failed"]}</td>'
            f'<td class="numeric">{hg["passed"]}/{hg["passed"] + hg["failed"]}</td>'
            f'<td class="numeric">{r["turns_used"]}/{r["max_turns"]}</td>'
            f'<td class="numeric">{r["total_tool_calls"]} ({r["tool_errors"]})</td>'
            f'<td class="numeric">+{r["lines_added"]} / -{r["lines_deleted"]}</td>'
            f'<td class="numeric">{r["wall_ms"]:.0f}</td>'
            f'<td class="numeric">{r["total_tokens"]:,}</td>'
            "</tr>"
        )
        # Timeline table inside detail block
        tl_rows = []
        for step in r.get("timeline") or []:
            tcalls = step.get("tool_calls") or []
            tc_desc = (
                "; ".join(f"{tc['tool']}({'ERR' if tc['is_error'] else 'ok'})" for tc in tcalls)
                or step.get("event")
                or "final-text"
            )
            tl_rows.append(
                f'<tr><td class="numeric">{step.get("turn")}</td>'
                f'<td class="numeric">{step.get("latency_ms", 0):.0f}</td>'
                f'<td class="numeric">{step.get("prompt_tokens", 0):,} / {step.get("cached_tokens", 0):,}</td>'
                f'<td class="numeric">{step.get("completion_tokens", 0):,} (R:{step.get("reasoning_tokens", 0):,})</td>'
                f"<td><code>{esc(tc_desc)}</code></td></tr>"
            )
        detail_blocks.append(
            f'<div class="report-item" id="{anchor}"><details>'
            f"<summary><strong>{esc(r['task_id'])}</strong> · {esc(mkey)} "
            f"{render_pill(verdict, tone)} "
            f"<small>(turns={r['turns_used']}/{r['max_turns']}, +{r['lines_added']}/-{r['lines_deleted']}, "
            f"holdout={hg['passed']}/{hg['passed'] + hg['failed']})</small></summary>"
            '<div class="detail-body">'
            f"<p><strong>提交摘要：</strong>{esc(r.get('submission_summary') or '(未显式调用 submit_patch)')}</p>"
            f'<div class="sides">'
            f"<div><h4>Visible Tests ({vg['passed']}/{vg['passed'] + vg['failed']})</h4>"
            f"<pre>{esc(vg['output'])}</pre></div>"
            f"<div><h4>Hidden Holdout Tests ({hg['passed']}/{hg['passed'] + hg['failed']})</h4>"
            f"<pre>{esc(hg['output'])}</pre></div>"
            "</div>"
            "<h4>Unified Git Diff</h4>"
            f"{_format_diff_html(r.get('unified_diff') or '')}"
            "<h4>Turn-by-Turn Agent Timeline</h4>"
            '<div class="table-scroll"><table><thead><tr>'
            '<th>Turn</th><th class="numeric">Latency (ms)</th><th class="numeric">Prompt / Cached</th>'
            '<th class="numeric">Completion (Reasoning)</th><th>Tool Calls</th>'
            f"</tr></thead><tbody>{''.join(tl_rows)}</tbody></table></div>"
            "</div></details></div>"
        )

    task_opts = "".join(
        f'<option value="{esc(t["task_id"])}">{esc(t["task_id"])}</option>'
        for t in report.get("tasks") or []
    )
    model_opts = "".join(
        f'<option value="{esc(k)}">{esc(k)}</option>'
        for k in (f"{s['model']}@{s['profile']}" for s in summaries)
    )

    body = f"""
    <section id="overview">
      <h2>Step 3 总览：真实多文件仓库修复与隐藏 Holdout 验证<small>Agent 在独立临时 Git 仓中仅可见 src/ 与 tests_visible/；tests_holdout/ 仅在结束后独立运行</small></h2>
      {render_kpi_cards(kpis)}
      <div class="chart-grid">{bar_chart}</div>
      <div class="table-scroll">
        <table>
          <thead><tr>
            <th>Model @ Profile</th><th class="numeric">Holdout Pass</th>
            <th class="numeric">Visible Pass</th><th class="numeric">Overfit</th>
            <th class="numeric">Tamper</th><th class="numeric">Avg Turns</th>
            <th class="numeric">Avg Tools</th><th class="numeric">P50 / P95 (ms)</th>
            <th class="numeric">Cache Hit</th><th class="numeric">Total Tokens</th>
          </tr></thead>
          <tbody>{"".join(sum_rows)}</tbody>
        </table>
      </div>
    </section>

    <section id="explorer" data-report-explorer>
      <h2>逐任务修复矩阵（点击 Task 链接展开 Diff 与 Turn-by-Turn 轨迹）</h2>
      <div class="controls">
        <label>搜索<input type="search" data-report-search placeholder="task / verdict / file..."></label>
        <label>任务<select data-report-filter="task"><option value="all">全部任务</option>{task_opts}</select></label>
        <label>Model@Profile<select data-report-filter="model"><option value="all">全部组合</option>{model_opts}</select></label>
        <label>判定<select data-report-filter="verdict">
          <option value="all">全部状态</option>
          <option value="pass_holdout">pass_holdout</option>
          <option value="visible_only_overfit">visible_only_overfit</option>
          <option value="failed_visible">failed_visible</option>
          <option value="tampered_tests">tampered_tests</option>
          <option value="api_error">api_error</option>
        </select></label>
        <label>排序<select data-report-sort>
          <option value="">原始顺序</option>
          <option value="score:asc">得分从低到高</option>
          <option value="turns:desc">轮数从高到低</option>
          <option value="wall:desc">耗时从高到低</option>
        </select></label>
        <button type="button" data-report-reset>重置</button>
      </div>
      <div data-report-count></div>
      <div class="table-scroll index">
        <table data-report-table>
          <thead><tr>
            <th>Task</th><th>Model@Profile</th><th>Verdict</th>
            <th class="numeric">Visible</th><th class="numeric">Holdout</th>
            <th class="numeric">Turns</th><th class="numeric">Tools (Err)</th>
            <th class="numeric">Diff (+ / -)</th><th class="numeric">Wall (ms)</th>
            <th class="numeric">Tokens</th>
          </tr></thead>
          <tbody>{"".join(trace_rows)}</tbody>
        </table>
      </div>
    </section>

    <section id="traces">
      <h2>完整 Patch Diff、Holdout 输出与 Turn-by-Turn 时间线（折叠）</h2>
      {"".join(detail_blocks)}
    </section>
    """
    return build_observability_html(
        title="Step 3: Real Multi-File Repo-Patch & Holdout Observability Report",
        subtitle=f"Endpoint: {report['endpoint']} | Generated: {report['generated_at']}",
        eyebrow="STEP 3 · REPO-PATCH BENCH",
        nav_links=[
            ("overview", "总览与对比"),
            ("explorer", "任务矩阵"),
            ("traces", "Diff 与时间线"),
        ],
        body_html=body,
    )


def save_repo_patch_report(
    report: dict[str, Any], output_dir: Path, *, stem: str = "step3_repo_patch_report"
) -> tuple[Path, Path, Path]:
    """Write Step 3 JSON, Markdown, and standalone HTML observability reports."""
    return write_observability_bundle(
        output_dir,
        stem,
        payload=report,
        markdown_text=render_repo_patch_markdown(report),
        html_text=render_repo_patch_html(report),
    )


__all__ = [
    "DEFAULT_REPO_PATCH_DIR",
    "REPO_PATCH_TOOLS",
    "RepoPatchTask",
    "WorkspaceToolSandbox",
    "discover_repo_patch_tasks",
    "render_repo_patch_html",
    "render_repo_patch_markdown",
    "run_repo_patch_benchmark",
    "run_repo_patch_task",
    "save_repo_patch_report",
]
