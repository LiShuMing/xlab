"""Markdown-backed scenario suite catalog and compatibility builders.

All benchmark problems, schemas, tool specs, vision parameters, and grading oracles
are maintained as standardized Markdown files under ``benchmarks/<suite>/`` (see
``benchmarks/FORMAT.md``). This module provides dynamic discovery and thin
backward-compatible builder helpers over ``llm_benchmark.scenarios.loader``.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Any

from llm_benchmark.api.client import DecisionAPIResponse
from llm_benchmark.scenarios.graders import grade_systemone_response
from llm_benchmark.scenarios.loader import (
    DEFAULT_BENCHMARKS_DIR,
    ScenarioCase,
    SuiteManifest,
    SystemOneCase,
    discover_suites,
    load_chat_suite_cases,
    load_systemone_cases,
    validate_benchmarks_dir,
)


def build_reasoning_math_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("reasoning-math", benchmarks_dir=benchmarks_dir)


def build_structured_json_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("structured-json", benchmarks_dir=benchmarks_dir)


def build_tool_calling_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("tool-calling", benchmarks_dir=benchmarks_dir)


def build_code_debug_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("code-debug", benchmarks_dir=benchmarks_dir)


def build_vision_synthetic_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("vision-synthetic", benchmarks_dir=benchmarks_dir)


def build_protocol_parity_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("protocol-parity", benchmarks_dir=benchmarks_dir)


def build_systemone_cases(*, benchmarks_dir: Path | None = None) -> list[SystemOneCase]:
    return load_systemone_cases("systemone-decision", benchmarks_dir=benchmarks_dir)


def grade_systemone_case(
    case: SystemOneCase, resp: DecisionAPIResponse
) -> tuple[float, dict[str, Any]]:
    """Grade a single System-1 decision response (choice + noul calibration)."""
    return grade_systemone_response(case.expected_choice, case.expected_escalate, resp)


def get_suite_catalog(benchmarks_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Build suite catalog metadata dynamically from ``<benchmarks_dir>/*/suite.md``."""
    manifests = discover_suites(benchmarks_dir)
    catalog: dict[str, dict[str, Any]] = {}
    for name, m in manifests.items():
        builder = (
            partial(load_chat_suite_cases, name, benchmarks_dir=benchmarks_dir)
            if m.runner in {"chat", "protocol_parity"}
            else None
        )
        catalog[name] = {
            "modality": m.modality,
            "runner": m.runner,
            "tier": m.tier,
            "description": m.description,
            "default": m.is_default,
            "hard": m.is_hard,
            "builder": builder,
            "manifest": m,
        }
    return catalog


SUITE_CATALOG: dict[str, dict[str, Any]] = get_suite_catalog()


def list_suites(*, benchmarks_dir: Path | None = None) -> list[str]:
    """Return all discovered scenario suite names in deterministic manifest order."""
    return list(discover_suites(benchmarks_dir).keys())


def default_suites(*, benchmarks_dir: Path | None = None) -> list[str]:
    """Return the default suites (``tier: default``) discovered from Markdown."""
    return [name for name, m in discover_suites(benchmarks_dir).items() if m.is_default]


def hard_suites(*, benchmarks_dir: Path | None = None) -> list[str]:
    """Return the high-separation suites (``tier: hard``) discovered from Markdown."""
    return [name for name, m in discover_suites(benchmarks_dir).items() if m.is_hard]


__all__ = [
    "DEFAULT_BENCHMARKS_DIR",
    "SUITE_CATALOG",
    "ScenarioCase",
    "SuiteManifest",
    "SystemOneCase",
    "build_code_debug_cases",
    "build_protocol_parity_cases",
    "build_reasoning_math_cases",
    "build_structured_json_cases",
    "build_systemone_cases",
    "build_tool_calling_cases",
    "build_vision_synthetic_cases",
    "default_suites",
    "discover_suites",
    "get_suite_catalog",
    "grade_systemone_case",
    "hard_suites",
    "list_suites",
    "validate_benchmarks_dir",
]
