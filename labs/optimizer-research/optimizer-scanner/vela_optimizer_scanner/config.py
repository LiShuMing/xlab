"""
Configuration module using Pydantic Settings for type-safe configuration management.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMConfig(BaseSettings):
    """LLM API configuration."""

    model_config = SettingsConfigDict(
        env_prefix="LLM_",
        env_file=None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = ""
    provider: str = "openai"
    timeout: int = 120

    @field_validator("api_key", mode="before")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        """Allow empty API key for local testing."""
        return v or ""


class AppConfig(BaseSettings):
    """Application-wide configuration."""

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = "INFO"

    @field_validator("log_level", mode="before")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """Validate log level is a valid Python logging level."""
        valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        v_upper = v.upper()
        if v_upper not in valid_levels:
            raise ValueError(f"Invalid log level: {v}. Must be one of {valid_levels}")
        return v_upper


class Settings(BaseSettings):
    """Central configuration container."""

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm: LLMConfig = Field(default_factory=LLMConfig)
    app: AppConfig = Field(default_factory=AppConfig)

    @property
    def llm_model(self) -> str:
        return self.llm.model

    @property
    def llm_base_url(self) -> str:
        return self.llm.base_url

    @property
    def llm_api_key(self) -> str:
        return self.llm.api_key

    @property
    def llm_timeout(self) -> int:
        return self.llm.timeout


def get_settings(env_file: Path | None = None) -> Settings:
    """Read process environment, and only an explicitly selected dotenv file."""
    if env_file is not None and not Path(env_file).is_file():
        raise ValueError(f"Explicit environment file does not exist: {env_file}")
    return Settings(
        llm=LLMConfig(_env_file=env_file),
        app=AppConfig(_env_file=env_file),
        _env_file=None,
    )


def get_openai_client():
    """Get an OpenAI-compatible client instance."""
    from openai import OpenAI

    settings = get_settings()
    return OpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        timeout=settings.llm_timeout,
    )


# Legacy backward compatibility
def __getattr__(name: str):
    settings = get_settings()
    legacy_attrs = {
        "LLM_BASE_URL": settings.llm_base_url,
        "LLM_API_KEY": settings.llm_api_key,
        "LLM_MODEL": settings.llm_model,
        "LLM_TIMEOUT": settings.llm_timeout,
    }
    if name in legacy_attrs:
        return legacy_attrs[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
