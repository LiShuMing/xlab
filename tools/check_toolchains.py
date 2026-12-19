#!/usr/bin/env python3
"""Unified cross-language dependency & toolchain doctor for `xlab`.

Reads authoritative version pins from `tools/modules.toml`, `ocaml/.ocaml-version`,
and `lean4/lean-toolchain`, inspects host compilers, linters, formatters, runtimes,
and pinned Git submodules, and emits either a concise human table or `--json`.

Non-destructive and 100% stdlib-only. Never reads `$HOME/.env` or prints secrets.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "tools/modules.toml"
VERSION_RE = re.compile(r"(\d+\.\d+(?:\.\d+)?)")


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Declarative specification for one checked tool or repository dependency."""

    name: str
    group: str
    level: str  # "required" | "recommended" | "optional"
    version_cmd: tuple[str, ...]
    min_version: str | None = None
    consumers: str = ""
    install_hint: str = ""
    binary: str = ""


@dataclass(frozen=True, slots=True)
class ToolStatus:
    """Observed status of a single tool or submodule."""

    name: str
    group: str
    level: str
    status: str  # "ok" | "warn" | "missing" | "activate"
    found_path: str
    detected_version: str
    min_version: str
    consumers: str
    note: str
    install_hint: str


def _parse_version_tuple(raw: str) -> tuple[int, ...] | None:
    match = VERSION_RE.search(raw)
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _version_at_least(detected: str, minimum: str) -> bool:
    got = _parse_version_tuple(detected)
    want = _parse_version_tuple(minimum)
    if got is None or want is None:
        return True
    width = max(len(got), len(want))
    got_padded = got + (0,) * (width - len(got))
    want_padded = want + (0,) * (width - len(want))
    return got_padded >= want_padded


def load_manifest_versions(root: Path = ROOT) -> dict[str, str]:
    """Read pinned versions from `tools/modules.toml` and learning version files."""
    versions: dict[str, str] = {}
    manifest = root / "tools/modules.toml"
    if manifest.is_file():
        with manifest.open("rb") as fh:
            data = tomllib.load(fh)
        versions.update({k: str(v) for k, v in data.get("versions", {}).items()})

    ocaml_ver = root / "ocaml/.ocaml-version"
    if ocaml_ver.is_file():
        versions["ocaml"] = ocaml_ver.read_text(encoding="utf-8").strip()

    lean_tc = root / "lean4/lean-toolchain"
    if lean_tc.is_file():
        raw = lean_tc.read_text(encoding="utf-8").strip()
        if "v" in raw:
            versions["lean4"] = raw.rsplit("v", 1)[-1]
    return versions


def build_tool_specs(versions: dict[str, str]) -> list[ToolSpec]:
    """Return the full catalog of tools used across `xlab` trees and labs."""
    py_min = versions.get("python_min", "3.11")
    ruff_pin = versions.get("ruff", "0.17.6")
    rust_msrv = versions.get("rust_msrv_modern", "1.94")
    go_ver = versions.get("go", "1.26.2")
    node_ver = versions.get("node", "22")
    ocaml_ver = versions.get("ocaml", "5.5.2")
    lean_ver = versions.get("lean4", "4.35.0")

    return [
        # Core repo utilities
        ToolSpec("git", "core", "required", ("git", "--version"), "2.25", "all modules"),
        ToolSpec("make", "core", "required", ("make", "--version"), None, "all Makefiles"),
        ToolSpec("bash", "core", "required", ("bash", "--version"), "4.0", "tools/*.sh, shell/"),
        # Python
        ToolSpec(
            "python3",
            "python",
            "required",
            ("python3", "--version"),
            py_min,
            "tools/, python/idioms/, labs/",
        ),
        ToolSpec(
            "uv",
            "python",
            "recommended",
            ("uv", "--version"),
            None,
            "python envs & tool installs",
            "curl -LsSf https://astral.sh/uv/install.sh | sh",
        ),
        ToolSpec(
            "ruff",
            "python",
            "required",
            ("ruff", "--version"),
            "0.17.0",
            "tools/, python/idioms/, labs/",
            f"bash tools/setup_tools.sh ruff  # pin {ruff_pin}",
        ),
        ToolSpec(
            "pytest",
            "python",
            "optional",
            ("pytest", "--version"),
            None,
            "py-toydb, labs/llm/bench, optimizer-research",
            "uv tool install pytest",
        ),
        # Rust
        ToolSpec(
            "rustc",
            "rust",
            "required",
            ("rustc", "--version"),
            rust_msrv,
            "rust/rlab/, labs/{slatedb-oss,ivm,linux,mac-lens}",
            "https://rustup.rs",
        ),
        ToolSpec("cargo", "rust", "required", ("cargo", "--version"), None, "rust/rlab/, labs/"),
        ToolSpec(
            "rustfmt",
            "rust",
            "required",
            ("rustfmt", "--version"),
            None,
            "root rustfmt.toml",
            "rustup component add rustfmt",
        ),
        ToolSpec(
            "clippy",
            "rust",
            "required",
            ("cargo", "clippy", "--version"),
            None,
            "rust/rlab/, labs/",
            "rustup component add clippy",
            binary="cargo",
        ),
        # Go
        ToolSpec(
            "go",
            "go",
            "required",
            ("go", "version"),
            go_ver,
            "go/golab/, labs/k8s-lab/",
            "https://go.dev/dl/",
        ),
        ToolSpec("gofmt", "go", "required", ("gofmt", "-h"), None, "go/golab/, labs/k8s-lab/"),
        ToolSpec(
            "golangci-lint",
            "go",
            "recommended",
            ("golangci-lint", "--version"),
            "2.0.0",
            "go/golab/.golangci.yml, labs/k8s-lab/.golangci.yml",
            "bash tools/setup_tools.sh golangci-lint",
        ),
        # TypeScript / Node
        ToolSpec(
            "node",
            "ts",
            "required",
            ("node", "--version"),
            f"{node_ver}.18",
            "typescript/, labs/lab-viewer/, labs/libs/",
            "https://nodejs.org",
        ),
        ToolSpec("npm", "ts", "recommended", ("npm", "--version"), None, "labs/lab-viewer/"),
        ToolSpec(
            "tsc",
            "ts",
            "required",
            ("tsc", "--version"),
            "5.8",
            "typescript/, labs/lab-viewer/",
            "npm install -g typescript",
        ),
        # C / C++
        ToolSpec(
            "g++",
            "cpp",
            "required",
            ("g++", "--version"),
            "9.0",
            "cc/{cclab,algo,ccbench}, labs/{cache,counting,hashmap,tinykv,runtime}",
        ),
        ToolSpec(
            "cmake",
            "cpp",
            "required",
            ("cmake", "--version"),
            "3.22",
            "CMakeLists.txt, cc/cclab, cc/ccbench, labs/",
        ),
        ToolSpec(
            "ninja",
            "cpp",
            "recommended",
            ("ninja", "--version"),
            None,
            "faster CMake builds (ccbench, cclab)",
            "uv tool install ninja",
        ),
        ToolSpec(
            "clang-format",
            "cpp",
            "recommended",
            ("clang-format", "--version"),
            None,
            "root .clang-format (cc/, C++ labs)",
            "bash tools/setup_tools.sh clang-format",
        ),
        ToolSpec(
            "clang-tidy",
            "cpp",
            "optional",
            ("clang-tidy", "--version"),
            None,
            "root .clang-tidy",
        ),
        # Shell
        ToolSpec(
            "shellcheck",
            "shell",
            "recommended",
            ("shellcheck", "--version"),
            "0.9.0",
            "tools/*.sh, shell/, CI repository-checks",
            "bash tools/setup_tools.sh shellcheck",
        ),
        # Functional / formal learning toolchains (isolated under $XLAB_LEARNING_HOME)
        ToolSpec(
            "ocaml",
            "learning",
            "optional",
            ("ocaml", "-version"),
            ocaml_ver,
            "ocaml/",
            "bash tools/setup_tools.sh ocaml && source tools/learning-env.sh",
        ),
        ToolSpec(
            "dune",
            "learning",
            "optional",
            ("dune", "--version"),
            "3.20",
            "ocaml/",
            "bash tools/setup_tools.sh ocaml && source tools/learning-env.sh",
        ),
        ToolSpec(
            "lean",
            "learning",
            "optional",
            ("lean", "--version"),
            lean_ver,
            "lean4/",
            "bash tools/setup_tools.sh lean4 && source tools/learning-env.sh",
        ),
        ToolSpec(
            "lake",
            "learning",
            "optional",
            ("lake", "--version"),
            None,
            "lean4/",
            "bash tools/setup_tools.sh lean4 && source tools/learning-env.sh",
        ),
        # Optional / Tier 3-4 extras
        ToolSpec(
            "javac",
            "optional",
            "optional",
            ("javac", "-version"),
            "17",
            "java/idioms/ (JDK 21), java/ (Tier 4)",
            "bash tools/setup_tools.sh jdk",
        ),
        ToolSpec(
            "duckdb", "optional", "optional", ("duckdb", "--version"), None, "labs/ivm, pylab"
        ),
        ToolSpec("jq", "optional", "optional", ("jq", "--version"), None, "shell & lab scripts"),
    ]


def _extra_search_dirs(root: Path, env: dict[str, str], versions: dict[str, str]) -> list[Path]:
    """Well-known user-local directories where isolated xlab tools may reside."""
    home = Path(env.get("HOME", str(Path.home())))
    xdg_data = Path(env.get("XDG_DATA_HOME", str(home / ".local/share")))
    learning_home = Path(env.get("XLAB_LEARNING_HOME", str(xdg_data / "xlab-learning")))
    tools_bin = Path(env.get("XLAB_TOOLS_BIN", str(home / ".local/bin")))
    ocaml_ver = versions.get("ocaml", "5.5.2")

    candidates = [
        tools_bin,
        home / ".ENVS/bin",
        learning_home / "ocaml" / ocaml_ver / "bin",
        learning_home / "bin",
        learning_home / "elan/bin",
        home / ".local/opt/jdk-21/bin",
        home / ".local/opt/jdk-17/bin",
        home / "go-sdk/bin",
        Path("/opt/rust/bin"),
        Path("/usr/local/bin"),
    ]
    return [d for d in candidates if d.is_dir()]


def _run_version(cmd: tuple[str, ...], *, env: dict[str, str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            list(cmd),
            capture_output=True,
            text=True,
            check=False,
            timeout=8,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # `gofmt -h` exits 2 while printing usage; treat binary existence as ok.
    if cmd[0] == "gofmt":
        return 0, "installed"
    if proc.returncode != 0:
        return proc.returncode, lines[0] if lines else f"exit {proc.returncode}"
    # `shellcheck --version` puts the version on line 2 (`version: 0.10.0`).
    for line in lines:
        if VERSION_RE.search(line):
            return 0, line
    return 0, lines[0] if lines else "ok"


def check_tool(
    spec: ToolSpec,
    *,
    env: dict[str, str],
    extra_dirs: list[Path],
) -> ToolStatus:
    """Inspect one tool on current PATH and fallback isolated directories."""
    bin_name = spec.binary or spec.name
    current_path = env.get("PATH", "")
    found = shutil.which(bin_name, path=current_path)
    needs_activation = False
    probe_env = env

    if found is None and extra_dirs:
        extra_path = os.pathsep.join(str(d) for d in extra_dirs)
        found = shutil.which(bin_name, path=extra_path)
        if found is not None:
            needs_activation = True
            probe_env = {**env, "PATH": f"{extra_path}{os.pathsep}{current_path}"}
            if spec.group == "learning" and "ELAN_HOME" not in probe_env:
                home = Path(env.get("HOME", str(Path.home())))
                xdg_data = Path(env.get("XDG_DATA_HOME", str(home / ".local/share")))
                learning_home = Path(env.get("XLAB_LEARNING_HOME", str(xdg_data / "xlab-learning")))
                probe_env["ELAN_HOME"] = str(learning_home / "elan")

    if found is None:
        return ToolStatus(
            name=spec.name,
            group=spec.group,
            level=spec.level,
            status="missing",
            found_path="-",
            detected_version="-",
            min_version=spec.min_version or "-",
            consumers=spec.consumers,
            note="not found",
            install_hint=spec.install_hint,
        )

    rc, version_line = _run_version(spec.version_cmd, env=probe_env)
    if rc != 0:
        return ToolStatus(
            name=spec.name,
            group=spec.group,
            level=spec.level,
            status="missing",
            found_path=found,
            detected_version="-",
            min_version=spec.min_version or "-",
            consumers=spec.consumers,
            note=f"probe failed: {version_line[:60]}",
            install_hint=spec.install_hint,
        )

    ver_match = VERSION_RE.search(version_line)
    detected = ver_match.group(1) if ver_match else version_line[:24]
    note = ""
    status = "ok"

    if spec.min_version and not _version_at_least(detected, spec.min_version):
        status = "warn"
        note = f"below min {spec.min_version}"
    elif needs_activation:
        status = "activate"
        note = f"installed at {Path(found).parent} (add to PATH or source tools/learning-env.sh)"

    if (
        spec.name == "g++"
        and _version_at_least(detected, "9.0")
        and not _version_at_least(detected, "10.0")
    ):
        suffix = "uses -std=c++2a fallback"
        note = f"{note}; {suffix}" if note else suffix

    return ToolStatus(
        name=spec.name,
        group=spec.group,
        level=spec.level,
        status=status,
        found_path=found,
        detected_version=detected,
        min_version=spec.min_version or "-",
        consumers=spec.consumers,
        note=note,
        install_hint=spec.install_hint,
    )


def check_submodules(root: Path = ROOT) -> list[ToolStatus]:
    """Verify whether the two pinned C++ submodules in `.gitmodules` are initialized."""
    pins = (
        (
            "submod:googletest",
            "cc/thirdparty/googletest/CMakeLists.txt",
            "cc/cclab, root CMake, labs/",
        ),
        ("submod:benchmark", "cc/thirdparty/benchmark/CMakeLists.txt", "cc/ccbench"),
    )
    results: list[ToolStatus] = []
    for name, marker_rel, consumers in pins:
        marker = root / marker_rel
        present = marker.is_file()
        results.append(
            ToolStatus(
                name=name,
                group="submodules",
                level="recommended",
                status="ok" if present else "missing",
                found_path=str(marker.parent) if present else "-",
                detected_version="initialized" if present else "uninitialized",
                min_version="pinned",
                consumers=consumers,
                note="" if present else "submodule not initialized",
                install_hint="bash tools/setup_tools.sh submodules",
            )
        )
    return results


def detect_host_summary() -> dict[str, str]:
    """Collect non-sensitive OS, arch, and glibc summary."""
    info = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
    }
    if info["os"] == "Linux":
        libc_name, libc_ver = platform.libc_ver()
        if libc_name:
            info["libc"] = f"{libc_name} {libc_ver}".strip()
    return info


def collect_report(
    *,
    root: Path = ROOT,
    groups: set[str] | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, object]:
    """Run all requested toolchain and submodule checks and return a structured report."""
    actual_env = dict(os.environ) if env is None else dict(env)
    versions = load_manifest_versions(root)
    extra_dirs = _extra_search_dirs(root, actual_env, versions)

    items: list[ToolStatus] = []
    for spec in build_tool_specs(versions):
        if groups and spec.group not in groups:
            continue
        items.append(check_tool(spec, env=actual_env, extra_dirs=extra_dirs))

    if not groups or "submodules" in groups:
        items.extend(check_submodules(root))

    counts = {
        "ok": sum(1 for item in items if item.status == "ok"),
        "activate": sum(1 for item in items if item.status == "activate"),
        "warn": sum(1 for item in items if item.status == "warn"),
        "missing_required": sum(
            1 for item in items if item.status == "missing" and item.level == "required"
        ),
        "missing_recommended": sum(
            1 for item in items if item.status == "missing" and item.level == "recommended"
        ),
        "missing_optional": sum(
            1 for item in items if item.status == "missing" and item.level == "optional"
        ),
    }
    return {
        "host": detect_host_summary(),
        "counts": counts,
        "items": [asdict(item) for item in items],
    }


def _render_text(report: dict[str, object]) -> None:
    host = report["host"]
    assert isinstance(host, dict)
    host_bits = [f"{k}={v}" for k, v in host.items()]
    print("=== xlab Toolchain & Dependency Doctor ===")
    print("Host:", ", ".join(host_bits))
    print()

    header = (
        f"{'TOOL':18s} {'GROUP':10s} {'LEVEL':11s} {'STATUS':8s} {'VERSION':14s} {'MIN':8s} NOTE"
    )
    print(header)
    print("-" * len(header))
    items = report["items"]
    assert isinstance(items, list)
    hints: list[str] = []
    for item in items:
        assert isinstance(item, dict)
        status_label = str(item["status"]).upper()
        print(
            f"{item['name']:18s} {item['group']:10s} {item['level']:11s} "
            f"{status_label:8s} {str(item['detected_version'])[:14]:14s} "
            f"{str(item['min_version'])[:8]:8s} {item['note']}"
        )
        if item["status"] in {"missing", "warn"} and item["install_hint"]:
            hint = f"  - {item['name']}: {item['install_hint']}"
            if hint not in hints:
                hints.append(hint)

    counts = report["counts"]
    assert isinstance(counts, dict)
    print()
    print(
        "Summary: "
        f"ok={counts['ok']}, activate={counts['activate']}, warn={counts['warn']}, "
        f"missing(required={counts['missing_required']}, "
        f"recommended={counts['missing_recommended']}, optional={counts['missing_optional']})"
    )
    if hints:
        print("\nSuggested install / fix commands:")
        for line in hints:
            print(line)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--group",
        action="append",
        choices=(
            "core",
            "python",
            "rust",
            "go",
            "ts",
            "cpp",
            "shell",
            "learning",
            "submodules",
            "optional",
        ),
        help="Filter output to one or more dependency groups (repeatable)",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON report")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 if any required tool is missing or below minimum version",
    )
    args = parser.parse_args(argv)

    groups = set(args.group) if args.group else None
    report = collect_report(groups=groups)

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        _render_text(report)

    counts = report["counts"]
    assert isinstance(counts, dict)
    if args.strict and (int(counts["missing_required"]) > 0):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
