"""Multi-scenario and multi-modal benchmark suites."""

from llm_benchmark.scenarios.runner import (
    run_chat_suite,
    run_protocol_parity_suite,
    run_systemone_suite,
    run_t2i_vlm_loop_suite,
    write_suite_report,
)
from llm_benchmark.scenarios.suites import (
    SUITE_CATALOG,
    ScenarioCase,
    SystemOneCase,
    default_suites,
    list_suites,
)

__all__ = [
    "SUITE_CATALOG",
    "ScenarioCase",
    "SystemOneCase",
    "default_suites",
    "list_suites",
    "run_chat_suite",
    "run_protocol_parity_suite",
    "run_systemone_suite",
    "run_t2i_vlm_loop_suite",
    "write_suite_report",
]
