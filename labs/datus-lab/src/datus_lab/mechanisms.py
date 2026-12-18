"""Stage 2 deterministic verification of Datus-agent LLM <-> Data mechanisms.

Executes self-contained probes inside $DATUS_REPO/.venv without making external
LLM or network calls, and writes structured JSON + Markdown evidence under
.local/evidence/.
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_PROBE_SCRIPT = r"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pyarrow as pa

from datus.agent.node.configurable_scope import ConfigurableScope
from datus.schemas.agent_models import ScopedContext
from datus.schemas.agent_spec import AgentSpec
from datus.tools.func_tool.bash_sandbox import (
    SandboxSettings,
    build_policy,
    detect_mechanism,
    strict_env,
    wrap_argv,
)
from datus.tools.sql_guard import (
    MAX_ESTIMATED_ROWS,
    build_oversize_message,
    estimate_rows_from_explain,
)
from datus.utils.compress_utils import DataCompressor
from datus.utils.exceptions import DatusException

probe_root = Path(sys.argv[1]).resolve()
results = {}


def check_sql_guard() -> dict:
    # 1. Verify documented parser contracts across engines.
    pg_est = estimate_rows_from_explain("postgres", ["Hash Join (cost=0.0..1.0 rows=80000000 width=8)"])
    sr_est = estimate_rows_from_explain("starrocks", ["1:NESTLOOP JOIN  cardinality: 9000000000"])
    mysql_est = estimate_rows_from_explain("mysql", [{"table": "a", "rows": 100000}, {"table": "b", "rows": 100000}])
    duck_legacy_est = estimate_rows_from_explain("duckdb", ["CROSS_PRODUCT  EC: 100000000"])
    msg = build_oversize_message(sr_est or 0, MAX_ESTIMATED_ROWS)
    contract_passed = (
        pg_est == 80_000_000
        and sr_est == 9_000_000_000
        and mysql_est == 10_000_000_000
        and duck_legacy_est == 100_000_000
        and "CROSS JOIN" in msg
    )

    # 2. Live DuckDB EXPLAIN probe against the installed duckdb package.
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE t_left AS SELECT i AS id, 'left_' || i AS payload FROM range(10000) tbl(i)")
    conn.execute("CREATE TABLE t_right AS SELECT i AS id, 'right_' || i AS payload FROM range(10000) tbl(i)")

    safe_sql = (
        "EXPLAIN SELECT l.id, COUNT(*) AS cnt "
        "FROM t_left l JOIN t_right r ON l.id = r.id GROUP BY l.id"
    )
    bad_sql = "EXPLAIN SELECT l.id % 10, COUNT(*) FROM t_left l CROSS JOIN t_right r GROUP BY 1"

    safe_rows = conn.execute(safe_sql).fetchall()
    bad_rows = conn.execute(bad_sql).fetchall()

    safe_est = estimate_rows_from_explain("duckdb", safe_rows)
    bad_est = estimate_rows_from_explain("duckdb", bad_rows)
    bad_plan_text = "\n".join(str(r[1]) for r in bad_rows if len(r) > 1)
    emits_tilde_rows = "~100,000,000 rows" in bad_plan_text
    live_duckdb_parsed = (
        safe_est is not None
        and safe_est < MAX_ESTIMATED_ROWS
        and bad_est is not None
        and bad_est > MAX_ESTIMATED_ROWS
    )

    return {
        "passed": contract_passed,
        "contract_passed": contract_passed,
        "live_duckdb_parsed": live_duckdb_parsed,
        "live_duckdb_version": duckdb.__version__,
        "live_duckdb_emits_tilde_rows": emits_tilde_rows,
        "ceiling_rows": MAX_ESTIMATED_ROWS,
        "contract_estimates": {
            "postgres": pg_est,
            "starrocks": sr_est,
            "mysql": mysql_est,
            "duckdb_legacy_ec": duck_legacy_est,
        },
        "safe_join_estimated_rows": safe_est,
        "cartesian_join_estimated_rows": bad_est,
        "rejection_preview": msg.splitlines()[0],
    }


def check_data_compressor() -> dict:
    compressor = DataCompressor(token_threshold=180, output_format="csv")

    small_table = pa.table({"id": [1, 2, 3, 4, 5], "name": ["a", "b", "c", "d", "e"], "score": [10, 20, 30, 40, 50]})
    small_res = compressor.compress(small_table)

    large_cols = {
        "order_id": list(range(500)),
        "created_at": [f"2026-12-{(i % 28) + 1:02d}" for i in range(500)],
    }
    for col_idx in range(20):
        large_cols[f"metric_col_{col_idx:02d}"] = [f"val_{col_idx}_{row}_" + ("x" * 18) for row in range(500)]
    large_table = pa.table(large_cols)
    large_res = compressor.compress(large_table)

    passed = (
        small_res["is_compressed"] is False
        and small_res["compression_type"] == "none"
        and large_res["is_compressed"] is True
        and large_res["original_rows"] == 500
        and large_res["compression_type"] in {"rows", "rows_and_columns"}
        and "..." in large_res["compressed_data"]
    )
    return {
        "passed": passed,
        "small_result": {
            "is_compressed": small_res["is_compressed"],
            "compression_type": small_res["compression_type"],
            "original_rows": small_res["original_rows"],
        },
        "large_result": {
            "is_compressed": large_res["is_compressed"],
            "compression_type": large_res["compression_type"],
            "original_rows": large_res["original_rows"],
            "original_column_count": len(large_res["original_columns"]),
            "removed_column_count": len(large_res["removed_columns"]),
            "compressed_chars": len(large_res["compressed_data"]),
        },
    }


def check_bash_sandbox() -> dict:
    mechanism = detect_mechanism()
    ws_dir = probe_root / "sandbox_ws"
    outside_dir = probe_root / "sandbox_outside"
    for target in (ws_dir, outside_dir):
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True, exist_ok=True)

    outside_secret = outside_dir / "secret_probe.txt"
    outside_secret.write_text("probe-outside-token\n", encoding="utf-8")
    outside_write_target = outside_dir / "escaped_write.txt"

    filtered_env = strict_env(
        {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(ws_dir),
            "LANG": "en_US.UTF-8",
            "OPENAI_API_KEY": "sk-synthetic-probe",
            "ANTHROPIC_API_KEY": "ant-synthetic-probe",
        }
    )
    secret_stripped = (
        "OPENAI_API_KEY" not in filtered_env
        and "ANTHROPIC_API_KEY" not in filtered_env
        and "PATH" in filtered_env
    )

    if mechanism is None:
        return {
            "passed": False,
            "mechanism": None,
            "secret_stripped": secret_stripped,
            "error": "No OS sandbox mechanism detected on this host",
        }

    settings = SandboxSettings(enabled=True, mode="strict", deny_network=False)
    policy = build_policy(settings, workspace_root=ws_dir)

    inside_cmd = wrap_argv(["/bin/sh", "-c", "echo ok > inside.txt && cat inside.txt"], policy)
    inside_proc = subprocess.run(inside_cmd, cwd=ws_dir, env=filtered_env, capture_output=True, text=True, timeout=10)

    read_out_cmd = wrap_argv(["/bin/sh", "-c", f"cat '{outside_secret}'"], policy)
    read_out_proc = subprocess.run(read_out_cmd, cwd=ws_dir, env=filtered_env, capture_output=True, text=True, timeout=10)

    write_out_cmd = wrap_argv(["/bin/sh", "-c", f"echo blocked > '{outside_write_target}'"], policy)
    write_out_proc = subprocess.run(write_out_cmd, cwd=ws_dir, env=filtered_env, capture_output=True, text=True, timeout=10)

    inside_write_ok = inside_proc.returncode == 0 and inside_proc.stdout.strip() == "ok"
    outside_read_blocked = read_out_proc.returncode != 0 and "probe-outside-token" not in read_out_proc.stdout
    outside_write_blocked = write_out_proc.returncode != 0 and not outside_write_target.exists()

    passed = secret_stripped and inside_write_ok and outside_read_blocked and outside_write_blocked
    return {
        "passed": passed,
        "mechanism": mechanism,
        "secret_stripped": secret_stripped,
        "inside_write_ok": inside_write_ok,
        "outside_read_blocked": outside_read_blocked,
        "outside_write_blocked": outside_write_blocked,
    }


def check_scoped_context() -> dict:
    scope_ws = probe_root / "scope_ws"
    scope_ws.mkdir(parents=True, exist_ok=True)

    class FakeConfig:
        def __init__(self):
            self.project_root = str(scope_ws)
            self.current_datasource = "sales_db"
            self.services = SimpleNamespace(datasources={"sales_db": object(), "analytics_db": object()})
            self.agentic_nodes = {
                "analyst_bot": {
                    "scoped_context": {
                        "datasource": "sales_db",
                        "tables_by_datasource": {"sales_db": "orders,customers,payments"},
                        "project_files": ["reports/*.md", "knowledge/*.md"],
                    }
                }
            }
            self.workflow_permission_profile = "normal"
            self.active_profile_name = "normal"

        def sub_agent_config(self, name: str):
            return self.agentic_nodes.get(name)

    narrow_spec = AgentSpec(
        name="analyst_bot",
        description="Narrowed child scope",
        tools=["db_tools.list_tables"],
        scoped_context=ScopedContext(
            datasource="sales_db",
            tables_by_datasource={"sales_db": "orders,customers"},
            project_files=["reports/*.md"],
        ),
    )
    scoped = ConfigurableScope(narrow_spec, FakeConfig())
    narrowed_tables = scoped._base.tables_by_datasource.get("sales_db")

    escalate_spec = AgentSpec(
        name="analyst_bot",
        description="Attempt to access undeclared datasource",
        tools=["db_tools.list_tables"],
        scoped_context=ScopedContext(
            datasource="finance_db",
            tables_by_datasource={"finance_db": "payroll"},
        ),
    )
    escalation_blocked = False
    escalation_error = ""
    try:
        ConfigurableScope(escalate_spec, FakeConfig())
    except DatusException as exc:
        escalation_blocked = True
        escalation_error = str(exc)

    passed = (
        scoped.declared_datasources == ("sales_db",)
        and narrowed_tables == "orders,customers"
        and escalation_blocked
    )
    return {
        "passed": passed,
        "declared_datasources": list(scoped.declared_datasources),
        "narrowed_tables": narrowed_tables,
        "escalation_blocked": escalation_blocked,
        "escalation_error": escalation_error,
    }


results["sql_guard"] = check_sql_guard()
results["data_compressor"] = check_data_compressor()
results["bash_sandbox"] = check_bash_sandbox()
results["scoped_context"] = check_scoped_context()
results["all_passed"] = all(item["passed"] for item in results.values())
print(json.dumps(results, ensure_ascii=False))
"""


def datus_venv_python(datus_repo: Path) -> Path:
    """Return the Python interpreter inside $DATUS_REPO/.venv."""
    return datus_repo.resolve() / ".venv" / "bin" / "python"


def _git_head(repo: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        return out.strip()
    except Exception:
        return "unknown"


def render_markdown_report(payload: dict[str, Any]) -> str:
    """Format mechanism verification results as a concise Markdown evidence report."""
    lines = [
        "# Datus-Agent Stage 2 机制核验报告",
        "",
        f"- **生成时间 (UTC)**：`{payload['generated_at_utc']}`",
        f"- **Datus Commit**：`{payload['datus_commit']}`",
        f"- **总体结果**：`{'PASS' if payload['all_passed'] else 'FAIL'}`",
        "",
        "| 机制 | 状态 | 关键证据 |",
        "| --- | --- | --- |",
    ]
    checks = payload["checks"]
    sql_guard = checks["sql_guard"]
    duck_drift = (
        f"DuckDB {sql_guard.get('live_duckdb_version', '?')} 实测返回 `None`（格式已变为 `~100,000,000 rows`，触发上游正则漂移）"
        if not sql_guard.get("live_duckdb_parsed", True)
        else f"DuckDB 实测正常 JOIN={sql_guard['safe_join_estimated_rows']} / 笛卡尔积={sql_guard['cartesian_join_estimated_rows']}"
    )
    lines.append(
        "| EXPLAIN 成本熔断 (`sql_guard`) | "
        f"`{'PASS' if sql_guard['passed'] else 'FAIL'}` | "
        f"PG/StarRocks/MySQL/Legacy-DuckDB 契约全过（上限 {sql_guard['ceiling_rows']}）；{duck_drift} |"
    )
    comp = checks["data_compressor"]
    large = comp["large_result"]
    lines.append(
        "| 结果三维压缩 (`DataCompressor`) | "
        f"`{'PASS' if comp['passed'] else 'FAIL'}` | "
        f"500×{large['original_column_count']} → `{large['compression_type']}`，"
        f"裁剪 {large['removed_column_count']} 列，输出 {large['compressed_chars']} 字符 |"
    )
    sandbox = checks["bash_sandbox"]
    lines.append(
        "| OS 级 Bash 沙箱 (`bash_sandbox`) | "
        f"`{'PASS' if sandbox['passed'] else 'FAIL'}` | "
        f"mechanism=`{sandbox.get('mechanism')}`，"
        f"越界读拦截=`{sandbox.get('outside_read_blocked')}`，"
        f"越界写拦截=`{sandbox.get('outside_write_blocked')}`，"
        f"凭据过滤=`{sandbox.get('secret_stripped')}` |"
    )
    scope = checks["scoped_context"]
    lines.append(
        "| Subagent 作用域隔离 (`ConfigurableScope`) | "
        f"`{'PASS' if scope['passed'] else 'FAIL'}` | "
        f"交集表=`{scope['narrowed_tables']}`，越权数据源拦截=`{scope['escalation_blocked']}` |"
    )
    lines.append("")
    return "\n".join(lines)


def run_mechanism_verification(*, datus_repo: Path, local_dir: Path) -> dict[str, Any]:
    """Run all Stage 2 mechanism probes in $DATUS_REPO/.venv and write evidence."""
    py = datus_venv_python(datus_repo)
    if not py.is_file():
        raise FileNotFoundError(
            f"Datus virtualenv interpreter not found at {py}. Run `make setup-datus` first."
        )

    resolved_local = local_dir.resolve()
    probe_root = resolved_local / "probes"
    evidence_dir = resolved_local / "evidence"
    probe_root.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    proc = subprocess.run(
        [str(py), "-", str(probe_root)],
        input=_PROBE_SCRIPT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Mechanism probe failed (rc={proc.returncode}):\n{proc.stderr.strip()}")

    raw_checks = json.loads(proc.stdout.strip().splitlines()[-1])
    all_passed = bool(raw_checks.pop("all_passed", False))
    payload: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "datus_commit": _git_head(datus_repo),
        "all_passed": all_passed,
        "checks": raw_checks,
    }

    json_path = evidence_dir / "mechanisms-report.json"
    md_path = evidence_dir / "mechanisms-report.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown_report(payload), encoding="utf-8")
    payload["json_report"] = str(json_path)
    payload["markdown_report"] = str(md_path)
    return payload
