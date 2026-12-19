"""Configuration loader from ~/.env file backed directly by ``norma.llm.env``.

Reads OpenAI/Anthropic-compatible API credentials and runtime settings via an explicit
allowlist. Process environment variables take precedence over .env file values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from norma.llm.env import load_llm_env


@dataclass
class ModelConfig:
    """Configuration for a single model endpoint."""

    name: str
    base_url: str = "https://api.openai.com/v1"
    api_key: str = field(default="", repr=False)
    provider: str = "openai"
    temperature: float | None = 0.0
    seed: int | None = 42
    max_tokens: int = 4096
    max_concurrent: int = 4
    timeout: float = 120.0
    reasoning_effort: str | None = None
    enable_thinking: bool | None = None
    extra_body: dict[str, Any] = field(default_factory=dict)
    trust_env: bool = True
    max_retries: int = 5


@dataclass
class BenchmarkConfig:
    """Top-level configuration for the benchmark framework."""

    default_model: str = ""
    models: dict[str, ModelConfig] = field(default_factory=dict)
    results_dir: Path = Path("results")


def _env_path() -> Path:
    """Return path to ~/.env file."""
    return Path.home() / ".env"


def load_config(env_file: Path | None = None) -> BenchmarkConfig:
    """Load benchmark configuration from ~/.env via ``norma.llm.env.load_llm_env``.

    Supported keys:
        LLM_BASE_URL       - default API base URL
        LLM_API_KEY        - default API key
        LLM_MODEL          - default model name
        LLM_PROVIDER       - 'openai' (default) or 'anthropic'
        LLM_MAX_CONCURRENT - max concurrent API calls (default: 4)
        LLM_TIMEOUT        - per-request timeout in seconds (default: 120)
        LLM_MAX_TOKENS     - max tokens per response (default: 4096)
        LLM_TRUST_ENV      - inherit HTTP(S)_PROXY env vars (default: true)

    Multi-model format:
        LLM_MODEL_1=name,base_url,api_key
        LLM_MODEL_2=name,base_url,api_key
    """
    path = env_file or _env_path()
    env_cfg = load_llm_env(path, read_file=True)
    config = BenchmarkConfig(default_model=env_cfg.model)
    if env_cfg.model:
        config.models[env_cfg.model] = ModelConfig(
            name=env_cfg.model,
            base_url=env_cfg.base_url,
            api_key=env_cfg.api_key,
            provider=env_cfg.provider,
            max_concurrent=env_cfg.max_concurrent,
            timeout=env_cfg.timeout_s,
            max_tokens=env_cfg.max_tokens,
            trust_env=env_cfg.trust_env,
        )
    for model_name, (model_url, model_key) in env_cfg.extra_models.items():
        config.models[model_name] = ModelConfig(
            name=model_name,
            base_url=model_url.rstrip("/"),
            api_key=model_key or env_cfg.api_key,
            provider=env_cfg.provider,
            max_concurrent=env_cfg.max_concurrent,
            timeout=env_cfg.timeout_s,
            max_tokens=env_cfg.max_tokens,
            trust_env=env_cfg.trust_env,
        )
    return config


def get_model_config(config: BenchmarkConfig, model_name: str | None = None) -> ModelConfig:
    """Get model config by name, falling back to default model."""
    if model_name and model_name in config.models:
        return config.models[model_name]
    if config.default_model and config.default_model in config.models:
        return config.models[config.default_model]
    if config.models:
        return next(iter(config.models.values()))
    raise ValueError("No model configured. Set LLM_MODEL, LLM_BASE_URL, and LLM_API_KEY in ~/.env")
