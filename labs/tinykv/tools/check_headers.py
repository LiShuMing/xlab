#!/usr/bin/env python3
"""Compile each public C++ header in an otherwise empty translation unit."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
compiler = os.environ.get("CXX", "g++")
headers = sorted((ROOT / "include").rglob("*.hpp"))
for header in headers:
    subprocess.run(
        [
            compiler,
            "-std=c++20",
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
print(f"Validated {len(headers)} independent public headers")
subprocess.run(
    [
        compiler,
        "-std=c++20",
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
