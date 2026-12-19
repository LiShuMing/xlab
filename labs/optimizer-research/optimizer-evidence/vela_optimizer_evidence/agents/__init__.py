"""Agents module for optimizer analysis (lazy-loads optional LLM-backed agents)."""

from __future__ import annotations

import importlib
from typing import Any

from vela_optimizer_evidence.agents.base import AgentResult, BaseAgent
from vela_optimizer_evidence.agents.comparison_agent import ComparisonAgent, ReportGenerator
from vela_optimizer_evidence.agents.lifecycle import LifecycleAgent, LifecycleInfo, PhaseInfo
from vela_optimizer_evidence.agents.repo_mapper import RepoMap, RepoMapperAgent
from vela_optimizer_evidence.agents.verifier_agent import (
    VerificationIssue,
    VerificationResult,
    VerifierAgent,
)

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "ObservabilityAgent": (
        "vela_optimizer_evidence.agents.observability_agent",
        "ObservabilityAgent",
    ),
    "PropertyAgent": ("vela_optimizer_evidence.agents.property_agent", "PropertyAgent"),
    "PropertyAnalysisResult": (
        "vela_optimizer_evidence.agents.property_agent",
        "PropertyAnalysisResult",
    ),
    "CBOMinerAgent": ("vela_optimizer_evidence.agents.rule_miner", "CBOMinerAgent"),
    "PostOptimizerMinerAgent": (
        "vela_optimizer_evidence.agents.rule_miner",
        "PostOptimizerMinerAgent",
    ),
    "RBOMinerAgent": ("vela_optimizer_evidence.agents.rule_miner", "RBOMinerAgent"),
    "RuleMinerAgent": ("vela_optimizer_evidence.agents.rule_miner", "RuleMinerAgent"),
    "RuleMiningResult": ("vela_optimizer_evidence.agents.rule_miner", "RuleMiningResult"),
    "ScalarRuleMinerAgent": (
        "vela_optimizer_evidence.agents.rule_miner",
        "ScalarRuleMinerAgent",
    ),
    "StatsCostAgent": ("vela_optimizer_evidence.agents.stats_cost_agent", "StatsCostAgent"),
}

__all__ = [
    "AgentResult",
    "BaseAgent",
    "CBOMinerAgent",
    "ComparisonAgent",
    "LifecycleAgent",
    "LifecycleInfo",
    "ObservabilityAgent",
    "PhaseInfo",
    "PostOptimizerMinerAgent",
    "PropertyAgent",
    "PropertyAnalysisResult",
    "RBOMinerAgent",
    "ReportGenerator",
    "RepoMap",
    "RepoMapperAgent",
    "RuleMinerAgent",
    "RuleMiningResult",
    "ScalarRuleMinerAgent",
    "StatsCostAgent",
    "VerificationIssue",
    "VerificationResult",
    "VerifierAgent",
]


def __getattr__(name: str) -> Any:
    if name in _LAZY_EXPORTS:
        module_name, attr_name = _LAZY_EXPORTS[name]
        module = importlib.import_module(module_name)
        return getattr(module, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
