#!/usr/bin/env python3
"""Unified lab & language-tree verification dispatcher backed by `tools/modules.toml`.

Provides a single human- and agent-facing CLI (`list`, `info`, `test`, `doctor`,
`lint`, `bench`, `diff`, `dashboard`) covering both `[labs.*]` and `[trees.*]`
so contributors do not have to guess per-module invocation conventions.
"""

from __future__ import annotations

import argparse
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "tools/modules.toml"
LAB_VIEWER_CLI = "labs/lab-viewer/src/cli.ts"


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    """Load the repository module contract manifest."""
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _resolve_target(manifest: dict, name: str) -> tuple[str, Path, dict]:
    """Resolve `name` to `(kind, rel_path, entry)` across `[labs.*]` and `[trees.*]`."""
    labs = manifest.get("labs", {})
    if name in labs:
        return "lab", Path("labs") / name, labs[name]
    trees = manifest.get("trees", {})
    if name in trees:
        entry = trees[name]
        return "tree", Path(entry["path"]), entry
    known_labs = ", ".join(sorted(labs))
    known_trees = ", ".join(sorted(trees))
    raise SystemExit(
        f"Unknown target {name!r}.\nKnown labs:  {known_labs}\nKnown trees: {known_trees}"
    )


def _run_shell(cmd: str, *, dry_run: bool) -> int:
    print(f"+ {cmd}")
    if dry_run:
        return 0
    proc = subprocess.run(["bash", "-lc", cmd], cwd=ROOT, check=False)
    return proc.returncode


def _print_table(rows: list[tuple[str, Path, dict]], *, label: str, tier: int | None) -> None:
    header = (
        f"{label:20s} {'TIER':4s} {'LANGS':16s} {'AGENTS':6s} {'NET':9s} "
        f"{'TEST':4s} {'DOC':3s} {'FMT':3s}"
    )
    print(header)
    print("-" * len(header))
    for name, rel_path, entry in rows:
        if tier is not None and entry.get("tier") != tier:
            continue
        agents = ROOT / rel_path / "AGENTS.md"
        agents_cell = (
            f"{len(agents.read_text(encoding='utf-8').splitlines())}L"
            if agents.is_file()
            else "MISS"
        )
        langs = ",".join(entry.get("langs", ()))[:16]
        net = str(entry.get("network_policy", "-"))[:9]
        has_test = "yes" if entry.get("offline_test") else "-"
        has_doc = "yes" if entry.get("doctor") else "-"
        has_fmt = "yes" if entry.get("ruff_format") else "-"
        print(
            f"{name:20s} T{entry.get('tier', '?'):<3} {langs:16s} {agents_cell:6s} "
            f"{net:9s} {has_test:4s} {has_doc:3s} {has_fmt:3s}"
        )


def cmd_list(
    manifest: dict,
    *,
    tier: int | None,
    show_trees: bool,
    show_all: bool,
) -> int:
    """Print labs and/or language trees with tier, languages, AGENTS.md, and entrypoints."""
    lab_rows = [(n, Path("labs") / n, e) for n, e in sorted(manifest.get("labs", {}).items())]
    tree_rows = [(n, Path(e["path"]), e) for n, e in sorted(manifest.get("trees", {}).items())]

    if show_trees and not show_all:
        _print_table(tree_rows, label="TREE", tier=tier)
        return 0
    _print_table(lab_rows, label="LAB", tier=tier)
    if show_all:
        print()
        _print_table(tree_rows, label="TREE", tier=tier)
    return 0


def cmd_info(manifest: dict, name: str) -> int:
    """Show full manifest metadata for a single lab or language tree."""
    kind, rel_path, entry = _resolve_target(manifest, name)
    target_dir = ROOT / rel_path
    print(f"{kind}:           {name}")
    print(f"path:           {rel_path.as_posix()}")
    print(f"tier:           {entry.get('tier')}")
    print(f"langs:          {', '.join(entry.get('langs', ())) or '-'}")
    print(f"network_policy: {entry.get('network_policy', '-')}")
    print(f"agents_md:      {'present' if (target_dir / 'AGENTS.md').is_file() else 'missing'}")
    print(f"offline_test:   {entry.get('offline_test', '-')}")
    print(f"bench_quick:    {entry.get('bench_quick', '-')}")
    print(f"doctor:         {entry.get('doctor', '-')}")
    print(f"ruff_paths:     {entry.get('ruff_paths', [])}")
    print(f"ruff_format:    {bool(entry.get('ruff_format', False))}")
    if kind == "lab":
        print(f"allowed_deps:   {entry.get('allowed_deps', [])}")
    if entry.get("layers"):
        print(f"layers:         {entry['layers']}")
    if entry.get("forbidden_imports"):
        print(f"forbidden:      {entry['forbidden_imports']}")
    return 0


def cmd_exec(manifest: dict, name: str, field: str, *, dry_run: bool) -> int:
    """Run `offline_test`, `doctor`, or `bench_quick` declared in `tools/modules.toml`."""
    _kind, rel_path, entry = _resolve_target(manifest, name)
    command = entry.get(field)
    if not command:
        print(
            f"{rel_path.as_posix()} does not declare `{field}` in tools/modules.toml",
            file=sys.stderr,
        )
        return 2
    return _run_shell(str(command), dry_run=dry_run)


def cmd_lint(manifest: dict, name: str, *, dry_run: bool) -> int:
    """Run configured static lint/format checks for a single lab or language tree."""
    _kind, rel_path, entry = _resolve_target(manifest, name)
    target_dir = ROOT / rel_path
    rel_str = rel_path.as_posix()
    langs = set(entry.get("langs", ()))
    ruff_paths = list(entry.get("ruff_paths", ()))
    if not ruff_paths and "python" in langs and entry.get("ruff_format"):
        ruff_paths = [rel_str]
    rc = 0
    if ruff_paths:
        ruff_bin = shutil.which("ruff")
        if ruff_bin is None and not dry_run:
            print("ruff not found on PATH; activate your toolchain first", file=sys.stderr)
            return 2
        paths_arg = " ".join(ruff_paths)
        rc = _run_shell(f"ruff check {paths_arg}", dry_run=dry_run)
        if rc != 0:
            return rc
        if entry.get("ruff_format"):
            rc = _run_shell(f"ruff format --check {paths_arg}", dry_run=dry_run)
            if rc != 0:
                return rc
    if "go" in langs and (target_dir / "go.mod").is_file():
        vet_cmd = (
            f"make -C {rel_str} vet"
            if (target_dir / "Makefile").is_file()
            else f"cd {rel_str} && go vet ./..."
        )
        rc = _run_shell(vet_cmd, dry_run=dry_run)
        if rc != 0:
            return rc
    if "rust" in langs and (target_dir / "Cargo.toml").is_file():
        rc = _run_shell(
            f"cargo fmt --manifest-path {rel_str}/Cargo.toml -- --check "
            f"&& cargo clippy --manifest-path {rel_str}/Cargo.toml --all-targets -- -D warnings",
            dry_run=dry_run,
        )
        if rc != 0:
            return rc
    if "typescript" in langs and (target_dir / "tsconfig.json").is_file():
        rc = _run_shell(f"tsc -p {rel_str}/tsconfig.json --noEmit", dry_run=dry_run)
    return rc


def cmd_dashboard(
    *,
    inputs: list[str],
    fmt: str,
    out: str | None,
    dry_run: bool,
) -> int:
    """Aggregate benchmark JSON reports into cross-lab HTML pages via lab-viewer."""
    resolved_out = out or ("labs/DASHBOARD.html" if fmt == "html" else "labs/.local/dashboard.md")
    parts = ["node", LAB_VIEWER_CLI, "--catalog"]
    for item in inputs or ["labs"]:
        parts.extend(["--input", item])
    parts.extend(["--format", fmt, "--out", resolved_out])
    rc = _run_shell(shlex.join(parts), dry_run=dry_run)
    if rc != 0 or fmt != "html" or out is not None:
        return rc

    # Render sibling roadmap & changelog HTML pages with the shared warm-paper theme.
    sibling_docs = (
        (
            "labs/ROADMAP.md",
            "labs/ROADMAP.html",
            "xlab 实验室迭代路线图",
            "roadmap",
            "30 Labs · Handoff A–D",
        ),
        (
            "labs/CHANGELOG.md",
            "labs/CHANGELOG.html",
            "xlab 实验迭代变更记录",
            "changelog",
            "Wave 0–3",
        ),
    )
    for src_md, dst_html, title, tab, chip in sibling_docs:
        if not (ROOT / src_md).is_file():
            continue
        doc_parts = [
            "node",
            LAB_VIEWER_CLI,
            "--doc",
            src_md,
            "--title",
            title,
            "--tab",
            tab,
            "--chip",
            chip,
            "--out",
            dst_html,
        ]
        rc = _run_shell(shlex.join(doc_parts), dry_run=dry_run)
        if rc != 0:
            return rc
    return 0


def cmd_diff(
    manifest: dict,
    name: str,
    *,
    baseline: str,
    candidate: str,
    fmt: str,
    fail_on_regression: float | None,
    ignore_host_mismatch: bool,
    out: str | None,
    dry_run: bool,
) -> int:
    """Compare baseline vs candidate bench-report JSON files for a lab via lab-viewer."""
    _resolve_target(manifest, name)
    parts = [
        "node",
        LAB_VIEWER_CLI,
        "--baseline",
        baseline,
        "--candidate",
        candidate,
        "--format",
        fmt,
    ]
    if fail_on_regression is not None:
        parts.extend(["--fail-on-regression", str(fail_on_regression)])
    if ignore_host_mismatch:
        parts.append("--ignore-host-mismatch")
    if out:
        parts.extend(["--out", out])
    return _run_shell(shlex.join(parts), dry_run=dry_run)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Unified xlab lab & language-tree governance CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List labs and/or language trees with contract status")
    p_list.add_argument("--tier", type=int, choices=(1, 2, 3, 4), help="Filter by tier")
    p_list.add_argument(
        "--trees", action="store_true", help="List non-lab language/foundation trees"
    )
    p_list.add_argument("--all", action="store_true", help="List both labs and language trees")

    p_info = sub.add_parser("info", help="Show manifest contract for one lab or tree")
    p_info.add_argument("target", help="Lab name under labs/ or tree key in tools/modules.toml")

    for action, help_text in (
        ("test", "Run manifest offline_test for one lab or tree"),
        ("doctor", "Run manifest doctor check for one lab or tree"),
        ("lint", "Run configured lint/format checks for one lab or tree"),
        ("bench", "Run manifest bench_quick command for one lab or tree"),
    ):
        p = sub.add_parser(action, help=help_text)
        p.add_argument("target", help="Lab name under labs/ or tree key in tools/modules.toml")
        p.add_argument("--dry-run", action="store_true", help="Print command without running")

    p_dash = sub.add_parser("dashboard", help="Render cross-lab benchmark catalog via lab-viewer")
    p_dash.add_argument(
        "--input",
        action="append",
        default=[],
        help="Input directory or bench-report JSON (repeatable; default: labs)",
    )
    p_dash.add_argument("--format", choices=("html", "markdown"), default="html")
    p_dash.add_argument(
        "--out",
        default=None,
        help="Output path (default: labs/DASHBOARD.html + ROADMAP/CHANGELOG HTML, or labs/.local/dashboard.md)",
    )
    p_dash.add_argument("--dry-run", action="store_true", help="Print command without running")

    p_diff = sub.add_parser("diff", help="Diff baseline vs candidate bench-report JSON files")
    p_diff.add_argument("target", help="Lab name under labs/ or tree key in tools/modules.toml")
    p_diff.add_argument("--baseline", required=True, help="Baseline bench-report JSON path")
    p_diff.add_argument("--candidate", required=True, help="Candidate bench-report JSON path")
    p_diff.add_argument("--format", choices=("markdown", "html"), default="markdown")
    p_diff.add_argument("--fail-on-regression", type=float, default=None)
    p_diff.add_argument("--ignore-host-mismatch", action="store_true")
    p_diff.add_argument("--out", default=None)
    p_diff.add_argument("--dry-run", action="store_true", help="Print command without running")

    p_env = sub.add_parser("env", help="Inspect host compilers, linters, runtimes, and submodules")
    p_env.add_argument("--group", action="append", default=[], help="Filter by tool group")
    p_env.add_argument("--json", action="store_true", help="Emit structured JSON report")
    p_env.add_argument("--strict", action="store_true", help="Fail if any required tool is missing")

    args = parser.parse_args(argv)
    manifest = load_manifest()

    if args.command == "list":
        return cmd_list(manifest, tier=args.tier, show_trees=args.trees, show_all=args.all)
    if args.command == "info":
        return cmd_info(manifest, args.target)
    if args.command == "test":
        return cmd_exec(manifest, args.target, "offline_test", dry_run=args.dry_run)
    if args.command == "doctor":
        return cmd_exec(manifest, args.target, "doctor", dry_run=args.dry_run)
    if args.command == "bench":
        return cmd_exec(manifest, args.target, "bench_quick", dry_run=args.dry_run)
    if args.command == "lint":
        return cmd_lint(manifest, args.target, dry_run=args.dry_run)
    if args.command == "dashboard":
        return cmd_dashboard(inputs=args.input, fmt=args.format, out=args.out, dry_run=args.dry_run)
    if args.command == "diff":
        return cmd_diff(
            manifest,
            args.target,
            baseline=args.baseline,
            candidate=args.candidate,
            fmt=args.format,
            fail_on_regression=args.fail_on_regression,
            ignore_host_mismatch=args.ignore_host_mismatch,
            out=args.out,
            dry_run=args.dry_run,
        )
    if args.command == "env":
        cmd = [sys.executable, str(ROOT / "tools/check_toolchains.py")]
        for grp in args.group:
            cmd.extend(["--group", grp])
        if args.json:
            cmd.append("--json")
        if args.strict:
            cmd.append("--strict")
        return subprocess.run(cmd, cwd=ROOT, check=False).returncode
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
