#!/usr/bin/env python3
"""Check staged or committed Git objects for hygiene, portability, and credential hazards.

Shared by `.githooks/pre-commit` (staged index) and CI (`--base` / `--head` commit ranges)
so repository safety rules are enforced identically locally and in pull requests.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
DEFAULT_MAX_BYTES = 512 * 1024

WINDOWS_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", re.I)
WINDOWS_BAD_CHARS = set('<>:"\\|?*')

SECRET_FILENAMES = frozenset(
    {
        ".env",
        ".secrect_key",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
    }
)
SECRET_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".jks"})

CONTENT_PATTERNS = (
    ("private key material", re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("AWS access key ID", re.compile(rb"\bAKIA[0-9A-Z]{16}\b")),
    ("Aliyun access key ID", re.compile(rb"\bLTAI[0-9A-Za-z]{16,24}\b")),
    ("GitHub personal access token", re.compile(rb"\bghp_[A-Za-z0-9]{20,}\b")),
    ("GitHub fine-grained token", re.compile(rb"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("OpenAI/API secret key", re.compile(rb"\bsk-[A-Za-z0-9]{20,}\b")),
)

CONTENT_SCAN_SKIP = frozenset(
    {
        ".githooks/pre-commit",
        "RULES.md",
        "tools/check_repo_hygiene.py",
        "tools/test_hooks.py",
        "tools/test_repo_hygiene.py",
    }
)


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], stderr=subprocess.PIPE)


def resolve(ref: str) -> str:
    if ref == EMPTY_TREE:
        return ref
    return git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def _parse_modes(raw: bytes) -> dict[str, str]:
    modes: dict[str, str] = {}
    text = raw.decode("utf-8", errors="surrogateescape").rstrip("\0")
    for entry in text.split("\0"):
        if entry:
            meta, name = entry.split("\t", 1)
            modes[name] = meta.split()[0]
    return modes


def check(
    base: str | None = None,
    head: str | None = None,
    *,
    max_bytes: int | None = None,
    allow_large: bool | None = None,
) -> list[str]:
    if bool(base) != bool(head):
        raise ValueError("--base and --head must be supplied together")

    limit = (
        max_bytes
        if max_bytes is not None
        else int(os.environ.get("XLAB_MAX_STAGED_BYTES", str(DEFAULT_MAX_BYTES)))
    )
    skip_size = (
        allow_large if allow_large is not None else os.environ.get("ALLOW_LARGE_FILES") == "1"
    )

    if base and head:
        base_sha = resolve(base)
        head_sha = resolve(head)
        diff_args = [
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--name-only",
            "-z",
            "--diff-filter=ACMT",
            base_sha,
            head_sha,
            "--",
        ]
        content_ref = head_sha
    else:
        diff_args = [
            "diff",
            "--cached",
            "--name-only",
            "-z",
            "--diff-filter=ACMR",
            "--",
        ]
        content_ref = ""

    raw_paths = git(*diff_args).decode("utf-8", errors="surrogateescape")
    paths = [p for p in raw_paths.split("\0") if p]
    if not paths:
        return []

    if content_ref:
        modes = _parse_modes(git("ls-tree", "-r", "-z", content_ref))
    else:
        modes = _parse_modes(git("ls-files", "-s", "-z", "--", *paths))

    errors: list[str] = []

    for path in paths:
        posix = PurePosixPath(path)
        parts = posix.parts
        name = posix.name

        if ".obsidian" in parts:
            errors.append(f"{path}: Obsidian IDE state (.obsidian/) must not be committed")
        if ".local" in parts:
            errors.append(f"{path}: local runtime directory (.local/) must not be committed")
        if (
            name in SECRET_FILENAMES
            or (name.startswith(".env.") and name != ".env.example")
            or posix.suffix.lower() in SECRET_SUFFIXES
        ):
            errors.append(f"{path}: secret/credential filename blocked by repository hygiene check")

        for part in parts:
            if (
                part.endswith((" ", "."))
                or any(ch in WINDOWS_BAD_CHARS for ch in part)
                or WINDOWS_RESERVED.match(part)
            ):
                errors.append(f"{path}: Windows-incompatible path segment {part!r}")
                break

        if modes.get(path) == "160000":
            continue

        blob = git("show", f"{content_ref}:{path}")

        if not skip_size and len(blob) > limit:
            errors.append(
                f"{path}: blob size {len(blob)} bytes exceeds {limit} bytes "
                "(set ALLOW_LARGE_FILES=1 to override if intentional)"
            )

        if path in CONTENT_SCAN_SKIP or b"\0" in blob:
            continue

        for label, pattern in CONTENT_PATTERNS:
            if pattern.search(blob):
                errors.append(f"{path}: matched blocked credential pattern ({label})")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Base commit/tree SHA for range check (used in CI)")
    parser.add_argument("--head", help="Head commit SHA for range check (used in CI)")
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=None,
        help="Override maximum blob size in bytes (default: 524288)",
    )
    parser.add_argument(
        "--allow-large",
        action="store_true",
        help="Skip blob size limit check",
    )
    args = parser.parse_args()

    try:
        errors = check(
            args.base,
            args.head,
            max_bytes=args.max_bytes,
            allow_large=True if args.allow_large else None,
        )
    except (ValueError, subprocess.CalledProcessError) as exc:
        print(f"repo-hygiene: could not inspect Git objects: {exc}", file=sys.stderr)
        return 2

    if errors:
        print("repo-hygiene: blocked changes:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("Repository hygiene checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
