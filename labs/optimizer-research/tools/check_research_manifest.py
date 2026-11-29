#!/usr/bin/env python3
"""Verify published research files against the copy-first migration manifest."""

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "migration-manifest.json"


def check_file(relative: str, expected_hash: str, expected_mode: str) -> None:
    path = ROOT / relative
    if Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError(f"Invalid manifest destination: {relative}")
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or symlink destination: {relative}")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
        raise ValueError(f"Hash mismatch: {relative}; refresh reviewed migration manifest")
    mode = "100755" if path.stat().st_mode & 0o111 else "100644"
    if mode != expected_mode:
        raise ValueError(f"Mode mismatch: {relative}")


def main() -> None:
    manifest = json.loads(MANIFEST.read_text())
    assert manifest["copy_first"] and not manifest["source_deletions"]
    checked = set()
    for entry in manifest["entries"]:
        destination = entry["destination_path"]
        if destination is None:
            assert entry["exclusion_reason"]
            continue
        check_file(destination, entry["destination_sha256"], entry["destination_git_mode"])
        if destination in checked:
            raise ValueError(f"Duplicate destination: {destination}")
        checked.add(destination)
    for entry in manifest["additions"]:
        check_file(entry["path"], entry["sha256"], entry["git_mode"])
        if entry["path"] in checked:
            raise ValueError(f"Duplicate addition: {entry['path']}")
        checked.add(entry["path"])
    listed = (
        subprocess.check_output(
            [
                "git",
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
                "--",
                ".",
            ],
            cwd=ROOT,
        )
        .decode()
        .split("\0")
    )
    actual = set(filter(None, listed)) - {
        ".gitignore",
        "ruff.toml",
        "migration-manifest.json",
        "tools/check_research_manifest.py",
    }
    if actual != checked:
        raise ValueError(
            f"Research inventory mismatch: unexpected={sorted(actual - checked)}, "
            f"missing={sorted(checked - actual)}"
        )
    if not checked:
        raise ValueError("Manifest contains no destination files")
    print(f"Verified {len(checked)} research destination hashes and modes")


if __name__ == "__main__":
    main()
