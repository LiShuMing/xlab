"""Multi-scenario and multi-modal benchmark suites loaded from standardized Markdown."""

from llm_benchmark.scenarios.agent_suite import run_agent_guardrail_suite
from llm_benchmark.scenarios.ladder import (
    run_api_boundary_ladders,
    save_ladder_report,
)
from llm_benchmark.scenarios.loader import (
    DEFAULT_BENCHMARKS_DIR,
    SuiteManifest,
    discover_suites,
    validate_benchmarks_dir,
)
from llm_benchmark.scenarios.observability import (
    render_suite_observability_html,
    render_svg_waterfall_bar,
    render_trace_autopsy_html,
    render_trace_autopsy_markdown,
    save_trace_autopsy_report,
    write_observability_bundle,
)
from llm_benchmark.scenarios.profiles import (
    DEFAULT_PROFILES_DIR,
    ExecutionProfile,
    default_profile,
    discover_profiles,
    load_profile,
    parse_model_profile_specs,
)
from llm_benchmark.scenarios.repo_patch import (
    DEFAULT_REPO_PATCH_DIR,
    discover_repo_patch_tasks,
    run_repo_patch_benchmark,
    save_repo_patch_report,
)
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
    get_suite_catalog,
    hard_suites,
    list_suites,
)
from llm_benchmark.scenarios.trace_probe import run_trace_probe

__all__ = [
    "DEFAULT_BENCHMARKS_DIR",
    "DEFAULT_PROFILES_DIR",
    "DEFAULT_REPO_PATCH_DIR",
    "SUITE_CATALOG",
    "ExecutionProfile",
    "ScenarioCase",
    "SuiteManifest",
    "SystemOneCase",
    "default_profile",
    "default_suites",
    "discover_profiles",
    "discover_repo_patch_tasks",
    "discover_suites",
    "get_suite_catalog",
    "hard_suites",
    "list_suites",
    "load_profile",
    "parse_model_profile_specs",
    "render_suite_observability_html",
    "render_svg_waterfall_bar",
    "render_trace_autopsy_html",
    "render_trace_autopsy_markdown",
    "run_agent_guardrail_suite",
    "run_api_boundary_ladders",
    "run_chat_suite",
    "run_protocol_parity_suite",
    "run_repo_patch_benchmark",
    "run_systemone_suite",
    "run_t2i_vlm_loop_suite",
    "run_trace_probe",
    "save_ladder_report",
    "save_repo_patch_report",
    "save_trace_autopsy_report",
    "validate_benchmarks_dir",
    "write_observability_bundle",
    "write_suite_report",
]
