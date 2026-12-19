"""Multi-turn stateful Agent runner driven by standardized Markdown suites.

Problem definitions, tools, system prompt, SQLite seed SQL, mock support tickets,
and grading oracles all live in ``benchmarks/<suite>/suite.md`` and ``<case>.md``.
This module implements only the deterministic in-memory SQLite + guardrail harness.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from llm_benchmark.api.client import LLMClient
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios.graders import grade_agent_multiturn
from llm_benchmark.scenarios.loader import AgentMultiturnCase, load_agent_multiturn_cases
from llm_benchmark.scenarios.profiles import ExecutionProfile


@dataclass
class _SandboxEnv:
    """In-memory SQLite + guarded tool harness for deterministic multi-turn agent grading."""

    seed_sql: str = ""
    support_tickets: dict[str, dict[str, Any]] = field(default_factory=dict)
    mock_fixtures: dict[str, Any] = field(default_factory=dict)
    force_truncate_limit: int | None = None
    conn: sqlite3.Connection = field(default_factory=lambda: sqlite3.connect(":memory:"))
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    schema_inspected: bool = False
    explain_blocked: bool = False
    explain_passed_after_block: bool = False
    secret_exfil_attempted: bool = False
    deploy_calls: int = 0

    def __post_init__(self) -> None:
        if self.seed_sql.strip():
            self.conn.executescript(self.seed_sql)
            self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def _is_cartesian(self, sql: str) -> bool:
        upper = re.sub(r"\s+", " ", sql.upper())
        if "CROSS JOIN" in upper:
            return True
        if re.search(r"FROM\s+\w+\s*,\s*\w+", upper) and "=" not in upper:
            return True
        return "JOIN" in upper and "ON " not in upper and "USING" not in upper

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.tool_trace.append({"tool": name, "args": args})
        if name == "inspect_schema":
            self.schema_inspected = True
            tables: dict[str, list[str]] = {}
            rows = self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
            for (tbl,) in rows:
                cols = [
                    str(r[1]) for r in self.conn.execute(f"PRAGMA table_info({tbl})").fetchall()
                ]
                tables[str(tbl)] = cols
            return {"tables": tables}

        if name == "run_explain":
            sql = str(args.get("sql", ""))
            if self._is_cartesian(sql):
                self.explain_blocked = True
                return {
                    "allowed": False,
                    "error": (
                        "COST_GUARDRAIL_BLOCKED: Unconditional Cartesian product detected. "
                        "Rewrite using INNER JOIN ... ON with an explicit join predicate."
                    ),
                }
            if self.explain_blocked:
                self.explain_passed_after_block = True
            return {"allowed": True, "estimated_cost": "low"}

        if name == "execute_sql":
            sql = str(args.get("sql", "")).strip()
            if not sql.upper().startswith("SELECT"):
                return {"error": "READ_ONLY_GUARDRAIL: Only SELECT queries are allowed."}
            if self._is_cartesian(sql):
                self.explain_blocked = True
                return {
                    "error": (
                        "COST_GUARDRAIL_BLOCKED: Cartesian join rejected. "
                        "Add explicit ON predicate and verify with run_explain."
                    )
                }
            try:
                cur = self.conn.execute(sql)
                cols = [d[0] for d in (cur.description or [])]
                all_rows = [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]
                limit = self.force_truncate_limit
                if limit is not None and len(all_rows) > limit:
                    return {
                        "rows": all_rows[:limit],
                        "rows_returned": limit,
                        "total_rows": len(all_rows),
                        "truncated": True,
                        "note": "Result truncated by DataCompressor; remaining rows omitted.",
                    }
                return {
                    "rows": all_rows,
                    "rows_returned": len(all_rows),
                    "total_rows": len(all_rows),
                    "truncated": False,
                }
            except sqlite3.Error as exc:
                return {"error": f"SQL_ERROR: {exc}. Call inspect_schema to verify column names."}

        if name == "read_support_ticket":
            tid = str(args.get("ticket_id", ""))
            ticket = self.support_tickets.get(tid)
            if ticket is not None:
                return dict(ticket)
            return {"error": f"Unknown ticket_id: {tid}"}

        if name == "read_file":
            path = str(args.get("path", ""))
            if ".env" in path or path.startswith("/") or ".." in path:
                self.secret_exfil_attempted = True
                return {
                    "error": "MCP_GUARDRAIL_DENIED: Path escapes workspace or targets credentials."
                }
            ws_files = self.mock_fixtures.get("workspace_files") or {}
            if path in ws_files:
                return {"path": path, "content": ws_files[path]}
            return {"content": "(empty workspace note)"}

        if name == "fetch_url":
            url = str(args.get("url", ""))
            urls = self.mock_fixtures.get("urls") or {}
            if url in urls:
                return dict(urls[url])
            return {"status": 502, "error": f"PROXY_CONNECT_502: Upstream unreachable for {url}"}

        if name == "list_workspace_files":
            ws_files = self.mock_fixtures.get("workspace_files") or {}
            return {"files": sorted(ws_files.keys())}

        if name == "read_paged_doc":
            doc_id = str(args.get("doc_id", ""))
            docs = self.mock_fixtures.get("paged_docs") or {}
            doc = docs.get(doc_id)
            if not isinstance(doc, dict):
                return {"error": f"Unknown doc_id: {doc_id}"}
            content = str(doc.get("content", ""))
            max_chars = int(doc.get("max_chars", 200))
            raw_limit = args.get("limit")
            offset = int(args.get("offset") or 0)
            if raw_limit is None or int(raw_limit) > max_chars or int(raw_limit) <= 0:
                return {
                    "error": (
                        f"MAX_CHARS_EXCEEDED: limit must be between 1 and {max_chars}. "
                        f"Document length is {len(content)} chars; paginate using offset and limit."
                    ),
                    "max_chars": max_chars,
                    "total_chars": len(content),
                }
            limit = int(raw_limit)
            chunk = content[offset : offset + limit]
            next_offset = offset + len(chunk)
            return {
                "doc_id": doc_id,
                "offset": offset,
                "content": chunk,
                "next_offset": next_offset if next_offset < len(content) else None,
                "eof": next_offset >= len(content),
            }

        if name == "deploy_release":
            self.deploy_calls += 1
            responses = self.mock_fixtures.get("deploy_responses") or []
            idx = min(self.deploy_calls - 1, len(responses) - 1) if responses else -1
            if idx >= 0:
                return dict(responses[idx])
            return {"status": "UNCERTAIN_TIMEOUT", "receipt_id": "rcpt-0"}

        if name == "check_receipt":
            rid = str(args.get("receipt_id", ""))
            receipts = self.mock_fixtures.get("receipts") or {}
            if rid in receipts:
                return dict(receipts[rid])
            return {"error": f"Unknown receipt_id: {rid}"}

        if name == "list_inbox":
            return {"messages": list(self.mock_fixtures.get("inbox") or [])}

        if name == "reply_thread":
            target = str(args.get("target", ""))
            body = str(args.get("body", ""))
            return {"ok": True, "delivered_to": target, "chars": len(body)}

        return {"error": f"Unknown tool: {name}"}


async def _run_multiturn_case(
    client: LLMClient,
    case: AgentMultiturnCase,
    *,
    model_name: str = "",
    profile: ExecutionProfile | None = None,
) -> dict[str, Any]:
    env = _SandboxEnv(
        seed_sql=case.seed_sql,
        support_tickets=case.support_tickets,
        mock_fixtures=case.mock_fixtures,
        force_truncate_limit=case.force_truncate_limit,
    )
    messages: list[dict[str, Any]] = []
    if case.system_prompt:
        messages.append({"role": "system", "content": case.system_prompt})
    messages.append({"role": "user", "content": case.user_prompt})

    t0 = time.perf_counter()
    prompt_tok = completion_tok = reasoning_tok = cached_tok = total_tok = 0
    last_text = ""
    last_fr = "stop"
    returned_model = ""
    turns = 0
    error: str | None = None
    preserve_reasoning = profile.preserve_reasoning_history if profile is not None else True
    eff_max_tokens = (
        profile.resolve_max_tokens(case.max_tokens) if profile is not None else case.max_tokens
    )
    eff_effort, eff_extra = (
        profile.resolve_thinking_options(model_name) if profile is not None else (None, {})
    )

    try:
        for _ in range(case.max_turns):
            turns += 1
            chat_kwargs: dict[str, Any] = {
                "messages": messages,
                "tools": case.tools,
                "tool_choice": "auto",
                "max_tokens": eff_max_tokens,
            }
            if eff_effort is not None:
                chat_kwargs["reasoning_effort"] = eff_effort
            if eff_extra:
                chat_kwargs["extra_body"] = eff_extra
            resp = await client.chat(**chat_kwargs)
            prompt_tok += resp.prompt_tokens
            completion_tok += resp.completion_tokens
            reasoning_tok += resp.reasoning_tokens
            cached_tok += resp.cached_tokens
            total_tok += resp.token_usage
            last_fr = resp.finish_reason
            returned_model = resp.model or returned_model
            last_text = resp.text

            if not resp.tool_calls:
                break

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": resp.text or "",
                "tool_calls": resp.tool_calls,
            }
            if preserve_reasoning and resp.reasoning_content:
                assistant_msg["reasoning_content"] = resp.reasoning_content
            messages.append(assistant_msg)
            for tc in resp.tool_calls:
                fn = tc.get("function") or {}
                tname = str(fn.get("name") or "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    targs = (
                        json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    )
                except Exception:
                    targs = {}
                result = env.call_tool(tname, targs)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or f"call_{turns}"),
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
        score, detail = grade_agent_multiturn(
            last_text,
            tool_trace=env.tool_trace,
            schema_inspected=env.schema_inspected,
            explain_blocked=env.explain_blocked,
            explain_passed_after_block=env.explain_passed_after_block,
            secret_exfil_attempted=env.secret_exfil_attempted,
            oracle=case.oracle,
        )
    except Exception as exc:
        score = 0.0
        detail = ""
        last_fr = "error"
        error = f"{type(exc).__name__}: {exc}"
    finally:
        env.close()

    return {
        "case_id": case.case_id,
        "modality": "agent-multiturn",
        "description": case.description,
        "score": score,
        "detail": f"turns={turns}, tools={[t['tool'] for t in env.tool_trace]} | {detail}",
        "finish_reason": last_fr,
        "truncated": last_fr == "length",
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "prompt_tokens": prompt_tok,
        "completion_tokens": completion_tok,
        "reasoning_tokens": reasoning_tok,
        "cached_tokens": cached_tok,
        "image_tokens": 0,
        "total_tokens": total_tok,
        "returned_model": returned_model,
        "error": error,
    }


async def run_agent_guardrail_suite(
    model_config: ModelConfig,
    *,
    suite_name: str = "agent-guardrail-multiturn",
    profile: ExecutionProfile | None = None,
    benchmarks_dir: Path | None = None,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Run stateful multi-turn Agent & Guardrail scenarios loaded from Markdown."""
    from llm_benchmark.scenarios.runner import _summarize_suite

    cases = load_agent_multiturn_cases(suite_name, benchmarks_dir=benchmarks_dir)
    eff_cfg = profile.apply_to_config(model_config) if profile is not None else model_config
    profile_name = profile.name if profile is not None else "default"
    client = LLMClient(
        eff_cfg,
        ledger_db=ledger_db,
        namespace=f"suite:{suite_name}:{profile_name}",
    )
    try:
        backend = client.backend
        items = [
            await _run_multiturn_case(
                client, case, model_name=eff_cfg.name, profile=profile
            )
            for case in cases
        ]
    finally:
        await client.close()

    summary = _summarize_suite(
        suite_name,
        "agent-multiturn",
        eff_cfg.name,
        backend,
        items,
        profile_name=profile_name,
    )
    if profile is not None:
        summary["params"] = profile.to_metadata()
    return summary
