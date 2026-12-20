#!/usr/bin/env python3
"""Compute affected CI scopes and Ruff targets from `tools/modules.toml`.

Replaces duplicated inline git-diff Python scripts across GitHub Actions
workflows with a single tested entrypoint.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "tools/modules.toml"


def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    with path.open("rb") as fh:
        return tomllib.load(fh)


def ruff_targets(manifest: dict | None = None) -> list[str]:
    """Return ordered, deduplicated first-party directories checked by Ruff."""
    data = manifest if manifest is not None else load_manifest()
    targets: list[str] = []
    for section in ("trees", "labs"):
        for entry in data.get(section, {}).values():
            for rel in entry.get("ruff_paths", ()):
                if rel not in targets:
                    targets.append(rel)
    return targets


def ruff_format_targets(manifest: dict | None = None) -> list[str]:
    """Return first-party directories enforced by `ruff format --check`."""
    data = manifest if manifest is not None else load_manifest()
    targets: list[str] = []
    for section in ("trees", "labs"):
        for entry in data.get(section, {}).values():
            if not entry.get("ruff_format"):
                continue
            for rel in entry.get("ruff_paths", ()):
                if rel not in targets:
                    targets.append(rel)
    return targets


def _any_match(
    changed: list[str],
    run_all: bool,
    prefixes: tuple[str, ...] = (),
    exact: tuple[str, ...] = (),
) -> bool:
    if run_all:
        return True
    return any(p in exact or any(p.startswith(pref) for pref in prefixes) for p in changed)


def compute_core_quality(changed: list[str], run_all: bool, manifest: dict) -> dict[str, str]:
    if (
        ".github/workflows/core-quality.yml" in changed
        or "tools/modules.toml" in changed
        or "tools/ci_scope.py" in changed
    ):
        run_all = True

    ruff_prefixes = tuple(f"{target.rstrip('/')}/" for target in ruff_targets(manifest))

    go = _any_match(changed, run_all, ("labs/k8s-lab/", "go/golab/"))
    py_projects: list[str] = []

    if _any_match(changed, run_all, ("labs/ivm/pyivm/", "labs/ivm/dbsp/")):
        py_projects.append("ivm")
    if _any_match(changed, run_all, ("labs/llm/bench/",)):
        py_projects.append("llm-benchmark")
    if _any_match(changed, run_all, ("python/projects/py-toydb/",)):
        py_projects.append("toydb")
    if _any_match(changed, run_all, ("python/projects/strata-review/",)):
        py_projects.append("strata-review")
    if _any_match(changed, run_all, ("python/idioms/",)):
        py_projects.append("python-idioms")
    if _any_match(changed, run_all, ("python/pylab/",)):
        py_projects.append("pylab-smoke")
    if _any_match(
        changed,
        run_all,
        ("labs/libs/", "docs/contracts/", "labs/cache/", "labs/hashmap/", "labs/counting/"),
    ):
        py_projects.append("libs-contracts")
    if _any_match(changed, run_all, ("labs/query-optimizer/",)):
        py_projects.append("query-optimizer")
    if _any_match(changed, run_all, ruff_prefixes, exact=("ruff.toml",)):
        py_projects.append("ruff-tools")
    if _any_match(
        changed,
        run_all,
        (
            "labs/datus-lab/",
            "labs/ebpf/scripts/",
            "labs/blender-labs/",
            "labs/vla-lab/",
            "labs/raylab/",
            "labs/daft/",
            "labs/interpreter/self-hosting/",
        ),
    ):
        py_projects.append("stdlib-labs")
    if _any_match(changed, run_all, ("labs/llm-observability/",)):
        py_projects.append("llm-observability")
    if _any_match(changed, run_all, ("labs/sklearn/",)):
        py_projects.append("sklearn")
    if _any_match(changed, run_all, ("labs/llm-system/",)):
        py_projects.append("llm-system-cpu")

    slatedb_rust = _any_match(changed, run_all, ("labs/slatedb-oss/",))
    lab_viewer_ts = _any_match(
        changed,
        run_all,
        ("labs/lab-viewer/", "docs/contracts/", "labs/libs/"),
        exact=("labs/ROADMAP.md", "labs/CHANGELOG.md", "labs/ROADMAP.html", "labs/CHANGELOG.html"),
    )
    ivm_rust = _any_match(changed, run_all, ("labs/ivm/rust/",))
    cpp_sanitizers = _any_match(
        changed,
        run_all,
        ("cmake/", "cc/cclab/", "labs/runtime/pool/"),
        exact=("tools/cpp_smoke.cc", ".gitmodules", "cc/thirdparty/googletest", "CMakeLists.txt"),
    )
    typescript_idioms = _any_match(changed, run_all, ("typescript/",))
    java_idioms = _any_match(changed, run_all, ("java/idioms/",))
    cc_algo = _any_match(changed, run_all, ("cc/algo/",))
    cc_ccbench = _any_match(
        changed,
        run_all,
        ("cc/ccbench/", "cmake/"),
        exact=(".gitmodules", "cc/thirdparty/benchmark"),
    )

    return {
        "go": "true" if go else "false",
        "python_any": "true" if py_projects else "false",
        "python_matrix": json.dumps(py_projects),
        "slatedb_rust": "true" if slatedb_rust else "false",
        "lab_viewer_ts": "true" if lab_viewer_ts else "false",
        "ivm_rust": "true" if ivm_rust else "false",
        "cpp_sanitizers": "true" if cpp_sanitizers else "false",
        "typescript_idioms": "true" if typescript_idioms else "false",
        "java_idioms": "true" if java_idioms else "false",
        "cc_algo": "true" if cc_algo else "false",
        "cc_ccbench": "true" if cc_ccbench else "false",
    }


def compute_systems_quality(changed: list[str], run_all: bool, manifest: dict) -> dict[str, str]:
    del manifest
    if (
        ".github/workflows/systems-quality.yml" in changed
        or "tools/modules.toml" in changed
        or "tools/ci_scope.py" in changed
    ):
        run_all = True

    return {
        "k8s_lab": "true" if _any_match(changed, run_all, ("labs/k8s-lab/",)) else "false",
        "kernel_lens": "true"
        if _any_match(changed, run_all, ("labs/linux/kernel-lens/",), exact=("rustfmt.toml",))
        else "false",
        "mac_lens": "true"
        if _any_match(changed, run_all, ("labs/mac-lens/",), exact=("rustfmt.toml",))
        else "false",
        "runtime_pool_tsan": "true"
        if _any_match(
            changed,
            run_all,
            ("labs/runtime/pool/", "cmake/"),
            exact=(
                ".clang-tidy",
                ".clang-format",
                "CMakeLists.txt",
                ".gitmodules",
                "cc/thirdparty/googletest",
            ),
        )
        else "false",
        "cache_lab": "true"
        if _any_match(changed, run_all, ("labs/cache/", "labs/libs/", "docs/contracts/"))
        else "false",
        "counting_lab": "true" if _any_match(changed, run_all, ("labs/counting/",)) else "false",
        "tinykv_lab": "true"
        if _any_match(
            changed,
            run_all,
            ("labs/tinykv/",),
            exact=(".gitmodules", "cc/thirdparty/googletest"),
        )
        else "false",
    }


def detect_changed_files(
    *,
    event: str,
    base: str,
    head: str,
    default_branch: str,
    cwd: Path = ROOT,
) -> tuple[list[str], bool]:
    if event == "workflow_dispatch":
        return [], True

    resolved_base = base.strip()
    resolved_head = head.strip() or "HEAD"
    branch = default_branch.strip() or "main"

    if not resolved_base or resolved_base == "0" * 40:
        proc = subprocess.run(
            ["git", "merge-base", resolved_head, f"refs/remotes/origin/{branch}"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        resolved_base = proc.stdout.strip() if proc.returncode == 0 else ""

    if not resolved_base:
        return [], True

    diff_args = (
        [f"{resolved_base}...{resolved_head}"]
        if event == "pull_request"
        else [resolved_base, resolved_head]
    )
    proc = subprocess.run(
        ["git", "diff", "--name-only", *diff_args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return [], True

    return [line.strip() for line in proc.stdout.splitlines() if line.strip()], False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workflow",
        choices=("core-quality", "systems-quality"),
        help="Compute affected CI outputs for the given workflow",
    )
    parser.add_argument(
        "--ruff-targets",
        action="store_true",
        help="Print Ruff target paths (one per line) from tools/modules.toml",
    )
    parser.add_argument(
        "--ruff-format-targets",
        action="store_true",
        help="Print Ruff format-checked target paths (one per line) from tools/modules.toml",
    )
    parser.add_argument(
        "--ruff-version",
        action="store_true",
        help="Print pinned Ruff version from tools/modules.toml",
    )
    parser.add_argument(
        "--changed",
        nargs="*",
        default=None,
        help="Explicit changed file list (for testing or local dry-runs)",
    )
    parser.add_argument(
        "--github-output",
        default=os.environ.get("GITHUB_OUTPUT", ""),
        help="Optional path to append key=value outputs (defaults to $GITHUB_OUTPUT)",
    )
    args = parser.parse_args()

    manifest = load_manifest()

    if args.ruff_targets:
        for target in ruff_targets(manifest):
            print(target)
        return 0

    if args.ruff_format_targets:
        for target in ruff_format_targets(manifest):
            print(target)
        return 0

    if args.ruff_version:
        print(manifest["versions"]["ruff"])
        return 0

    if not args.workflow:
        parser.error("Provide --workflow, --ruff-targets, --ruff-format-targets, or --ruff-version")

    if args.changed is not None:
        changed, run_all = args.changed, False
    else:
        changed, run_all = detect_changed_files(
            event=os.environ.get("EVENT_NAME", ""),
            base=os.environ.get("BASE_SHA", ""),
            head=os.environ.get("HEAD_SHA", "HEAD"),
            default_branch=os.environ.get("DEFAULT_BRANCH", "main"),
        )

    if args.workflow == "core-quality":
        outputs = compute_core_quality(changed, run_all, manifest)
    else:
        outputs = compute_systems_quality(changed, run_all, manifest)

    print(f"Changed files ({len(changed)}), run_all={run_all}: {outputs}")
    if args.github_output:
        with Path(args.github_output).open("a", encoding="utf-8") as fh:
            for key, val in outputs.items():
                fh.write(f"{key}={val}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
