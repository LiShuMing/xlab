"""Explicit, offline-first command line for a user-selected Java source tree."""

from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .agents.lifecycle import LifecycleAgent
from .agents.observability_agent import ObservabilityAgent
from .agents.property_agent import PropertyAgent
from .agents.repo_mapper import RepoMapperAgent
from .agents.rule_miner import CBOMinerAgent, RBOMinerAgent
from .agents.stats_cost_agent import StatsCostAgent
from .config import LLMConfig
from .llm_client import create_llm_client
from .scanners.java_scanner import JavaScanner

LIMITATIONS = [
    "Experimental lexical scanning, not Java parsing or semantic verification.",
    "The engine label is user supplied; no engine architecture or capability is established.",
    "Candidate counts are heuristic file counts, not verified optimizer rule counts.",
    "Lifecycle, dependencies, and unsupported feature states remain unknown without review.",
    "LLM interpretations, if requested, are unverified and can be incorrect.",
    "The legacy verifier checks structural completeness; it does not prove source claims.",
]


class SourceObservation(BaseModel):
    """A file actually read in this run, with a digest of the bytes scanned."""

    relative_path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    classes: list[str]
    methods: list[str]
    extraction_method: Literal["lexical_regex"] = "lexical_regex"


class AnalysisBundle(BaseModel):
    """Versioned run envelope; separates observations from unverified agent candidates."""

    schema_version: Literal["1"]
    engine_label: str
    source_root: str
    mode: Literal["offline", "llm_unverified"]
    status: Literal["partial"] = "partial"
    semantic_verification: Literal["not_performed"] = "not_performed"
    files: list[SourceObservation]
    scan_errors: list[str] = Field(default_factory=list)
    agent_results: dict = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=lambda: list(LIMITATIONS))


def analyze_engine(
    engine_name: str,
    source_path: str,
    work_dir: str,
    use_llm: bool = False,
    env_file: str | None = None,
) -> dict:
    """Analyze exactly the selected Java tree, without preset/private root discovery.

    Output must be separate from the source and empty. The caller explicitly opts
    into source transmission by requesting LLM mode. No env file is searched.
    """
    source = Path(source_path).expanduser().resolve()
    output = Path(work_dir).expanduser().resolve()
    if not source.is_dir():
        raise ValueError(f"Source root is not a directory: {source}")
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("Source and output must be separate, non-overlapping directories")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Output must be a new or empty directory (prevents stale run artifacts)")
    if env_file and not use_llm:
        raise ValueError("--env-file requires explicit --llm")
    scanner = JavaScanner()
    scanned = scanner.scan_directory(str(source))
    if not scanned.code_files:
        raise ValueError("No readable Java source files found; no analysis was generated")
    config = None
    if use_llm:
        config = LLMConfig.from_env_file(env_file) if env_file else LLMConfig.from_env()
        if not config.api_key:
            raise ValueError("LLM mode requires LLM_API_KEY in the process or explicit env file")
    observations = [
        SourceObservation(
            relative_path=file.relative_path,
            sha256=hashlib.sha256(file.content.encode("utf-8")).hexdigest(),
            classes=scanner.extract_classes(file.content),
            methods=scanner.extract_methods(file.content),
        )
        for file in scanned.code_files
    ]
    output.mkdir(parents=True, exist_ok=True)
    with create_llm_client(config) if use_llm else nullcontext(None) as llm:
        common = {"engine": engine_name, "work_dir": str(output)}
        scoped = {**common, "source_path": str(source), "llm_client": llm}
        agents = {
            "repo_map": RepoMapperAgent(**common, repo_root=str(source)),
            "lifecycle": LifecycleAgent(**common),
            "rbo_candidates": RBOMinerAgent(**scoped),
            "cbo_candidates": CBOMinerAgent(**scoped),
            "property_candidates": PropertyAgent(**scoped),
            "stats_cost_candidates": StatsCostAgent(
                **common, stats_path=str(source), cost_path=str(source), llm_client=llm
            ),
            "observability_candidates": ObservabilityAgent(**scoped),
        }
        results = {name: agent.execute().model_dump() for name, agent in agents.items()}
    bundle = AnalysisBundle(
        schema_version="1",
        engine_label=engine_name,
        source_root=str(source),
        mode="llm_unverified" if use_llm else "offline",
        files=observations,
        scan_errors=scanned.errors,
        agent_results=results,
    )
    data = bundle.model_dump(mode="json")
    (output / "analysis.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--engine", required=True, help="User-supplied label, not a verified engine identity"
    )
    parser.add_argument("--source-root", required=True, help="Explicit Java optimizer source tree")
    parser.add_argument(
        "--output", required=True, help="New/empty directory outside the source tree"
    )
    parser.add_argument(
        "--llm", action="store_true", help="Opt in to sending scanned source to the configured LLM"
    )
    parser.add_argument(
        "--env-file", help="Explicit LLM configuration file; never discovered automatically"
    )
    args = parser.parse_args(argv)
    try:
        result = analyze_engine(args.engine, args.source_root, args.output, args.llm, args.env_file)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Observed {len(result['files'])} Java files; semantic verification not performed.")
    print(f"Results: {Path(args.output).resolve() / 'analysis.json'}")
    return (
        1
        if result["scan_errors"]
        or any(
            item["status"] == "failed" or item["errors"]
            for item in result["agent_results"].values()
        )
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
