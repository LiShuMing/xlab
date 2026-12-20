"""End-to-end verification runner for labs/datus-lab.

Combines deterministic infrastructure probes (DB connectivity, FTS KB bootstrap,
MCP stdio handshake for codex/agy) with live ~/.env LLM_* queries captured by
an ephemeral loopback OTLP HTTP sink and verified against SQLite/CSV ground truth.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from datus_lab.config_render import default_render_options, render_agent_config
from datus_lab.cygnus_export import export_governance_csv
from datus_lab.env_loader import default_env_file, load_llm_env
from datus_lab.otlp_sink import OtlpLoopbackSink


def _git_head(repo: Path) -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
    except Exception:
        return "unknown"


def _child_env(env_file: Path | None) -> dict[str, str]:
    import os

    env = dict(os.environ)
    llm_vars = load_llm_env(env_file=env_file, base_environ=env)
    env.update(llm_vars)
    if "LLM_TIMEOUT" in llm_vars and "OPENAI_TIMEOUT" not in env:
        env["OPENAI_TIMEOUT"] = llm_vars["LLM_TIMEOUT"]
    return env


def parse_print_mode_jsonl(stdout_text: str) -> dict[str, Any]:
    """Parse MessagePayload JSONL emitted by `datus -p`."""
    payload_count = 0
    tool_names: list[str] = []
    text_chunks: list[str] = []
    errors: list[str] = []
    usage: dict[str, int] = {}

    for raw_line in stdout_text.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        payload_count += 1
        contents = item.get("content")
        if not isinstance(contents, list):
            continue
        for block in contents:
            if not isinstance(block, dict):
                continue
            btype = str(block.get("type") or "")
            payload = block.get("payload") if isinstance(block.get("payload"), dict) else {}
            if btype in {"call-tool", "tool-call", "tool_call", "action"}:
                name = (
                    payload.get("toolName")
                    or payload.get("tool_name")
                    or payload.get("name")
                    or payload.get("function_name")
                    or payload.get("action_type")
                )
                if isinstance(name, str) and name:
                    tool_names.append(name)
            elif btype == "usage":
                usage = {
                    key: int(payload.get(key, 0) or 0)
                    for key in (
                        "requests",
                        "input_tokens",
                        "output_tokens",
                        "total_tokens",
                        "cached_tokens",
                    )
                }
            elif btype in {"text", "markdown", "response", "final-answer"}:
                txt = payload.get("content") or payload.get("text") or payload.get("response")
                if isinstance(txt, str) and txt.strip():
                    text_chunks.append(txt.strip())
            elif btype == "error":
                err = payload.get("content") or payload.get("error") or str(payload)
                errors.append(str(err))

    return {
        "payload_count": payload_count,
        "tool_names": tool_names,
        "unique_tools": sorted(set(tool_names)),
        "usage": usage,
        "final_text": "\n\n".join(text_chunks),
        "errors": errors,
    }


def _california_ground_truth(datus_repo: Path) -> dict[str, Any]:
    db_path = (
        datus_repo / "datus" / "sample_data" / "california_schools" / "california_schools.sqlite"
    )
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT s.School, t.AvgScrMath "
            "FROM satscores t JOIN schools s ON t.cds = s.CDSCode "
            "WHERE t.AvgScrMath IS NOT NULL "
            "ORDER BY t.AvgScrMath DESC LIMIT 1"
        ).fetchone()
        top5 = conn.execute(
            "SELECT s.School, t.AvgScrMath "
            "FROM satscores t JOIN schools s ON t.cds = s.CDSCode "
            "WHERE t.AvgScrMath IS NOT NULL "
            "ORDER BY t.AvgScrMath DESC LIMIT 5"
        ).fetchall()
    return {
        "top_school": row[0] if row else "",
        "top_math_score": int(row[1]) if row and row[1] is not None else None,
        "top5_scores": [int(r[1]) for r in top5 if r[1] is not None],
    }


def check_db_connectivity(
    datus_repo: Path, config_path: Path, workspace_dir: Path, env: dict[str, str]
) -> dict[str, Any]:
    exe = datus_repo / ".venv" / "bin" / "datus-agent"
    results: dict[str, Any] = {}
    t0 = time.monotonic()
    for ds in ("california_schools", "duckdb_demo"):
        proc = subprocess.run(
            [str(exe), "check-db", "--config", str(config_path), "--datasource", ds],
            cwd=workspace_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        results[ds] = {
            "returncode": proc.returncode,
            "ok": proc.returncode == 0,
            "tail": (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-3:],
        }
    return {
        "passed": all(v["ok"] for v in results.values()),
        "elapsed_s": round(time.monotonic() - t0, 2),
        "datasources": results,
    }


def check_kb_fts_bootstrap(
    datus_repo: Path, config_path: Path, workspace_dir: Path, env: dict[str, str]
) -> dict[str, Any]:
    exe = datus_repo / ".venv" / "bin" / "datus-agent"
    t0 = time.monotonic()
    build_proc = subprocess.run(
        [
            str(exe),
            "bootstrap-kb",
            "--config",
            str(config_path),
            "--datasource",
            "california_schools",
            "--components",
            "metadata",
            "--kb_update_strategy",
            "overwrite",
        ],
        cwd=workspace_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    build_s = round(time.monotonic() - t0, 2)

    t1 = time.monotonic()
    check_proc = subprocess.run(
        [
            str(exe),
            "bootstrap-kb",
            "--config",
            str(config_path),
            "--datasource",
            "california_schools",
            "--components",
            "metadata",
            "--kb_update_strategy",
            "check",
        ],
        cwd=workspace_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    check_s = round(time.monotonic() - t1, 2)
    check_combined = (check_proc.stdout + "\n" + check_proc.stderr).strip()
    passed = build_proc.returncode == 0 and check_proc.returncode == 0
    return {
        "passed": passed,
        "build_elapsed_s": build_s,
        "check_elapsed_s": check_s,
        "build_rc": build_proc.returncode,
        "check_rc": check_proc.returncode,
        "check_output_tail": check_combined.splitlines()[-6:],
    }


def check_mcp_stdio_handshake(
    datus_repo: Path, config_path: Path, workspace_dir: Path, env: dict[str, str]
) -> dict[str, Any]:
    exe = datus_repo / ".venv" / "bin" / "datus-mcp"
    t0 = time.monotonic()
    proc = subprocess.Popen(
        [
            str(exe),
            "--config",
            str(config_path),
            "--datasource",
            "california_schools",
            "--transport",
            "stdio",
        ],
        cwd=workspace_dir,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    init_resp: dict[str, Any] | None = None
    tools_resp: dict[str, Any] | None = None
    stderr_tail: list[str] = []

    def _read_json_line(expected_id: int, deadline: float) -> dict[str, Any] | None:
        assert proc.stdout is not None
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                return None
            stripped = line.strip()
            if not stripped.startswith("{"):
                continue
            try:
                msg = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == expected_id:
                return msg
        return None

    try:
        assert proc.stdin is not None
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "datus-lab-e2e", "version": "0.1.0"},
            },
        }
        proc.stdin.write(json.dumps(init_req) + "\n")
        proc.stdin.flush()
        init_resp = _read_json_line(1, time.monotonic() + 30.0)

        if init_resp is not None:
            proc.stdin.write(
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
            )
            proc.stdin.write(
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n"
            )
            proc.stdin.flush()
            tools_resp = _read_json_line(2, time.monotonic() + 30.0)
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if proc.stderr:
            stderr_tail = proc.stderr.read().strip().splitlines()[-5:]

    tool_names = []
    if tools_resp and isinstance(tools_resp.get("result"), dict):
        for tool in tools_resp["result"].get("tools", []):
            if isinstance(tool, dict) and isinstance(tool.get("name"), str):
                tool_names.append(tool["name"])

    server_name = ""
    if init_resp and isinstance(init_resp.get("result"), dict):
        server_info = init_resp["result"].get("serverInfo")
        if isinstance(server_info, dict):
            server_name = str(server_info.get("name") or "")

    passed = bool(init_resp and tools_resp and len(tool_names) >= 5 and "list_tables" in tool_names)
    return {
        "passed": passed,
        "elapsed_s": round(time.monotonic() - t0, 2),
        "server_name": server_name,
        "tool_count": len(tool_names),
        "sample_tools": sorted(tool_names)[:15],
        "stderr_tail": stderr_tail,
    }


def _run_traced_print_query(
    *,
    datus_repo: Path,
    local_dir: Path,
    env: dict[str, str],
    datasource: str,
    prompt: str,
    kb_mode: str = "fts",
    permission_mode: str | None = None,
    timeout_s: int = 180,
) -> tuple[dict[str, Any], dict[str, Any]]:
    exe = datus_repo / ".venv" / "bin" / "datus"
    workspace_dir = local_dir / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)

    with OtlpLoopbackSink(expected_service="datus-agent-lab") as sink:
        cfg_path = render_agent_config(
            default_render_options(
                datus_repo=datus_repo,
                local_dir=local_dir,
                kb_mode=kb_mode,
                otlp_enabled=True,
                otlp_endpoint=sink.endpoint,
            ),
            output_path=local_dir / "conf" / "agent.e2e.yml",
        )
        argv = [str(exe), "--config", str(cfg_path), "--datasource", datasource]
        if permission_mode:
            argv.extend(["--permission-mode", permission_mode])
        argv.extend(["-p", prompt])

        t0 = time.monotonic()
        proc = subprocess.run(
            argv,
            cwd=workspace_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_s,
        )
        elapsed_s = round(time.monotonic() - t0, 2)
        parsed = parse_print_mode_jsonl(proc.stdout)
        otlp_summary = sink.summary()

    return (
        {
            "returncode": proc.returncode,
            "elapsed_s": elapsed_s,
            "payload_count": parsed["payload_count"],
            "tool_calls_count": len(parsed["tool_names"]),
            "unique_tools": parsed["unique_tools"],
            "usage": parsed["usage"],
            "errors": parsed["errors"],
            "final_text_preview": parsed["final_text"][:800],
            "final_text": parsed["final_text"],
            "stderr_tail": proc.stderr.strip().splitlines()[-8:],
        },
        otlp_summary,
    )


def check_live_sql_and_otlp(
    datus_repo: Path, local_dir: Path, env: dict[str, str]
) -> dict[str, Any]:
    truth = _california_ground_truth(datus_repo)
    prompt = (
        "Query the california_schools database to find the top 5 schools with the highest "
        "average SAT math score (AvgScrMath). Return the exact school names, their exact integer "
        "AvgScrMath scores, and the SQL query used."
    )
    run_info, otlp = _run_traced_print_query(
        datus_repo=datus_repo,
        local_dir=local_dir,
        env=env,
        datasource="california_schools",
        prompt=prompt,
        kb_mode="fts",
    )
    final_text = run_info.pop("final_text")
    score_matched = (
        truth["top_math_score"] is not None and str(truth["top_math_score"]) in final_text
    )
    school_matched = bool(truth["top_school"]) and (
        truth["top_school"].lower() in final_text.lower()
        or truth["top_school"].split()[0].lower() in final_text.lower()
    )
    otlp_ok = otlp["requests"] >= 1 and otlp["total_decoded_bytes"] > 0
    passed = run_info["returncode"] == 0 and score_matched and school_matched and otlp_ok
    return {
        "passed": passed,
        "ground_truth": truth,
        "score_matched": score_matched,
        "school_matched": school_matched,
        "otlp": otlp,
        **run_info,
    }


def check_live_cygnus_duckdb(
    datus_repo: Path,
    local_dir: Path,
    cygnus_repo: Path | None,
    env: dict[str, str],
    *,
    synthetic: bool = False,
) -> dict[str, Any]:
    use_synthetic = (
        synthetic
        or cygnus_repo is None
        or not (cygnus_repo / "catalog" / "collections.json").is_file()
    )
    export_res = export_governance_csv(
        local_dir=local_dir,
        cygnus_repo=None if use_synthetic else cygnus_repo,
        synthetic=use_synthetic,
    )
    prompt = (
        "Use load_file_as_table to load cygnus_catalog.csv, then run read-only SQL against "
        "datasource='local_files' to report: (1) exact total row count, (2) exact count of rows "
        "where technical_verification = 'not-performed', and (3) counts grouped by kind. "
        "State the exact integers clearly."
    )
    run_info, otlp = _run_traced_print_query(
        datus_repo=datus_repo,
        local_dir=local_dir,
        env=env,
        datasource="duckdb_demo",
        prompt=prompt,
        kb_mode="fts",
    )
    final_text = run_info.pop("final_text")
    total_matched = str(export_res.row_count) in final_text
    unverified_matched = str(export_res.unverified_count) in final_text
    used_file_loader = "load_file_as_table" in run_info["unique_tools"]
    otlp_ok = otlp["requests"] >= 1
    passed = (
        run_info["returncode"] == 0
        and used_file_loader
        and total_matched
        and unverified_matched
        and otlp_ok
    )
    return {
        "passed": passed,
        "source_mode": export_res.source_mode,
        "ground_truth": {
            "total_items": export_res.row_count,
            "unverified_items": export_res.unverified_count,
            "by_kind": export_res.summary["by_kind"],
        },
        "used_file_loader": used_file_loader,
        "total_matched": total_matched,
        "unverified_matched": unverified_matched,
        "otlp": otlp,
        **run_info,
    }


def check_live_visual_report(
    datus_repo: Path,
    local_dir: Path,
    env: dict[str, str],
) -> dict[str, Any]:
    reports_root = local_dir / "workspace" / "reports"
    before = set(reports_root.rglob("*")) if reports_root.exists() else set()
    prompt = (
        "Load cygnus_catalog.csv with load_file_as_table and generate a concise interactive visual "
        "report (slug: cygnus_governance_audit) showing total items, unverified ratio, and counts "
        "by kind and topic. @Agent gen_visual_report"
    )
    run_info, otlp = _run_traced_print_query(
        datus_repo=datus_repo,
        local_dir=local_dir,
        env=env,
        datasource="duckdb_demo",
        prompt=prompt,
        kb_mode="fts",
        permission_mode="auto",
        timeout_s=240,
    )
    run_info.pop("final_text")
    after = set(reports_root.rglob("*")) if reports_root.exists() else set()
    created_files = sorted(
        str(p.relative_to(local_dir / "workspace")) for p in (after - before) if p.is_file()
    )
    passed = run_info["returncode"] == 0 and len(created_files) > 0
    return {
        "passed": passed,
        "created_artifact_count": len(created_files),
        "created_artifacts": created_files[:20],
        "otlp": otlp,
        **run_info,
    }


def render_e2e_markdown(payload: dict[str, Any]) -> str:
    """Format E2E evidence payload as a concise Markdown report."""
    lines = [
        "# Datus-Agent E2E 实测报告",
        "",
        f"- **生成时间 (UTC)**：`{payload['generated_at_utc']}`",
        f"- **Datus Commit**：`{payload['datus_commit']}`",
        f"- **总体结果**：`{'PASS' if payload['all_passed'] else 'FAIL'}`",
        "",
        "| E2E 用例 | 状态 | 耗时 (s) | 核心证据 |",
        "| --- | --- | --- | --- |",
    ]
    cases = payload["cases"]
    if "db_connectivity" in cases:
        c = cases["db_connectivity"]
        lines.append(
            f"| DB 连通性 (`check-db`) | `{'PASS' if c['passed'] else 'FAIL'}` | {c['elapsed_s']} | "
            f"california_schools={c['datasources']['california_schools']['ok']}, "
            f"duckdb_demo={c['datasources']['duckdb_demo']['ok']} |"
        )
    if "kb_fts_bootstrap" in cases:
        c = cases["kb_fts_bootstrap"]
        lines.append(
            f"| FTS 元数据建库与校验 (`bootstrap-kb`) | `{'PASS' if c['passed'] else 'FAIL'}` | "
            f"{c['build_elapsed_s']} + {c['check_elapsed_s']} | build_rc={c['build_rc']}, check_rc={c['check_rc']} |"
        )
    if "mcp_stdio_handshake" in cases:
        c = cases["mcp_stdio_handshake"]
        lines.append(
            f"| MCP stdio 协议握手 (`datus-mcp`) | `{'PASS' if c['passed'] else 'FAIL'}` | {c['elapsed_s']} | "
            f"server=`{c['server_name']}`, 暴露工具数={c['tool_count']} |"
        )
    if "live_sql_and_otlp" in cases:
        c = cases["live_sql_and_otlp"]
        tokens = c.get("usage", {}).get("total_tokens", 0)
        lines.append(
            f"| 实测取数 + OTLP 链路 (`california_schools`) | `{'PASS' if c['passed'] else 'FAIL'}` | {c['elapsed_s']} | "
            f"tools={c['tool_calls_count']} ({','.join(c['unique_tools'])}), tokens={tokens}, "
            f"真值分命中={c['score_matched']}, OTLP 批次={c['otlp']['requests']} ({c['otlp']['total_decoded_bytes']}B) |"
        )
    if "live_cygnus_duckdb" in cases:
        c = cases["live_cygnus_duckdb"]
        tokens = c.get("usage", {}).get("total_tokens", 0)
        lines.append(
            f"| Cygnus 脱敏 CSV → DuckDB 懒视图 | `{'PASS' if c['passed'] else 'FAIL'}` | {c['elapsed_s']} | "
            f"load_file={c['used_file_loader']}, tools={c['tool_calls_count']}, tokens={tokens}, "
            f"总数命中={c['total_matched']} ({c['ground_truth']['total_items']}), "
            f"未核验命中={c['unverified_matched']} ({c['ground_truth']['unverified_items']}), "
            f"OTLP 批次={c['otlp']['requests']} |"
        )
    if "live_visual_report" in cases:
        c = cases["live_visual_report"]
        lines.append(
            f"| 离线可视化报告生成 (`gen_visual_report`) | `{'PASS' if c['passed'] else 'FAIL'}` | {c['elapsed_s']} | "
            f"产出文件数={c['created_artifact_count']}, OTLP 批次={c['otlp']['requests']} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_e2e_suite(
    *,
    datus_repo: Path,
    local_dir: Path,
    cygnus_repo: Path | None = None,
    env_file: Path | None = None,
    include_live_llm: bool = True,
    include_visual_report: bool = False,
    synthetic_cygnus: bool = False,
) -> dict[str, Any]:
    """Run the full E2E verification pipeline and write reports to .local/evidence/."""
    resolved_local = local_dir.resolve()
    workspace_dir = resolved_local / "workspace"
    evidence_dir = resolved_local / "evidence"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    env = _child_env(env_file or default_env_file())
    fts_cfg = render_agent_config(
        default_render_options(
            datus_repo=datus_repo,
            local_dir=resolved_local,
            kb_mode="fts",
            otlp_enabled=False,
        ),
        output_path=resolved_local / "conf" / "agent.fts.yml",
    )

    cases: dict[str, Any] = {}
    cases["db_connectivity"] = check_db_connectivity(datus_repo, fts_cfg, workspace_dir, env)
    cases["kb_fts_bootstrap"] = check_kb_fts_bootstrap(datus_repo, fts_cfg, workspace_dir, env)
    cases["mcp_stdio_handshake"] = check_mcp_stdio_handshake(
        datus_repo, fts_cfg, workspace_dir, env
    )

    if include_live_llm:
        cases["live_sql_and_otlp"] = check_live_sql_and_otlp(datus_repo, resolved_local, env)
        cases["live_cygnus_duckdb"] = check_live_cygnus_duckdb(
            datus_repo,
            resolved_local,
            cygnus_repo,
            env,
            synthetic=synthetic_cygnus,
        )
        if include_visual_report:
            cases["live_visual_report"] = check_live_visual_report(datus_repo, resolved_local, env)

    payload: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "datus_commit": _git_head(datus_repo),
        "include_live_llm": include_live_llm,
        "include_visual_report": include_visual_report,
        "all_passed": all(bool(case.get("passed")) for case in cases.values()),
        "cases": cases,
    }

    json_path = evidence_dir / "e2e-report.json"
    md_path = evidence_dir / "e2e-report.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_e2e_markdown(payload), encoding="utf-8")
    payload["json_report"] = str(json_path)
    payload["markdown_report"] = str(md_path)
    return payload
