"""Explicit configuration backed by ``norma.llm.env``."""

from __future__ import annotations

import os
from pathlib import Path

from norma.llm.env import load_llm_env
from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    """Opt-in OpenAI-compatible service settings; do not serialize credentials."""

    base_url: str
    api_key: str = Field(repr=False, exclude=True)
    model: str
    timeout: int = Field(120, gt=0)
    trust_env: bool = True

    @classmethod
    def from_env(cls) -> LLMConfig:
        """Read process environment only, without looking for any files."""
        cfg = load_llm_env(read_file=False)
        return cls(
            base_url=cfg.base_url,
            api_key=cfg.api_key,
            model=cfg.model or "gpt-4",
            timeout=max(1, int(cfg.timeout_s)),
            trust_env=cfg.trust_env,
        )

    @classmethod
    def from_env_file(cls, env_path: str) -> LLMConfig:
        """Read an explicitly named file, with its values overriding process settings.

        Missing files raise FileNotFoundError; values never leak into os.environ.
        """
        resolved = Path(env_path).expanduser()
        if not resolved.is_file():
            raise FileNotFoundError(f"Environment file does not exist: {resolved}")
        cfg = load_llm_env(resolved, read_file=True, file_overrides_env=True)
        return cls(
            base_url=cfg.base_url,
            api_key=cfg.api_key,
            model=cfg.model or "gpt-4",
            timeout=max(1, int(cfg.timeout_s)),
            trust_env=cfg.trust_env,
        )


class AppConfig(BaseModel):
    """Application configuration with an explicit artifact destination."""

    llm: LLMConfig
    work_dir: str
    log_level: str = "INFO"

    @classmethod
    def load(cls, env_path: str | None = None, *, work_dir: str) -> AppConfig:
        llm = LLMConfig.from_env_file(env_path) if env_path is not None else LLMConfig.from_env()
        return cls(llm=llm, work_dir=work_dir, log_level=os.getenv("LOG_LEVEL", "INFO"))
