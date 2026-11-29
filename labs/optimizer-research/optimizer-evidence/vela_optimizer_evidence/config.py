"""Explicit configuration: never search the home directory or mutate the environment."""

import os
from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    """Opt-in OpenAI-compatible service settings; do not serialize credentials."""

    base_url: str
    api_key: str = Field(repr=False, exclude=True)
    model: str
    timeout: int = Field(120, gt=0)

    @classmethod
    def _from_mapping(cls, values: Mapping[str, str]) -> "LLMConfig":
        return cls(
            base_url=values.get("LLM_BASE_URL", "https://api.openai.com/v1"),
            api_key=values.get("LLM_API_KEY", ""),
            model=values.get("LLM_MODEL", "gpt-4"),
            timeout=int(values.get("LLM_TIMEOUT", "120")),
        )

    @classmethod
    def from_env(cls) -> "LLMConfig":
        """Read process environment only, without looking for any files."""
        return cls._from_mapping(os.environ)

    @classmethod
    def from_env_file(cls, env_path: str) -> "LLMConfig":
        """Read an explicitly named file, with its values overriding process settings.

        Supports plain KEY=VALUE lines and matching single/double quotes, without
        shell expansion, command execution, interpolation, or export directives.
        Missing files are errors; values never leak into os.environ.
        """
        values = dict(os.environ)
        for line in Path(env_path).expanduser().read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator:
                raise ValueError("Invalid env-file line: expected KEY=VALUE")
            key, value = key.strip(), value.strip()
            if key in {"LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_TIMEOUT"}:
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
    def load(cls, env_path: str | None = None, *, work_dir: str) -> "AppConfig":
        llm = LLMConfig.from_env_file(env_path) if env_path is not None else LLMConfig.from_env()
        return cls(llm=llm, work_dir=work_dir, log_level=os.getenv("LOG_LEVEL", "INFO"))
