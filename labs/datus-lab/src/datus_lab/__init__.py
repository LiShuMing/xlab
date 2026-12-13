"""datus-lab: local verification harness for Datus-agent mechanisms and OTLP observability."""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "default_cygnus_repo",
    "default_datus_repo",
    "lab_root",
    "local_root",
]


def lab_root() -> Path:
    """Return the root directory of labs/datus-lab."""
    return Path(__file__).resolve().parents[2]


def local_root() -> Path:
    """Return the gitignored local runtime directory for this lab."""
    override = os.environ.get("DATUS_LAB_LOCAL", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return lab_root() / ".local"


def default_datus_repo() -> Path:
    """Resolve the external Datus-agent checkout without hardcoding a user path."""
    override = os.environ.get("DATUS_REPO", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / "work" / "Datus-agent").resolve()


def default_cygnus_repo() -> Path:
    """Resolve the optional private Cygnus checkout without hardcoding a user path."""
    override = os.environ.get("CYGNUS_REPO", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / "work" / "cygnus").resolve()
