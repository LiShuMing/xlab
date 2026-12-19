#!/usr/bin/env python3
"""Compile each public C++ header in an otherwise empty translation unit."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
compiler = os.environ.get("CXX", "g++")


def detect_cxx_std(cxx: str) -> str:
    """Select the newest C++ standard flag supported by the active compiler."""
    for flag in ("-std=c++20", "-std=c++2a", "-std=c++17"):
        probe = subprocess.run(
            [cxx, flag, "-x", "c++", "-fsyntax-only", "-"],
            input="int main() { return 0; }\n",
            text=True,
            capture_output=True,
            check=False,
        )
        if probe.returncode == 0:
            return flag
    raise SystemExit(f"Compiler {cxx!r} does not support -std=c++20/-std=c++2a/-std=c++17")


std_flag = detect_cxx_std(compiler)
headers = sorted((ROOT / "include").rglob("*.hpp"))
for header in headers:
    subprocess.run(
        [
            compiler,
            std_flag,
            "-Wall",
            "-Wextra",
            "-Wpedantic",
            "-Werror",
            "-I",
            str(ROOT / "include"),
            "-x",
            "c++",
            "-fsyntax-only",
            "-",
        ],
        input=f'#include "{header}"\n',
        text=True,
        check=True,
    )
print(f"Validated {len(headers)} independent public headers ({compiler} {std_flag})")
subprocess.run(
    [
        compiler,
        std_flag,
        "-Wall",
        "-Wextra",
        "-Wpedantic",
        "-Werror",
        "-I",
        str(ROOT / "include"),
        "-x",
        "c++",
        "-fsyntax-only",
        "-",
    ],
    input="".join(f'#include "{header}"\n' for header in headers),
    text=True,
    check=True,
)
print("Validated combined public-header translation unit")
