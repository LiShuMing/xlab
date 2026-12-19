"""Command-line entrypoint for labs/datus-lab."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from datus_lab import default_cygnus_repo, default_datus_repo, lab_root, local_root
from datus_lab.config_render import (
    VALID_ENV_LLM_TYPES,
    VALID_KB_MODES,
    VALID_SANDBOX_MODES,
    VALID_TARGET_MODELS,
    default_render_options,
    render_agent_config,
)
from datus_lab.cygnus_export import export_governance_csv
from datus_lab.e2e import run_e2e_suite
from datus_lab.env_loader import default_env_file, inspect_llm_env, load_llm_env
from datus_lab.mechanisms import datus_venv_python, run_mechanism_verification


def _probe_tcp(endpoint: str, timeout: float = 0.5) -> bool:
    parsed = urlparse(endpoint)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _detect_host_sandbox() -> str:
    if sys.platform == "darwin":
        return (
            "seatbelt"
            if Path("/usr/bin/sandbox-exec").exists() or shutil.which("sandbox-exec")
            else "missing"
        )
    if sys.platform.startswith("linux"):
        return "bwrap" if shutil.which("bwrap") else "missing"
    return "unsupported"


def _git_head_short(repo: Path) -> str | None:
    if not (repo / ".git").exists():
        return None
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        return out.strip()
    except Exception:
        return None


def collect_doctor(
    *,
    datus_repo: Path,
    cygnus_repo: Path,
    local_dir: Path,
    otlp_endpoint: str,
    env_file: Path | None = None,
) -> dict[str, Any]:
    """Collect read-only, non-secret environment diagnostics for this host."""
    venv_py = datus_venv_python(datus_repo)
    datus_bin = datus_repo / ".venv" / "bin" / "datus"
    sample_sqlite = (
        datus_repo / "datus" / "sample_data" / "california_schools" / "california_schools.sqlite"
    )
    sample_duckdb = datus_repo / "datus" / "sample_data" / "duckdb-demo.duckdb"
    cygnus_catalog = cygnus_repo / "catalog" / "collections.json"
    llm_env_status = inspect_llm_env(env_file=env_file)

    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "uv_available": shutil.which("uv") is not None,
        "sandbox_mechanism": _detect_host_sandbox(),
        "datus_repo": str(datus_repo),
        "datus_repo_exists": datus_repo.is_dir(),
        "datus_commit": _git_head_short(datus_repo),
        "datus_venv_ready": venv_py.is_file() and datus_bin.is_file(),
        "sample_data_ready": sample_sqlite.is_file() and sample_duckdb.is_file(),
        "cygnus_repo": str(cygnus_repo),
        "cygnus_catalog_exists": cygnus_catalog.is_file(),
        **llm_env_status,
        "otlp_endpoint": otlp_endpoint,
        "otlp_reachable": _probe_tcp(otlp_endpoint),
        "local_dir": str(local_dir),
        "rendered_config_exists": (local_dir / "conf" / "agent.yml").is_file(),
    }


def _cmd_doctor(args: argparse.Namespace) -> int:
    info = collect_doctor(
        datus_repo=Path(args.datus_repo).expanduser().resolve()
        if args.datus_repo
        else default_datus_repo(),
        cygnus_repo=Path(args.cygnus_repo).expanduser().resolve()
        if args.cygnus_repo
        else default_cygnus_repo(),
        local_dir=Path(args.local_dir).expanduser().resolve() if args.local_dir else local_root(),
        otlp_endpoint=args.otlp_endpoint,
        env_file=Path(args.env_file).expanduser().resolve() if args.env_file else None,
    )
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    print("datus-lab doctor")
    print("=" * 40)
    for key, value in info.items():
        print(f"  {key}: {value}")
    if not info["datus_venv_ready"]:
        print("\nNext: run `make setup-datus` to sync $DATUS_REPO/.venv in place.")
    elif not info["rendered_config_exists"]:
        print("\nNext: run `make render-config` and `make verify-mechanisms`.")
    elif info["env_llm_ready"]:
        print(
            "\nReady: ~/.env LLM_* detected; run `./scripts/run-datus.sh --datasource california_schools`."
        )
    return 0


def _cmd_render_config(args: argparse.Namespace) -> int:
    options = default_render_options(
        kb_mode=args.kb_mode,
        sandbox_mode=args.sandbox_mode,
        otlp_enabled=not args.disable_otlp,
        otlp_endpoint=args.otlp_endpoint,
        target_model=args.target_model,
        env_llm_type=args.env_llm_type,
        local_model_url=args.local_model_url,
        local_model_name=args.local_model_name,
        datus_repo=Path(args.datus_repo).expanduser().resolve() if args.datus_repo else None,
        local_dir=Path(args.local_dir).expanduser().resolve() if args.local_dir else None,
    )
    output_path = Path(args.output).expanduser().resolve() if args.output else None
    rendered = render_agent_config(options, output_path=output_path)
    print(f"Rendered isolated Datus config: {rendered}")
    print(
        f"  target={options.target_model} env_llm_type={options.env_llm_type} "
        f"kb_mode={options.kb_mode} sandbox={options.sandbox_mode} "
        f"otlp={options.otlp_enabled} ({options.otlp_endpoint})"
    )
    return 0


def _cmd_prepare_cygnus(args: argparse.Namespace) -> int:
    local_dir = Path(args.local_dir).expanduser().resolve() if args.local_dir else local_root()
    cygnus_repo = (
        Path(args.cygnus_repo).expanduser().resolve() if args.cygnus_repo else default_cygnus_repo()
    )
    result = export_governance_csv(
        local_dir=local_dir,
        cygnus_repo=None if args.synthetic else cygnus_repo,
        synthetic=args.synthetic,
    )
    print(f"Exported sanitized governance CSV ({result.source_mode}): {result.csv_path}")
    print(f"  workspace copy: {result.workspace_csv_path}")
    print(f"  summary:        {result.summary_path}")
    print(f"  rows={result.row_count}, unverified(not-performed)={result.unverified_count}")
    return 0


def _cmd_verify_mechanisms(args: argparse.Namespace) -> int:
    datus_repo = (
        Path(args.datus_repo).expanduser().resolve() if args.datus_repo else default_datus_repo()
    )
    local_dir = Path(args.local_dir).expanduser().resolve() if args.local_dir else local_root()
    payload = run_mechanism_verification(datus_repo=datus_repo, local_dir=local_dir)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Mechanism verification: {'PASS' if payload['all_passed'] else 'FAIL'}")
        for name, check in payload["checks"].items():
            status = "PASS" if check["passed"] else "FAIL"
            print(f"  [{status}] {name}")
        print(f"  JSON report:     {payload['json_report']}")
        print(f"  Markdown report: {payload['markdown_report']}")
    return 0 if payload["all_passed"] else 1


def build_datus_child_env(
    *,
    env_file: Path | None = None,
    base_environ: dict[str, str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    """Build subprocess env injecting ONLY allowlisted LLM_* keys from dotenv."""
    parent = dict(os.environ if base_environ is None else base_environ)
    llm_vars = load_llm_env(env_file=env_file, base_environ=parent)
    parent.update(llm_vars)
    if "LLM_TIMEOUT" in llm_vars and "OPENAI_TIMEOUT" not in parent:
        parent["OPENAI_TIMEOUT"] = llm_vars["LLM_TIMEOUT"]
    return parent, sorted(llm_vars.keys())


def _cmd_run_datus(args: argparse.Namespace) -> int:
    datus_repo = (
        Path(args.datus_repo).expanduser().resolve() if args.datus_repo else default_datus_repo()
    )
    local_dir = Path(args.local_dir).expanduser().resolve() if args.local_dir else local_root()
    env_file = Path(args.env_file).expanduser().resolve() if args.env_file else default_env_file()

    binary_name = args.binary
    executable = datus_repo / ".venv" / "bin" / binary_name
    if not executable.is_file():
        print(f"error: {executable} not found; run `make setup-datus` first.", file=sys.stderr)
        return 1

    config_path = local_dir / "conf" / "agent.yml"
    if not config_path.is_file():
        render_agent_config(default_render_options(datus_repo=datus_repo, local_dir=local_dir))

    workspace_dir = local_dir / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)

    child_env, injected_keys = build_datus_child_env(env_file=env_file)
    passthrough = list(args.datus_args)
    if passthrough and passthrough[0] == "--":
        passthrough = passthrough[1:]

    has_config = any(tok == "--config" or tok.startswith("--config=") for tok in passthrough)
    if has_config:
        argv = [str(executable), *passthrough]
    elif binary_name == "datus-agent" and passthrough and not passthrough[0].startswith("-"):
        # datus-agent defines --config on each subcommand (e.g. bootstrap-kb --config ...).
        argv = [str(executable), passthrough[0], "--config", str(config_path), *passthrough[1:]]
    else:
        argv = [str(executable), "--config", str(config_path), *passthrough]
    if args.dry_run:
        print(
            json.dumps(
                {
                    "cwd": str(workspace_dir),
                    "argv": argv,
                    "injected_llm_keys": injected_keys,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    proc = subprocess.run(argv, cwd=workspace_dir, env=child_env, check=False)
    return int(proc.returncode)


def _cmd_run_e2e(args: argparse.Namespace) -> int:
    datus_repo = (
        Path(args.datus_repo).expanduser().resolve() if args.datus_repo else default_datus_repo()
    )
    local_dir = Path(args.local_dir).expanduser().resolve() if args.local_dir else local_root()
    cygnus_repo = (
        Path(args.cygnus_repo).expanduser().resolve() if args.cygnus_repo else default_cygnus_repo()
    )
    env_file = Path(args.env_file).expanduser().resolve() if args.env_file else default_env_file()
    payload = run_e2e_suite(
        datus_repo=datus_repo,
        local_dir=local_dir,
        cygnus_repo=cygnus_repo,
        env_file=env_file,
        include_live_llm=not args.offline_only,
        include_visual_report=args.with_visual_report,
        synthetic_cygnus=args.synthetic_cygnus,
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"E2E verification: {'PASS' if payload['all_passed'] else 'FAIL'}")
        for name, case in payload["cases"].items():
            status = "PASS" if case.get("passed") else "FAIL"
            print(f"  [{status}] {name}")
        print(f"  JSON report:     {payload['json_report']}")
        print(f"  Markdown report: {payload['markdown_report']}")
    return 0 if payload["all_passed"] else 1


def diff_e2e_reports(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compare two datus-lab JSON reports (case pass/fail flips and numeric deltas)."""
    base_cases = baseline.get("cases", {})
    cand_cases = candidate.get("cases", {})
    case_diffs: list[dict[str, Any]] = []
    regressions = 0
    for name in sorted(set(base_cases) | set(cand_cases)):
        b_pass = bool(base_cases.get(name, {}).get("passed", False))
        c_pass = bool(cand_cases.get(name, {}).get("passed", False))
        b_ms = base_cases.get(name, {}).get("duration_ms")
        c_ms = cand_cases.get(name, {}).get("duration_ms")
        delta_ms = (
            round(float(c_ms) - float(b_ms), 2)
            if isinstance(b_ms, (int, float)) and isinstance(c_ms, (int, float))
            else None
        )
        status = "unchanged"
        if b_pass and not c_pass:
            status = "regressed"
            regressions += 1
        elif not b_pass and c_pass:
            status = "improved"
        case_diffs.append(
            {
                "case": name,
                "baseline_passed": b_pass,
                "candidate_passed": c_pass,
                "delta_ms": delta_ms,
                "status": status,
            }
        )
    return {
        "status": "REGRESS" if regressions > 0 else "OK",
        "regressions": regressions,
        "cases": case_diffs,
    }


def _cmd_diff(args: argparse.Namespace) -> int:
    base = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    cand = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
    result = diff_e2e_reports(base, cand)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"datus-lab diff: {result['status']} (regressions={result['regressions']})")
        for item in result["cases"]:
            delta = f"{item['delta_ms']:+.2f}ms" if item["delta_ms"] is not None else "n/a"
            print(
                f"  [{item['status']:<9}] {item['case']}: "
                f"{item['baseline_passed']} -> {item['candidate_passed']} ({delta})"
            )
    return 2 if args.fail_on_regression and result["regressions"] > 0 else 0


def _cmd_prompts(args: argparse.Namespace) -> int:
    prompts_path = lab_root() / "configs" / "prompts.json"
    data = json.loads(prompts_path.read_text(encoding="utf-8"))
    stages = data.get("stages", [])
    if args.stage:
        stages = [s for s in stages if s.get("id") == args.stage]
        if not stages:
            print(f"Unknown stage id: {args.stage}", file=sys.stderr)
            return 2
    for stage in stages:
        print(f"\n== {stage['title']} (datasource: {stage['datasource']}) ==")
        for item in stage.get("prompts", []):
            print(f"  [{item['name']}] {item['goal']}")
            print(f"    -> {item['prompt']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="datus-lab", description="Datus-Agent local verification harness."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doctor = sub.add_parser(
        "doctor", help="Inspect host toolchain, repos, LLM_* env, sandbox, and OTLP port."
    )
    p_doctor.add_argument("--datus-repo", default=None)
    p_doctor.add_argument("--cygnus-repo", default=None)
    p_doctor.add_argument("--local-dir", default=None)
    p_doctor.add_argument("--env-file", default=None)
    p_doctor.add_argument("--otlp-endpoint", default="http://127.0.0.1:4318/v1/traces")
    p_doctor.add_argument("--json", action="store_true")
    p_doctor.set_defaults(func=_cmd_doctor)

    p_render = sub.add_parser("render-config", help="Render isolated .local/conf/agent.yml.")
    p_render.add_argument("--datus-repo", default=None)
    p_render.add_argument("--local-dir", default=None)
    p_render.add_argument("--kb-mode", choices=VALID_KB_MODES, default="vector")
    p_render.add_argument("--sandbox-mode", choices=VALID_SANDBOX_MODES, default="normal")
    p_render.add_argument("--otlp-endpoint", default="http://127.0.0.1:4318/v1/traces")
    p_render.add_argument("--disable-otlp", action="store_true")
    p_render.add_argument("--target-model", choices=VALID_TARGET_MODELS, default=None)
    p_render.add_argument("--env-llm-type", choices=VALID_ENV_LLM_TYPES, default="openai")
    p_render.add_argument("--local-model-url", default=None)
    p_render.add_argument("--local-model-name", default="local-model")
    p_render.add_argument("--output", default=None)
    p_render.set_defaults(func=_cmd_render_config)

    p_cygnus = sub.add_parser(
        "prepare-cygnus", help="Export sanitized governance CSV for Stage 3A."
    )
    p_cygnus.add_argument("--cygnus-repo", default=None)
    p_cygnus.add_argument("--local-dir", default=None)
    p_cygnus.add_argument("--synthetic", action="store_true")
    p_cygnus.set_defaults(func=_cmd_prepare_cygnus)

    p_verify = sub.add_parser(
        "verify-mechanisms", help="Run Stage 2 deterministic mechanism checks."
    )
    p_verify.add_argument("--datus-repo", default=None)
    p_verify.add_argument("--local-dir", default=None)
    p_verify.add_argument("--json", action="store_true")
    p_verify.set_defaults(func=_cmd_verify_mechanisms)

    p_run = sub.add_parser(
        "run-datus", help="Launch datus/datus-agent/datus-mcp with allowlisted LLM_* env."
    )
    p_run.add_argument("--datus-repo", default=None)
    p_run.add_argument("--local-dir", default=None)
    p_run.add_argument("--env-file", default=None)
    p_run.add_argument("--binary", choices=("datus", "datus-agent", "datus-mcp"), default="datus")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("datus_args", nargs=argparse.REMAINDER)
    p_run.set_defaults(func=_cmd_run_datus)

    p_e2e = sub.add_parser(
        "run-e2e", help="Run Stage 1-3 E2E verification suite and write evidence."
    )
    p_e2e.add_argument("--datus-repo", default=None)
    p_e2e.add_argument("--cygnus-repo", default=None)
    p_e2e.add_argument("--local-dir", default=None)
    p_e2e.add_argument("--env-file", default=None)
    p_e2e.add_argument("--offline-only", action="store_true")
    p_e2e.add_argument("--with-visual-report", action="store_true")
    p_e2e.add_argument("--synthetic-cygnus", action="store_true")
    p_e2e.add_argument("--json", action="store_true")
    p_e2e.set_defaults(func=_cmd_run_e2e)

    p_prompts = sub.add_parser("prompts", help="Display curated Stage 1-3 verification prompts.")
    p_prompts.add_argument("--stage", default=None)
    p_prompts.set_defaults(func=_cmd_prompts)

    p_diff = sub.add_parser("diff", help="Diff two datus-lab E2E JSON reports.")
    p_diff.add_argument("baseline", help="Baseline JSON report path")
    p_diff.add_argument("candidate", help="Candidate JSON report path")
    p_diff.add_argument("--json", action="store_true")
    p_diff.add_argument("--fail-on-regression", action="store_true")
    p_diff.set_defaults(func=_cmd_diff)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
