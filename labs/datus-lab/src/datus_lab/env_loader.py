"""Allowlist-only loader for LLM_* variables from $HOME/.env.

Only the explicitly declared LLM_* keys are read into child-process environments.
Unrelated secrets in ~/.env are never forwarded to Datus, and secret values are
never returned by diagnostic inspection helpers.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

LLM_ENV_ALLOWLIST: tuple[str, ...] = (
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
    "LLM_TIMEOUT",
)
LLM_REQUIRED_KEYS: tuple[str, ...] = (
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
)


def default_env_file() -> Path:
    """Resolve the user's dotenv path without hardcoding a home directory."""
    override = os.environ.get("DATUS_ENV_FILE", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / ".env").resolve()


def _parse_allowlisted_dotenv(
    env_file: Path, allowlist: tuple[str, ...] = LLM_ENV_ALLOWLIST
) -> dict[str, str]:
    """Parse only allowlisted KEY=VALUE lines from a dotenv file."""
    if not env_file.is_file():
        return {}
    allowed = set(allowlist)
    parsed: dict[str, str] = {}
    for raw_line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, raw_val = line.split("=", 1)
        key = key.strip()
        if key not in allowed:
            continue
        value = raw_val.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if value:
            parsed[key] = value
    return parsed


def load_llm_env(
    env_file: Path | None = None,
    *,
    base_environ: dict[str, str] | None = None,
) -> dict[str, str]:
    """Load only allowlisted LLM_* values, giving process env priority over dotenv."""
    source_env = os.environ if base_environ is None else base_environ
    resolved_file = env_file if env_file is not None else default_env_file()
    from_file = _parse_allowlisted_dotenv(resolved_file)

    merged: dict[str, str] = {}
    for key in LLM_ENV_ALLOWLIST:
        env_val = source_env.get(key, "").strip()
        if env_val:
            merged[key] = env_val
        elif key in from_file:
            merged[key] = from_file[key]
    return merged


def inspect_llm_env(
    env_file: Path | None = None,
    *,
    base_environ: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return non-secret availability diagnostics for LLM_* variables.

    Never returns raw API keys, URLs, or model identifiers.
    """
    resolved_file = env_file if env_file is not None else default_env_file()
    loaded = load_llm_env(resolved_file, base_environ=base_environ)
    present_keys = [key for key in LLM_ENV_ALLOWLIST if key in loaded]
    missing_required = [key for key in LLM_REQUIRED_KEYS if key not in loaded]

    url = loaded.get("LLM_BASE_URL", "").lower()
    if not url:
        endpoint_scope = "unset"
    elif url.startswith(
        ("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost")
    ):
        endpoint_scope = "loopback"
    else:
        endpoint_scope = "remote"

    return {
        "env_file_exists": resolved_file.is_file(),
        "env_llm_keys_present": present_keys,
        "env_llm_missing_required": missing_required,
        "env_llm_ready": not missing_required,
        "env_llm_endpoint_scope": endpoint_scope,
    }
