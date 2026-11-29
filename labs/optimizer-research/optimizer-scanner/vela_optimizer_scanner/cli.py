"""Installed command line interface with explicit sources and output locations."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import yaml

from .comparison import CanonicalNormalizer, DiffMatrixGenerator, ScoringEngine
from .enumerator import RuleEnumerator
from .harness import AnalysisHarness
from .models import task_from_dict, task_to_dict

ENGINE_DIR = Path(__file__).parent / "engines"
SOURCE_COMMIT = "f3510a9d05848e02e01eb07dbf3d5b295522cabb"


def _data_dir(args):
    result = Path(args.output_dir).resolve() / "data"
    result.mkdir(parents=True, exist_ok=True)
    return result


def _write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def cmd_enumerate(args):
    """Enumerate or restore a validated, metadata-preserving extraction cache."""
    data_dir = _data_dir(args)
    all_tasks = []
    provenance = {}
    for engine in args.engines:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", engine):
            raise ValueError("Invalid engine identifier")
        config_path = Path(args.engines_dir) / f"{engine}.yaml"
        enumerator = RuleEnumerator(config_path, Path(args.source_root))
        if enumerator.config.engine_id != engine:
            raise ValueError(f"Engine ID does not match filename: {config_path}")
        fingerprint = enumerator.input_fingerprint()
        cache_path = data_dir / f"{engine}_file_index.json"
        cached = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        if (
            not args.force_rescan
            and isinstance(cached, dict)
            and cached.get("schema_version") == 2
            and cached.get("input_fingerprint") == fingerprint
        ):
            tasks = [task_from_dict(item) for item in cached["tasks"]]
            print(f"{engine}: restored {len(tasks)} cached tasks")
        else:
            tasks = enumerator.generate_tasks(enumerator.enumerate_rules())
            _write_json(
                cache_path,
                {
                    "schema_version": 2,
                    "input_fingerprint": fingerprint,
                    "tasks": [task_to_dict(task) for task in tasks],
                },
            )
            print(f"{engine}: extracted {len(tasks)} rule candidates")
        all_tasks.extend(tasks)
        provenance[engine] = {
            "input_fingerprint": fingerprint,
            "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
            "configured_version_label": enumerator.config.version,
            "rule_candidates": len(tasks),
            "disabled_categories": {
                key: value["disabled_reason"]
                for key, value in enumerator.config.patterns.items()
                if value.get("disabled_reason")
            },
            "coverage": "heuristic extraction; actual upstream checkout version not verified",
        }
    queue_path = data_dir / "task_queue.json"
    existing = json.loads(queue_path.read_text()) if queue_path.exists() else []
    existing_by_id = {item["task_id"]: item for item in existing}
    merged = [item for item in existing if item["engine_id"] not in args.engines]
    for task in all_tasks:
        previous = existing_by_id.get(task.task_id)
        data = task_to_dict(task)
        fingerprint = task.metadata.get("analysis_input_sha256")
        if (
            previous
            and fingerprint
            and previous.get("metadata", {}).get("analysis_input_sha256") == fingerprint
        ):
            # Keep freshly extracted inputs. Only reuse execution state for identical inputs.
            execution_fields = (
                "status",
                "created_at",
                "analyzed_at",
                "retries",
                "confidence",
                "result",
                "error_message",
            )
            state = {key: previous[key] for key in execution_fields if key in previous}
            data = {**previous, **data, **state}
        merged.append(data)
    _write_json(queue_path, merged)
    provenance_path = data_dir / "scan_provenance.json"
    prior = json.loads(provenance_path.read_text()) if provenance_path.exists() else {}
    _write_json(provenance_path, {**prior, **provenance})
    print(f"Queue: {queue_path} ({len(merged)} tasks)")


def cmd_analyze(args):
    data_dir = _data_dir(args)
    queue = data_dir / "task_queue.json"
    if not queue.is_file():
        raise ValueError("Task queue is missing; run enumerate first with this output directory")
    harness = AnalysisHarness(
        queue,
        data_dir,
        model=args.model,
        base_url=args.base_url,
        env_file=args.env_file,
        provider=args.provider,
        mock=args.mock,
    )
    stats = harness.run_analysis(
        engine_id=args.engine, max_tasks=args.max_tasks, resume=not args.no_resume
    )
    print(f"Analysis: {stats}")
    if stats["failed"]:
        raise ValueError(f"{stats['failed']} tasks failed; inspect task_queue.json")


def _require_analyses(data_dir):
    if not list(data_dir.glob("*/*.jsonl")):
        raise ValueError("No analysis records found; run analyze first")


def cmd_normalize(args):
    data_dir = _data_dir(args)
    _require_analyses(data_dir)
    mapping = CanonicalNormalizer(data_dir).normalize()
    print(
        f"Normalized {sum(len(value) for value in mapping.values())} names using string heuristics"
    )


def cmd_compare(args):
    data_dir = _data_dir(args)
    _require_analyses(data_dir)
    entries = DiffMatrixGenerator(data_dir).generate()
    ScoringEngine(data_dir).calculate_scores()
    print(f"Compared {len(entries)} observed name groups; semantic equivalence is not evaluated")


def cmd_report(args):
    """Write a factual inventory, with fingerprints and explicit evidence limits."""
    data_dir = _data_dir(args)
    queue_path = data_dir / "task_queue.json"
    if not queue_path.exists():
        raise ValueError("Task queue is missing; no report can be generated")
    tasks = json.loads(queue_path.read_text())
    provenance_path = data_dir / "scan_provenance.json"
    provenance = json.loads(provenance_path.read_text()) if provenance_path.exists() else {}
    records = CanonicalNormalizer(data_dir)._load_all_rules()
    modes = Counter(record.get("provenance", {}).get("mode", "unknown") for record in records)
    lines = [
        "# Optimizer scanner research inventory",
        "",
        f"Tool extraction source: xlab commit `{SOURCE_COMMIT}`.",
        "",
        "This report inventories heuristic source matches and model-generated hypotheses.",
        "It does not establish engine completeness, semantic equivalence, correctness, or measured performance.",
        "Configured version labels are template metadata, not verified checkout revisions.",
        "Mock and injected-client records are synthetic test output and must not support engine claims.",
        "",
        f"Queue tasks: {len(tasks)}",
        f"Analysis records (latest per task): {len(records)}",
        "",
        "## Task status",
        "",
    ]
    lines.extend(
        f"- {status}: {count}"
        for status, count in sorted(Counter(task["status"] for task in tasks).items())
    )
    lines += ["", "## Analysis provenance", ""]
    lines.extend(f"- {mode}: {count}" for mode, count in sorted(modes.items()))
    if not modes:
        lines.append("- No analysis performed")
    lines += ["", "## Source scans", ""]
    for engine, scan in sorted(provenance.items()):
        lines += [
            f"### {engine}",
            f"- Rule candidates: {scan['rule_candidates']}",
            f"- Configured version label: {scan['configured_version_label']}",
            f"- Input fingerprint: `{scan['input_fingerprint']}`",
            f"- Configuration SHA-256: `{scan['config_sha256']}`",
        ]
        lines.extend(
            f"- Skipped {category}: {reason}"
            for category, reason in scan["disabled_categories"].items()
        )
    lines += ["", "## Report input artifacts", ""]
    for artifact in sorted(data_dir.rglob("*")):
        if artifact.is_file() and artifact.suffix in {".json", ".jsonl"}:
            lines.append(
                f"- `{artifact.relative_to(data_dir)}` SHA-256 `{hashlib.sha256(artifact.read_bytes()).hexdigest()}`"
            )
    report = data_dir.parent / "report.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Report written: {report}")


def build_parser():
    parser = argparse.ArgumentParser(description="Vela optimizer source scanner research pipeline")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("enumerate", "analyze", "normalize", "compare", "report", "runall"):
        sub = subparsers.add_parser(command)
        sub.add_argument(
            "--output-dir", required=True, type=Path, help="Explicit runtime output directory"
        )
        if command in {"enumerate", "runall"}:
            sub.add_argument("--engines", nargs="+", required=True)
            sub.add_argument("--source-root", required=True, type=Path)
            sub.add_argument("--engines-dir", type=Path, default=ENGINE_DIR)
            sub.add_argument("--force-rescan", action="store_true")
        if command in {"analyze", "runall"}:
            sub.add_argument("--engine", help="Analyze only this engine's queued tasks")
            sub.add_argument("--max-tasks", type=int)
            sub.add_argument("--model", help="Explicit model identifier, or LLM_MODEL")
            sub.add_argument("--base-url", help="OpenAI-compatible or Anthropic endpoint")
            sub.add_argument("--provider", choices=("openai", "anthropic"))
            sub.add_argument(
                "--env-file", type=Path, help="Explicit dotenv file; never discovered automatically"
            )
            sub.add_argument(
                "--mock",
                action="store_true",
                help="Offline synthetic analysis; always needs review",
            )
            sub.add_argument("--no-resume", action="store_true", help="Do not retry failed tasks")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    commands = {
        "enumerate": cmd_enumerate,
        "analyze": cmd_analyze,
        "normalize": cmd_normalize,
        "compare": cmd_compare,
        "report": cmd_report,
    }
    try:
        if args.command == "runall":
            for command in commands.values():
                command(args)
        else:
            commands[args.command](args)
    except (OSError, ValueError, KeyError, TypeError, re.error, yaml.YAMLError) as exc:
        parser.exit(2, f"Error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
