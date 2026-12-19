"""Compatibility builders for the high-separation Markdown benchmark suites.

All suite definitions now live in standardized Markdown files under ``benchmarks/``:
  - ``benchmarks/systems-defect-audit/``
  - ``benchmarks/db-algebra-ivm/``
  - ``benchmarks/spatial-visual-critic/``
  - ``benchmarks/budget-constraint-pareto/``
"""

from __future__ import annotations

from pathlib import Path

from llm_benchmark.scenarios.loader import ScenarioCase, load_chat_suite_cases


def build_systems_defect_audit_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("systems-defect-audit", benchmarks_dir=benchmarks_dir)


def build_db_algebra_ivm_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("db-algebra-ivm", benchmarks_dir=benchmarks_dir)


def build_spatial_visual_critic_cases(*, benchmarks_dir: Path | None = None) -> list[ScenarioCase]:
    return load_chat_suite_cases("spatial-visual-critic", benchmarks_dir=benchmarks_dir)


def build_budget_constraint_pareto_cases(
    *, benchmarks_dir: Path | None = None
) -> list[ScenarioCase]:
    return load_chat_suite_cases("budget-constraint-pareto", benchmarks_dir=benchmarks_dir)


__all__ = [
    "build_budget_constraint_pareto_cases",
    "build_db_algebra_ivm_cases",
    "build_spatial_visual_critic_cases",
    "build_systems_defect_audit_cases",
]
