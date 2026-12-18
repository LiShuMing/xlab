"""Explicit configuration: never search the home directory or mutate the environment."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, Field

try:
    from norma.llm.env import load_llm_env as _norma_load_llm_env
except ImportError:  # pragma: no cover - bare CI without sibling norma package
    _norma_load_llm_env = None


def _parse_bool(raw: str | None, *, default: bool = True) -> bool:
    if raw is None or not raw.strip():
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    return default


class LLMConfig(BaseModel):
    """Opt-in OpenAI-compatible service settings; do not serialize credentials."""

    base_url: str
    api_key: str = Field(repr=False, exclude=True)
    model: str
    timeout: int = Field(120, gt=0)
    trust_env: bool = True

    @classmethod
    def _from_mapping(cls, values: Mapping[str, str]) -> LLMConfig:
        return cls(
            base_url=values.get("LLM_BASE_URL", "https://api.openai.com/v1"),
            api_key=values.get("LLM_API_KEY", ""),
            model=values.get("LLM_MODEL", "gpt-4"),
            timeout=int(values.get("LLM_TIMEOUT", "120")),
            trust_env=_parse_bool(values.get("LLM_TRUST_ENV"), default=True),
        )

    @classmethod
    def from_env(cls) -> LLMConfig:
        """Read process environment only, without looking for any files."""
        if _norma_load_llm_env is not None:
            cfg = _norma_load_llm_env(read_file=False)
            return cls(
                base_url=cfg.base_url,
                api_key=cfg.api_key,
                model=cfg.model or "gpt-4",
                timeout=max(1, int(cfg.timeout_s)),
                trust_env=cfg.trust_env,
            )
        return cls._from_mapping(os.environ)

    @classmethod
    def from_env_file(cls, env_path: str) -> LLMConfig:
        """Read an explicitly named file, with its values overriding process settings.

        Missing files raise FileNotFoundError; values never leak into os.environ.
        """
        resolved = Path(env_path).expanduser()
        if not resolved.is_file():
            raise FileNotFoundError(f"Environment file does not exist: {resolved}")
        if _norma_load_llm_env is not None:
            cfg = _norma_load_llm_env(resolved, read_file=True, file_overrides_env=True)
            return cls(
                base_url=cfg.base_url,
                api_key=cfg.api_key,
                model=cfg.model or "gpt-4",
                timeout=max(1, int(cfg.timeout_s)),
                trust_env=cfg.trust_env,
            )
        values = dict(os.environ)
        for line in resolved.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator:
                raise ValueError("Invalid env-file line: expected KEY=VALUE")
            key, value = key.strip(), value.strip()
            if key in {"LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_TIMEOUT", "LLM_TRUST_ENV"}:
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                values[key] = value
        return cls._from_mapping(values)


class AppConfig(BaseModel):
    """Application configuration with an explicit artifact destination."""

    llm: LLMConfig
    work_dir: str
    log_level: str = "INFO"

    @classmethod
    def load(cls, env_path: str | None = None, *, work_dir: str) -> AppConfig:
        llm = LLMConfig.from_env_file(env_path) if env_path is not None else LLMConfig.from_env()
        return cls(llm=llm, work_dir=work_dir, log_level=os.getenv("LOG_LEVEL", "INFO"))
