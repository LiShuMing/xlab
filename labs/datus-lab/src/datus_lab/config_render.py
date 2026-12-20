"""Render an isolated Datus-agent YAML configuration inside gitignored .local/."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from datus_lab import default_datus_repo, lab_root, local_root

VALID_KB_MODES = ("vector", "fts")
VALID_SANDBOX_MODES = ("normal", "strict")
VALID_TARGET_MODELS = ("env_llm", "local_openai")
VALID_ENV_LLM_TYPES = ("openai", "qwen", "deepseek", "claude", "gemini")


@dataclass(frozen=True)
class RenderOptions:
    """Options controlling the rendered .local/conf/agent.yml file."""

    datus_repo: Path
    local_dir: Path
    kb_mode: str = "vector"
    sandbox_mode: str = "normal"
    otlp_enabled: bool = True
    otlp_endpoint: str = "http://127.0.0.1:4318/v1/traces"
    target_model: str = "env_llm"
    env_llm_type: str = "openai"
    local_model_url: str = "http://127.0.0.1:8000/v1"
    local_model_name: str = "local-model"


def _sqlite_uri(path: Path) -> str:
    return f"sqlite:///{path.resolve()}"


def _duckdb_uri(path: Path) -> str:
    return f"duckdb:///{path.resolve()}"


def render_agent_config(options: RenderOptions, output_path: Path | None = None) -> Path:
    """Validate options, prepare .local directories, and render agent.yml."""
    if options.kb_mode not in VALID_KB_MODES:
        raise ValueError(
            f"Unsupported kb_mode {options.kb_mode!r}; expected one of {VALID_KB_MODES}"
        )
    if options.sandbox_mode not in VALID_SANDBOX_MODES:
        raise ValueError(
            f"Unsupported sandbox_mode {options.sandbox_mode!r}; expected one of {VALID_SANDBOX_MODES}"
        )
    if options.target_model not in VALID_TARGET_MODELS:
        raise ValueError(
            f"Unsupported target_model {options.target_model!r}; expected one of {VALID_TARGET_MODELS}"
        )
    if options.env_llm_type not in VALID_ENV_LLM_TYPES:
        raise ValueError(
            f"Unsupported env_llm_type {options.env_llm_type!r}; expected one of {VALID_ENV_LLM_TYPES}"
        )

    template_path = lab_root() / "configs" / "agent.otlp.yml.tmpl"
    template = template_path.read_text(encoding="utf-8")

    local_dir = options.local_dir.resolve()
    datus_home = local_dir / "datus_home"
    workspace_dir = local_dir / "workspace"
    conf_dir = local_dir / "conf"
    data_dir = local_dir / "data"
    for directory in (datus_home, workspace_dir, conf_dir, data_dir):
        directory.mkdir(parents=True, exist_ok=True)

    sample_dir = options.datus_repo.resolve() / "datus" / "sample_data"
    california_db = sample_dir / "california_schools" / "california_schools.sqlite"
    src_duckdb_demo = sample_dir / "duckdb-demo.duckdb"
    # Stage a working copy of duckdb-demo.duckdb inside .local/data/ so DuckDB
    # file-format touches never dirty the upstream $DATUS_REPO git checkout.
    duckdb_demo = data_dir / "duckdb-demo.duckdb"
    if src_duckdb_demo.is_file() and not duckdb_demo.is_file():
        shutil.copy2(src_duckdb_demo, duckdb_demo)
    local_files_db = datus_home / "local_files.duckdb"

    replacements = {
        "__DATUS_HOME__": str(datus_home),
        "__TARGET_MODEL__": options.target_model,
        "__ENV_LLM_TYPE__": options.env_llm_type,
        "__LOCAL_MODEL_URL__": options.local_model_url,
        "__LOCAL_MODEL_NAME__": options.local_model_name,
        "__KB_SEARCH_MODE__": options.kb_mode,
        "__SANDBOX_MODE__": options.sandbox_mode,
        "__OTLP_ENABLED__": "true" if options.otlp_enabled else "false",
        "__OTLP_ENDPOINT__": options.otlp_endpoint,
        "__CALIFORNIA_SCHOOLS_URI__": _sqlite_uri(california_db),
        "__DUCKDB_DEMO_URI__": _duckdb_uri(duckdb_demo),
        "__LOCAL_FILES_URI__": _duckdb_uri(local_files_db),
    }

    rendered = template
    for marker, value in replacements.items():
        rendered = rendered.replace(marker, value)

    destination = output_path.resolve() if output_path is not None else conf_dir / "agent.yml"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(rendered, encoding="utf-8")
    return destination


def default_render_options(
    *,
    kb_mode: str = "vector",
    sandbox_mode: str = "normal",
    otlp_enabled: bool = True,
    otlp_endpoint: str = "http://127.0.0.1:4318/v1/traces",
    target_model: str | None = None,
    env_llm_type: str = "openai",
    local_model_url: str | None = None,
    local_model_name: str = "local-model",
    datus_repo: Path | None = None,
    local_dir: Path | None = None,
) -> RenderOptions:
    """Build RenderOptions defaulting to ~/.env LLM_* (`env_llm`) or local OpenAI."""
    resolved_target = target_model or ("local_openai" if local_model_url else "env_llm")
    return RenderOptions(
        datus_repo=datus_repo or default_datus_repo(),
        local_dir=local_dir or local_root(),
        kb_mode=kb_mode,
        sandbox_mode=sandbox_mode,
        otlp_enabled=otlp_enabled,
        otlp_endpoint=otlp_endpoint,
        target_model=resolved_target,
        env_llm_type=env_llm_type,
        local_model_url=local_model_url or "http://127.0.0.1:8000/v1",
        local_model_name=local_model_name,
    )
