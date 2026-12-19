"""Declarative Execution Profiles for extensible parameter-matrix benchmarking.

Parameter profiles live alongside benchmark suites as standard Markdown files::

    benchmarks/
      profiles/
        fair-default.md       # Model-default sampling, 4096 floor, interleaved reasoning
        generous-8k.md        # 8192 token floor for deep-thinking models
        thinking-low.md       # Low reasoning effort (fast GLM/Qwen/DeepSeek)
        thinking-off.md       # Disable thinking where supported (safe fallback for GLM)
        greedy-t0.md          # Control arm: temperature=0.0, seed=42, no reasoning echo
        tight-1536.md         # Tight 1536 token budget stress test
        json-compat.md        # Downgrade strict json_schema to json_object

Zero external dependencies: reuses ``parse_markdown_document`` from ``loader.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios.loader import (
    DEFAULT_BENCHMARKS_DIR,
    _extract_fenced_json,
    parse_markdown_document,
)

DEFAULT_PROFILES_DIR = DEFAULT_BENCHMARKS_DIR / "profiles"

VALID_THINKING_MODES = frozenset({"default", "low", "off"})
VALID_RESPONSE_FORMAT_MODES = frozenset({"native", "json_object", "prompt_only"})


@dataclass(frozen=True)
class ExecutionProfile:
    """Declarative API invocation profile applied across models and suites."""

    name: str
    description: str
    order: int = 100
    temperature: float | None = None
    seed: int | None = None
    max_tokens_override: int | None = None
    max_tokens_floor: int | None = None
    thinking: str = "default"
    preserve_reasoning_history: bool = True
    response_format_mode: str = "native"
    extra_body: dict[str, Any] = field(default_factory=dict)
    source_path: Path | None = None

    def resolve_max_tokens(
        self, case_max_tokens: int, *, explicit_override: int | None = None
    ) -> int:
        """Compute effective max_tokens for a case under this profile."""
        if explicit_override is not None:
            return explicit_override
        if self.max_tokens_override is not None:
            return self.max_tokens_override
        if self.max_tokens_floor is not None:
            return max(case_max_tokens, self.max_tokens_floor)
        return case_max_tokens

    def resolve_response_format(
        self, case_response_format: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        """Apply profile response_format_mode (native / json_object / prompt_only)."""
        if case_response_format is None:
            return None
        if self.response_format_mode == "native":
            return case_response_format
        if self.response_format_mode == "json_object":
            return {"type": "json_object"}
        return None

    def resolve_thinking_options(self, model_name: str) -> tuple[str | None, dict[str, Any]]:
        """Resolve model-safe (reasoning_effort, extra_body) for this profile."""
        lower = model_name.strip().lower()
        merged_extra = dict(self.extra_body)
        if self.thinking == "default" or lower == "auto":
            return None, merged_extra
        if self.thinking == "low":
            return "low", merged_extra
        if self.thinking == "off":
            # Some gateways (e.g. glm-5.4) reject enable_thinking=False with HTTP 400.
            if lower.startswith("glm-5.4"):
                return "low", merged_extra
            merged_extra["enable_thinking"] = False
            return None, merged_extra
        return None, merged_extra

    def apply_to_config(self, model_config: ModelConfig) -> ModelConfig:
        """Return a ModelConfig copy with this profile's sampling overrides applied."""
        return replace(
            model_config,
            temperature=self.temperature,
            seed=self.seed,
        )

    def to_metadata(self) -> dict[str, Any]:
        """Serialize effective profile settings for report provenance."""
        return {
            "profile": self.name,
            "temperature": self.temperature,
            "seed": self.seed,
            "max_tokens_override": self.max_tokens_override,
            "max_tokens_floor": self.max_tokens_floor,
            "thinking": self.thinking,
            "preserve_reasoning_history": self.preserve_reasoning_history,
            "response_format_mode": self.response_format_mode,
            "extra_body": dict(self.extra_body),
        }


def _opt_int(val: Any, *, field_name: str, path: Path) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{path}: {field_name!r} must be an integer or null, got {val!r}")
    if val <= 0:
        raise ValueError(f"{path}: {field_name!r} must be > 0, got {val}")
    return val


def _opt_float(val: Any, *, field_name: str, path: Path) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{path}: {field_name!r} must be a number or null, got {val!r}")
    return float(val)


def load_profile(profile_path: Path) -> ExecutionProfile:
    """Load and strictly validate a Markdown execution profile."""
    fm, sections = parse_markdown_document(
        profile_path.read_text(encoding="utf-8"), profile_path
    )
    name = str(fm.get("profile") or profile_path.stem).strip()
    description = str(fm.get("description") or "").strip()
    if not name or not description:
        raise ValueError(f"{profile_path}: frontmatter 'profile' and 'description' are required")

    order = int(fm.get("order", 100))
    temperature = _opt_float(fm.get("temperature"), field_name="temperature", path=profile_path)
    raw_seed = fm.get("seed")
    if raw_seed is None or raw_seed == "":
        seed: int | None = None
    elif isinstance(raw_seed, bool) or not isinstance(raw_seed, int):
        raise ValueError(f"{profile_path}: 'seed' must be an integer or null, got {raw_seed!r}")
    else:
        seed = raw_seed

    max_tokens_override = _opt_int(
        fm.get("max_tokens_override"), field_name="max_tokens_override", path=profile_path
    )
    max_tokens_floor = _opt_int(
        fm.get("max_tokens_floor"), field_name="max_tokens_floor", path=profile_path
    )

    thinking = str(fm.get("thinking") or "default").strip()
    if thinking not in VALID_THINKING_MODES:
        raise ValueError(f"{profile_path}: invalid thinking mode {thinking!r}")

    preserve_raw = fm.get("preserve_reasoning_history", True)
    if not isinstance(preserve_raw, bool):
        raise ValueError(
            f"{profile_path}: 'preserve_reasoning_history' must be bool, got {preserve_raw!r}"
        )

    rf_mode = str(fm.get("response_format_mode") or "native").strip()
    if rf_mode not in VALID_RESPONSE_FORMAT_MODES:
        raise ValueError(f"{profile_path}: invalid response_format_mode {rf_mode!r}")

    extra_body: dict[str, Any] = {}
    if "Extra Body" in sections:
        parsed_extra = _extract_fenced_json(
            sections["Extra Body"], path=profile_path, section="Extra Body"
        )
        if not isinstance(parsed_extra, dict):
            raise ValueError(f"{profile_path}: '## Extra Body' must be a JSON object")
        extra_body = parsed_extra

    return ExecutionProfile(
        name=name,
        description=description,
        order=order,
        temperature=temperature,
        seed=seed,
        max_tokens_override=max_tokens_override,
        max_tokens_floor=max_tokens_floor,
        thinking=thinking,
        preserve_reasoning_history=preserve_raw,
        response_format_mode=rf_mode,
        extra_body=extra_body,
        source_path=profile_path,
    )


def resolve_profiles_dir(
    *, benchmarks_dir: Path | None = None, profiles_dir: Path | None = None
) -> Path:
    """Resolve the active profiles directory (explicit override -> benchmarks_dir/profiles -> built-in)."""
    if profiles_dir is not None:
        return profiles_dir.resolve()
    if benchmarks_dir is not None:
        candidate = (benchmarks_dir / "profiles").resolve()
        if candidate.is_dir():
            return candidate
    return DEFAULT_PROFILES_DIR.resolve()


def discover_profiles(
    *, benchmarks_dir: Path | None = None, profiles_dir: Path | None = None
) -> dict[str, ExecutionProfile]:
    """Discover and validate all ``*.md`` execution profiles ordered by ``order`` then name."""
    root = resolve_profiles_dir(benchmarks_dir=benchmarks_dir, profiles_dir=profiles_dir)
    if not root.is_dir():
        return {}
    profiles: list[ExecutionProfile] = []
    seen: set[str] = set()
    for p in sorted(root.glob("*.md")):
        if p.name in {"README.md", "FORMAT.md"}:
            continue
        prof = load_profile(p)
        if prof.name in seen:
            raise ValueError(f"Duplicate profile name {prof.name!r} in {root}")
        seen.add(prof.name)
        profiles.append(prof)
    profiles.sort(key=lambda item: (item.order, item.name))
    return {p.name: p for p in profiles}


def default_profile(
    *, benchmarks_dir: Path | None = None, profiles_dir: Path | None = None
) -> ExecutionProfile:
    """Return the canonical ``fair-default`` profile (or a safe fallback if custom dir omits it)."""
    profiles = discover_profiles(benchmarks_dir=benchmarks_dir, profiles_dir=profiles_dir)
    if "fair-default" in profiles:
        return profiles["fair-default"]
    return ExecutionProfile(
        name="fair-default",
        description="Model-default sampling, 4096 token floor, interleaved reasoning preserved",
        order=10,
        temperature=None,
        seed=None,
        max_tokens_floor=4096,
        thinking="default",
        preserve_reasoning_history=True,
        response_format_mode="native",
    )


def parse_model_profile_specs(
    raw_specs: str,
    available_profiles: dict[str, ExecutionProfile],
    *,
    fallback_profile: ExecutionProfile,
) -> list[tuple[str, ExecutionProfile]]:
    """Parse ``model[:profile],model2[:profile2]`` into ``(model_name, ExecutionProfile)`` pairs."""
    pairs: list[tuple[str, ExecutionProfile]] = []
    for raw_item in raw_specs.split(","):
        item = raw_item.strip()
        if not item:
            continue
        if ":" in item:
            model_name, profile_name = item.rsplit(":", 1)
            model_name = model_name.strip()
            profile_name = profile_name.strip()
            if not model_name:
                raise ValueError(f"Empty model name in model-profile spec: {item!r}")
            if profile_name not in available_profiles:
                valid = ", ".join(sorted(available_profiles))
                raise ValueError(
                    f"Unknown profile {profile_name!r} for model {model_name!r}. Valid: {valid}"
                )
            pairs.append((model_name, available_profiles[profile_name]))
        else:
            pairs.append((item, fallback_profile))
    if not pairs:
        raise ValueError("At least one model must be specified")
    return pairs


__all__ = [
    "DEFAULT_PROFILES_DIR",
    "VALID_RESPONSE_FORMAT_MODES",
    "VALID_THINKING_MODES",
    "ExecutionProfile",
    "default_profile",
    "discover_profiles",
    "load_profile",
    "parse_model_profile_specs",
    "resolve_profiles_dir",
]
