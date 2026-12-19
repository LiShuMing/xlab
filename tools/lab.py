#!/usr/bin/env python3
"""Unified lab governance and verification dispatcher backed by `tools/modules.toml`.

Provides a single human- and agent-facing CLI (`list`, `info`, `test`, `doctor`,
`lint`) so contributors do not have to guess per-lab invocation conventions.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "tools/modules.toml"


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    """Load the repository module contract manifest."""
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _get_lab(manifest: dict, name: str) -> dict:
    labs = manifest.get("labs", {})
    if name not in labs:
        known = ", ".join(sorted(labs))
        raise SystemExit(f"Unknown lab {name!r}. Known labs: {known}")
    return labs[name]


def _run_shell(cmd: str, *, dry_run: bool) -> int:
    print(f"+ {cmd}")
    if dry_run:
        return 0
    proc = subprocess.run(["bash", "-lc", cmd], cwd=ROOT, check=False)
    return proc.returncode


def cmd_list(manifest: dict, *, tier: int | None) -> int:
    """Print all labs with their tier, languages, AGENTS.md status, and contract entrypoints."""
    header = (
        f"{'LAB':20s} {'TIER':4s} {'LANGS':16s} {'AGENTS':6s} {'NET':9s} "
        f"{'TEST':4s} {'DOC':3s} {'FMT':3s}"
    )
    print(header)
    print("-" * len(header))
    for name, entry in sorted(manifest.get("labs", {}).items()):
        if tier is not None and entry.get("tier") != tier:
            continue
        lab_dir = ROOT / "labs" / name
        agents = lab_dir / "AGENTS.md"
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
    return 0


def cmd_info(manifest: dict, name: str) -> int:
    """Show full manifest metadata for a single lab."""
    entry = _get_lab(manifest, name)
    lab_dir = ROOT / "labs" / name
    print(f"lab:            {name}")
    print(f"path:           labs/{name}")
    print(f"tier:           {entry.get('tier')}")
    print(f"langs:          {', '.join(entry.get('langs', ())) or '-'}")
    print(f"network_policy: {entry.get('network_policy', '-')}")
    print(f"agents_md:      {'present' if (lab_dir / 'AGENTS.md').is_file() else 'missing'}")
    print(f"offline_test:   {entry.get('offline_test', '-')}")
    print(f"doctor:         {entry.get('doctor', '-')}")
    print(f"ruff_paths:     {entry.get('ruff_paths', [])}")
    print(f"ruff_format:    {bool(entry.get('ruff_format', False))}")
    print(f"allowed_deps:   {entry.get('allowed_deps', [])}")
    if entry.get("layers"):
        print(f"layers:         {entry['layers']}")
    if entry.get("forbidden_imports"):
        print(f"forbidden:      {entry['forbidden_imports']}")
    return 0


def cmd_exec(manifest: dict, name: str, field: str, *, dry_run: bool) -> int:
    """Run `offline_test` or `doctor` command declared in `tools/modules.toml`."""
    entry = _get_lab(manifest, name)
    command = entry.get(field)
    if not command:
        print(f"labs/{name} does not declare `{field}` in tools/modules.toml", file=sys.stderr)
        return 2
    return _run_shell(str(command), dry_run=dry_run)


def cmd_lint(manifest: dict, name: str, *, dry_run: bool) -> int:
    """Run configured static lint/format checks for a single lab."""
    entry = _get_lab(manifest, name)
    langs = set(entry.get("langs", ()))
    ruff_paths = list(entry.get("ruff_paths", ()))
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
    if "go" in langs:
        rc = _run_shell(f"cd labs/{name} && go vet ./...", dry_run=dry_run)
        if rc != 0:
            return rc
    if "rust" in langs and (ROOT / "labs" / name / "Cargo.toml").is_file():
        rc = _run_shell(
            f"cargo fmt --manifest-path labs/{name}/Cargo.toml -- --check "
            f"&& cargo clippy --manifest-path labs/{name}/Cargo.toml --all-targets -- -D warnings",
            dry_run=dry_run,
        )
        if rc != 0:
            return rc
    if "typescript" in langs and (ROOT / "labs" / name / "package.json").is_file():
        rc = _run_shell(f"npm --prefix labs/{name} run typecheck", dry_run=dry_run)
    return rc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Unified xlab lab governance & verification CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List all labs and contract compliance")
    p_list.add_argument("--tier", type=int, choices=(1, 2, 3, 4), help="Filter by tier")

    p_info = sub.add_parser("info", help="Show manifest contract for one lab")
    p_info.add_argument("lab", help="Lab directory name under labs/")

    for action, help_text in (
        ("test", "Run manifest offline_test for one lab"),
        ("doctor", "Run manifest doctor check for one lab"),
        ("lint", "Run configured lint/format checks for one lab"),
    ):
        p = sub.add_parser(action, help=help_text)
        p.add_argument("lab", help="Lab directory name under labs/")
        p.add_argument("--dry-run", action="store_true", help="Print command without running")

    args = parser.parse_args(argv)
    manifest = load_manifest()

    if args.command == "list":
        return cmd_list(manifest, tier=args.tier)
    if args.command == "info":
        return cmd_info(manifest, args.lab)
    if args.command == "test":
        return cmd_exec(manifest, args.lab, "offline_test", dry_run=args.dry_run)
    if args.command == "doctor":
        return cmd_exec(manifest, args.lab, "doctor", dry_run=args.dry_run)
    if args.command == "lint":
        return cmd_lint(manifest, args.lab, dry_run=args.dry_run)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
