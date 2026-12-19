"""CLI entry point for llm-benchmark.

Commands:
    llm-bench run      -- Run a benchmark evaluation
    llm-bench list     -- List available datasets
    llm-bench compare  -- Compare two result files
    llm-bench compare-models -- Compare multiple models on the same endpoint
    llm-bench report   -- Generate HTML report from a result file
"""

from __future__ import annotations

import asyncio
import csv
import json
import logging
import statistics
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import click

from llm_benchmark import __version__
from llm_benchmark.api.client import LLMClient
from llm_benchmark.api.trace import TraceWriter
from llm_benchmark.config import ModelConfig, get_model_config, load_config
from llm_benchmark.datasets import build_dataset, list_datasets
from llm_benchmark.isolated_python import candidate_code
from llm_benchmark.metrics.code_metrics import compute_pass_at_k_scores
from llm_benchmark.metrics.math_metrics import math_score
from llm_benchmark.reporter.html_reporter import save_html_report
from llm_benchmark.reporter.json_reporter import build_result_json, diff_results, save_results
from llm_benchmark.runner.sandbox import CodeSandbox
from llm_benchmark.scenarios import (
    ExecutionProfile,
    default_profile,
    default_suites,
    discover_profiles,
    discover_repo_patch_tasks,
    discover_suites,
    hard_suites,
    list_suites,
    parse_model_profile_specs,
    render_suite_observability_html,
    run_agent_guardrail_suite,
    run_api_boundary_ladders,
    run_chat_suite,
    run_protocol_parity_suite,
    run_repo_patch_benchmark,
    run_systemone_suite,
    run_t2i_vlm_loop_suite,
    run_trace_probe,
    save_ladder_report,
    save_repo_patch_report,
    save_trace_autopsy_report,
    validate_benchmarks_dir,
    write_suite_report,
)
from llm_benchmark.strata_bench import strata

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


@click.group()
@click.version_option(__version__, prog_name="llm-bench")
def main():
    """LLM Benchmark — evaluate LLM math reasoning and coding ability."""


@main.command()
@click.option(
    "--dataset",
    "-d",
    default="all",
    help="Dataset name (math, gsm8k, humaneval, mbpp) or 'all'.",
)
@click.option("--model", "-m", default=None, help="Model name (from ~/.env config).")
@click.option("--repeat", "-r", default=3, type=int, help="Number of repeat runs for stability.")
@click.option("--max-samples", "-n", default=None, type=int, help="Max samples per dataset.")
@click.option("--num-samples", "-s", default=5, type=int, help="Samples per problem for pass@k.")
@click.option(
    "--max-concurrent",
    "-c",
    default=None,
    type=int,
    help="Max concurrent API requests. Defaults to LLM_MAX_CONCURRENT.",
)
@click.option("--output-dir", "-o", default="results", type=click.Path(), help="Output directory.")
def run(
    dataset: str,
    model: str | None,
    repeat: int,
    max_samples: int | None,
    num_samples: int,
    max_concurrent: int | None,
    output_dir: str,
):
    """Run benchmark evaluation on one or all datasets."""
    config = load_config()
    model_config = get_model_config(config, model)
    concurrency = _resolve_max_concurrent(model_config, max_concurrent)

    datasets = list_datasets() if dataset == "all" else [dataset]

    click.echo(f"Model: {model_config.name} ({model_config.base_url})")
    click.echo(f"Datasets: {', '.join(datasets)}")
    click.echo(f"Repeat: {repeat}, Samples per problem: {num_samples}")
    click.echo(f"Max concurrent requests: {concurrency}")
    click.echo()

    for ds_name in datasets:
        click.echo(f"\n{'='*60}")
        click.echo(f"Running: {ds_name}")
        click.echo(f"{'='*60}")

        ds = build_dataset(ds_name, max_samples=max_samples)
        ds.load()
        click.echo(f"Loaded {len(ds)} samples")

        repeat_scores = []

        for r in range(repeat):
            score = asyncio.run(
                _run_single(
                    ds,
                    model_config,
                    num_samples,
                    r + 1,
                    repeat,
                    max_concurrent=concurrency,
                )
            )
            repeat_scores.append(score)

        # Save results
        result = build_result_json(
            benchmark_version=__version__,
            model=model_config.name,
            model_config={
                "base_url": model_config.base_url,
                "temperature": model_config.temperature,
                "seed": model_config.seed,
                "max_concurrent": concurrency,
            },
            dataset_name=ds_name,
            dataset_version="latest",
            num_samples=len(ds),
            repeat=repeat,
            overall_score=sum(repeat_scores) / len(repeat_scores) if repeat_scores else 0.0,
            metric_scores={},
            per_repeat=repeat_scores,
            std_dev=statistics.stdev(repeat_scores) if len(repeat_scores) > 1 else 0.0,
        )
        path = save_results(result, Path(output_dir))
        click.echo(f"Results saved to: {path}")

        # Generate HTML report
        html_path = save_html_report(
            dict(result),
            Path(output_dir) / f"{ds_name}_{model_config.name.replace('/', '_')}.html",
        )
        click.echo(f"HTML report: {html_path}")


@main.command("compare-models")
@click.option(
    "--models",
    default="qwen4-max,glm-5.4,deepseek-v4.1-flash-1214",
    help="Comma-separated model names to compare on the same endpoint.",
)
@click.option(
    "--endpoint-model",
    default=None,
    help="Configured model used only as the source of base_url/api_key. Defaults to LLM_MODEL.",
)
@click.option(
    "--dataset",
    "-d",
    default="all",
    help="Dataset name, comma-separated names, or 'all'.",
)
@click.option("--repeat", "-r", default=1, type=int, help="Repeat runs per model/dataset.")
@click.option(
    "--max-samples",
    "-n",
    default=10,
    type=int,
    help="Max samples per dataset. Defaults to 10 to avoid accidental full-cost runs.",
)
@click.option("--full", is_flag=True, help="Run full datasets; ignores --max-samples.")
@click.option("--num-samples", "-s", default=5, type=int, help="Samples per code problem.")
@click.option(
    "--max-concurrent",
    "-c",
    default=None,
    type=int,
    help="Max concurrent API requests per model. Defaults to LLM_MAX_CONCURRENT.",
)
@click.option(
    "--output-dir",
    "-o",
    default="results/qwen_plan_compare",
    type=click.Path(),
    help="Output directory for per-run files and comparison summary.",
)
@click.option(
    "--trust-env/--no-trust-env",
    default=None,
    help="Override HTTP proxy inheritance (use --no-trust-env to bypass proxy 502s).",
)
def compare_models(
    models: str,
    endpoint_model: str | None,
    dataset: str,
    repeat: int,
    max_samples: int,
    full: bool,
    num_samples: int,
    max_concurrent: int | None,
    output_dir: str,
    trust_env: bool | None,
):
    """Compare models on the same OpenAI-compatible endpoint.

    This is intended for Qwen plan-code endpoint comparisons: it reuses the
    configured base_url/api_key and only changes the model field sent to the API.
    """
    model_names = _parse_csv(models)
    if len(model_names) < 2:
        raise click.ClickException("--models must contain at least two model names")
    if repeat < 1:
        raise click.ClickException("--repeat must be >= 1")
    if num_samples < 1:
        raise click.ClickException("--num-samples must be >= 1")

    config = load_config()
    endpoint_config = get_model_config(config, endpoint_model)
    if not endpoint_config.api_key:
        raise click.ClickException("No API key configured for the endpoint model")
    concurrency = _resolve_max_concurrent(endpoint_config, max_concurrent)

    sample_limit = None if full else max_samples
    dataset_names = list_datasets() if dataset == "all" else _parse_csv(dataset)
    if trust_env is not None:
        endpoint_config.trust_env = trust_env
    model_configs = [_same_endpoint_model(endpoint_config, name) for name in model_names]

    output_root = Path(output_dir)
    runs_dir = output_root / "runs"
    baseline = model_names[0]
    rows = []

    click.echo(f"Endpoint: {endpoint_config.base_url}")
    click.echo(f"Models: {', '.join(model_names)}")
    click.echo(f"Datasets: {', '.join(dataset_names)}")
    click.echo(f"Repeat: {repeat}, Samples per code problem: {num_samples}")
    click.echo(f"Max concurrent requests per model: {concurrency}")
    click.echo(f"Max samples: {'full' if full else sample_limit}")

    for ds_name in dataset_names:
        click.echo(f"\n{'='*60}")
        click.echo(f"Benchmark: {ds_name}")
        click.echo(f"{'='*60}")

        try:
            ds = build_dataset(ds_name, max_samples=sample_limit)
            ds.load()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            click.echo(f"ERROR: failed to load dataset '{ds_name}': {error}")
            rows.append(
                {
                    "dataset": ds_name,
                    "num_samples": 0,
                    "scores": {name: None for name in model_names},
                    "per_repeat": {name: [] for name in model_names},
                    "delta_vs_baseline": {},
                    "winner": "",
                    "result_paths": {},
                    "errors": {"dataset": error},
                }
            )
            continue
        click.echo(f"Loaded {len(ds)} samples")

        scores_by_model = {}
        repeats_by_model = {}
        result_paths = {}
        errors_by_model = {}

        for model_config in model_configs:
            click.echo(f"\nModel: {model_config.name}")
            repeat_scores = []
            for r in range(repeat):
                try:
                    score = asyncio.run(
                        _run_single(
                            ds,
                            model_config,
                            num_samples,
                            r + 1,
                            repeat,
                            max_concurrent=concurrency,
                        )
                    )
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    errors_by_model[model_config.name] = error
                    click.echo(f"  ERROR: {error}")
                    break
                repeat_scores.append(score)

            if model_config.name in errors_by_model:
                scores_by_model[model_config.name] = None
                repeats_by_model[model_config.name] = repeat_scores
                continue

            overall = _mean(repeat_scores)
            scores_by_model[model_config.name] = overall
            repeats_by_model[model_config.name] = repeat_scores

            result = build_result_json(
                benchmark_version=__version__,
                model=model_config.name,
                model_config={
                    "base_url": model_config.base_url,
                    "temperature": model_config.temperature,
                    "seed": model_config.seed,
                    "max_concurrent": concurrency,
                },
                dataset_name=ds_name,
                dataset_version="latest",
                num_samples=len(ds),
                repeat=repeat,
                overall_score=overall,
                metric_scores={},
                per_repeat=repeat_scores,
                std_dev=statistics.stdev(repeat_scores) if len(repeat_scores) > 1 else 0.0,
            )
            result_path = save_results(result, runs_dir)
            html_path = save_html_report(
                dict(result),
                runs_dir / f"{ds_name}_{model_config.name.replace('/', '_')}.html",
            )
            result_paths[model_config.name] = {
                "json": str(result_path),
                "html": str(html_path),
            }
            click.echo(f"  Results: {result_path}")

        baseline_score = scores_by_model[baseline]
        deltas = {
            name: round(score - baseline_score, 6)
            for name, score in scores_by_model.items()
            if name != baseline and score is not None and baseline_score is not None
        }
        valid_scores = {
            name: score for name, score in scores_by_model.items() if score is not None
        }
        winner = max(valid_scores, key=valid_scores.get) if valid_scores else ""
        rows.append(
            {
                "dataset": ds_name,
                "num_samples": len(ds),
                "scores": scores_by_model,
                "per_repeat": repeats_by_model,
                "delta_vs_baseline": deltas,
                "winner": winner,
                "result_paths": result_paths,
                "errors": errors_by_model,
            }
        )

    summary = {
        "meta": {
            "benchmark_version": __version__,
            "timestamp": datetime.now(UTC).isoformat(),
            "endpoint_base_url": endpoint_config.base_url,
            "endpoint_model": endpoint_config.name,
            "models": model_names,
            "baseline": baseline,
            "datasets": dataset_names,
            "repeat": repeat,
            "max_samples": None if full else sample_limit,
            "full": full,
            "num_samples": num_samples,
            "max_concurrent": concurrency,
        },
        "results": rows,
    }
    json_path, csv_path, md_path = _write_comparison_summary(summary, output_root)

    click.echo("\nComparison")
    _echo_comparison_table(rows, model_names, baseline)
    click.echo(f"\nSummary JSON: {json_path}")
    click.echo(f"Summary CSV: {csv_path}")
    click.echo(f"Summary Markdown: {md_path}")


async def _run_single(
    ds,
    model_config,
    num_samples: int,
    run_num: int,
    total_runs: int,
    *,
    max_concurrent: int | None = None,
) -> float:
    """Run a single evaluation pass on a dataset."""
    client = LLMClient(model_config)
    sandbox = CodeSandbox()
    concurrency = _resolve_max_concurrent(model_config, max_concurrent)
    semaphore = asyncio.Semaphore(concurrency)

    try:
        category = ds.get_category()

        if category == "math":
            async def evaluate_math_problem(i: int) -> bool:
                prompt = ds.get_prompt(i)
                reference = ds.get_reference(i)
                async with semaphore:
                    resp = await client.chat(
                        messages=[{"role": "user", "content": prompt}],
                    )
                if getattr(resp, "finish_reason", "stop") == "length":
                    return False
                return math_score(resp.text, reference) > 0

            problem_results = await asyncio.gather(
                *(evaluate_math_problem(i) for i in range(len(ds)))
            )
            score = sum(1 for passed in problem_results if passed) / len(problem_results)

        elif category == "code":
            async def evaluate_code_problem(i: int) -> list[bool]:
                prompt = ds.get_prompt(i)
                test_cases = ds.get_test_cases(i)
                metadata = ds.get_metadata(i) if hasattr(ds, "get_metadata") else {}
                test_code = "\n".join(test_cases)

                async def evaluate_sample() -> bool:
                    async with semaphore:
                        resp = await client.chat(
                            messages=[{"role": "user", "content": prompt}],
                        )
                        if getattr(resp, "finish_reason", "stop") == "length":
                            return False
                        code = _extract_runnable_code(resp.text, prompt, metadata)
                        result = await asyncio.to_thread(
                            sandbox.run,
                            code + "\n" + test_code,
                        )
                    return result.success

                return list(
                    await asyncio.gather(*(evaluate_sample() for _ in range(num_samples)))
                )

            results_per_problem = await asyncio.gather(
                *(evaluate_code_problem(i) for i in range(len(ds)))
            )
            scores = compute_pass_at_k_scores(results_per_problem, k_values=[1])
            score = scores[1]

        else:
            raise ValueError(f"Unknown dataset category: {category}")

        click.echo(
            f"  Run {run_num}/{total_runs}: score={score:.4f} "
            f"(concurrency={concurrency})"
        )
        return score

    finally:
        await client.close()


def _resolve_max_concurrent(model_config, override: int | None = None) -> int:
    concurrency = override if override is not None else getattr(model_config, "max_concurrent", 4)
    if concurrency < 1:
        raise click.ClickException("--max-concurrent must be >= 1")
    return concurrency


def _parse_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _extract_runnable_code(response: str, prompt: str, metadata: dict) -> str:
    """Strip markdown code fences and restore function signature/imports when available."""
    entry_point = metadata.get("entry_point") if isinstance(metadata, dict) else None
    if entry_point:
        return candidate_code(response, {"prompt": prompt, "entry_point": entry_point})
    cleaned = response.strip()
    if cleaned.startswith("```python"):
        cleaned = cleaned[9:]
    elif cleaned.startswith("```"):
        cleaned = cleaned[3:]
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3]
    return cleaned.strip()


def _same_endpoint_model(endpoint_config: ModelConfig, model_name: str) -> ModelConfig:
    return ModelConfig(
        name=model_name,
        base_url=endpoint_config.base_url,
        api_key=endpoint_config.api_key,
        provider=getattr(endpoint_config, "provider", "openai"),
        temperature=endpoint_config.temperature,
        seed=endpoint_config.seed,
        max_tokens=endpoint_config.max_tokens,
        max_concurrent=endpoint_config.max_concurrent,
        timeout=endpoint_config.timeout,
        reasoning_effort=getattr(endpoint_config, "reasoning_effort", None),
        enable_thinking=getattr(endpoint_config, "enable_thinking", None),
        extra_body=dict(getattr(endpoint_config, "extra_body", {})),
        trust_env=getattr(endpoint_config, "trust_env", True),
        max_retries=getattr(endpoint_config, "max_retries", 5),
    )


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _write_comparison_summary(summary: dict, output_dir: Path) -> tuple[Path, Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = summary["meta"]["timestamp"].split("+")[0].split(".")[0].replace(":", "-")
    stem = f"comparison_{timestamp}"
    json_path = output_dir / f"{stem}.json"
    csv_path = output_dir / f"{stem}.csv"
    md_path = output_dir / f"{stem}.md"

    with open(json_path, "w") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    models = summary["meta"]["models"]
    baseline = summary["meta"]["baseline"]
    fieldnames = ["dataset", "num_samples", *[f"score:{m}" for m in models]]
    fieldnames.extend(f"delta_vs_{baseline}:{m}" for m in models if m != baseline)
    fieldnames.append("winner")

    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in summary["results"]:
            csv_row = {
                "dataset": row["dataset"],
                "num_samples": row["num_samples"],
                "winner": row["winner"],
            }
            csv_row.update({f"score:{m}": row["scores"].get(m, "") for m in models})
            csv_row.update(
                {
                    f"delta_vs_{baseline}:{m}": row["delta_vs_baseline"].get(m, "")
                    for m in models
                    if m != baseline
                }
            )
            writer.writerow(csv_row)

    md_lines = [
        "# Model Comparison",
        "",
        f"- Endpoint: `{summary['meta']['endpoint_base_url']}`",
        f"- Baseline: `{baseline}`",
        f"- Repeat: `{summary['meta']['repeat']}`",
        f"- Max samples: `{summary['meta']['max_samples']}`",
        "",
    ]
    headers = ["Dataset", "Samples", *models]
    headers.extend(f"Delta vs {baseline}: {m}" for m in models if m != baseline)
    headers.append("Winner")
    md_lines.append("| " + " | ".join(headers) + " |")
    md_lines.append("| " + " | ".join("---" for _ in headers) + " |")
    for row in summary["results"]:
        cells = [row["dataset"], str(row["num_samples"])]
        cells.extend(_fmt_score(row["scores"].get(m)) for m in models)
        cells.extend(
            _fmt_delta(row["delta_vs_baseline"].get(m))
            for m in models
            if m != baseline
        )
        cells.append(row["winner"])
        md_lines.append("| " + " | ".join(cells) + " |")
    md_path.write_text("\n".join(md_lines) + "\n")

    return json_path, csv_path, md_path


def _echo_comparison_table(rows: list[dict], models: list[str], baseline: str) -> None:
    headers = ["Dataset", "N", *models]
    headers.extend(f"d({m})" for m in models if m != baseline)
    headers.append("Winner")

    table = [headers]
    for row in rows:
        cells = [row["dataset"], str(row["num_samples"])]
        cells.extend(_fmt_score(row["scores"].get(m)) for m in models)
        cells.extend(
            _fmt_delta(row["delta_vs_baseline"].get(m))
            for m in models
            if m != baseline
        )
        cells.append(row["winner"])
        table.append(cells)

    widths = [max(len(r[i]) for r in table) for i in range(len(headers))]
    for idx, row in enumerate(table):
        click.echo("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)))
        if idx == 0:
            click.echo("  ".join("-" * width for width in widths))


def _fmt_score(value: float | None) -> str:
    return "" if value is None else f"{value:.4f}"


def _fmt_delta(value: float | None) -> str:
    return "" if value is None else f"{value:+.4f}"


@main.command("list")
def list_cmd():
    """List all available datasets."""
    click.echo("Available datasets:")
    for name in list_datasets():
        click.echo(f"  - {name}")


@main.command()
@click.argument("a_path", type=click.Path(exists=True))
@click.argument("b_path", type=click.Path(exists=True))
def compare(a_path: str, b_path: str):
    """Compare two benchmark result JSON files."""
    diff = diff_results(Path(a_path), Path(b_path))
    click.echo(f"Dataset: {diff['dataset']}")
    click.echo(f"Model A ({diff['model_a']}): {diff['scores_a']:.4f}")
    click.echo(f"Model B ({diff['model_b']}): {diff['scores_b']:.4f}")
    click.echo(f"Delta: {diff['scores_b'] - diff['scores_a']:+.4f}")
    click.echo()
    click.echo("Per-metric diffs:")
    for key, val in diff["diffs"].items():
        if isinstance(val, (int, float)):
            click.echo(f"  {key}: {val:+.4f}")


@main.command()
@click.argument("result_path", type=click.Path(exists=True))
@click.option("--output", "-o", default=None, help="Output HTML file path.")
def report(result_path: str, output: str | None):
    """Generate an HTML visualization report from a result JSON file."""
    path = Path(result_path)
    output_path = Path(output) if output else path.parent / f"{path.stem}.html"

    with open(path) as f:
        result = json.load(f)

    html_path = save_html_report(result, output_path)
    click.echo(f"HTML report generated: {html_path}")


@main.command("suite")
@click.option("--list", "list_only", is_flag=True, help="List all discovered Markdown scenario suites.")
@click.option(
    "--list-profiles",
    "list_profiles_only",
    is_flag=True,
    help="List all discovered Markdown execution parameter profiles.",
)
@click.option(
    "--validate",
    "validate_only",
    is_flag=True,
    help="Validate all Markdown suite manifests, schemas, vision specs, oracles, and profiles offline.",
)
@click.option(
    "--benchmarks-dir",
    default=None,
    type=click.Path(path_type=Path),
    help="Directory containing standardized Markdown suites (defaults to built-in benchmarks/).",
)
@click.option(
    "--profiles-dir",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional directory containing Markdown execution profiles (defaults to benchmarks/profiles/).",
)
@click.option(
    "--profiles",
    default="fair-default",
    show_default=True,
    help=(
        "Comma-separated parameter profile names (e.g. 'fair-default,thinking-low,greedy-t0'), "
        "'matrix' (fair-default,thinking-low,greedy-t0), or 'all'."
    ),
)
@click.option(
    "--suites",
    default="default",
    help=(
        "Comma-separated suite names, 'default' (basic 5), 'hard' (high-separation "
        "domain suites), or 'all'."
    ),
)
@click.option(
    "--budget-sweep",
    default=None,
    help="Optional comma-separated max_tokens budgets (e.g. '384,768,2048') to sweep.",
)
@click.option(
    "--models",
    default=None,
    help="Comma-separated models to test (defaults to LLM_MODEL from ~/.env).",
)
@click.option(
    "--model-profiles",
    default=None,
    help=(
        "Explicit model:profile pairs (e.g. 'qwen4-max:fair-default,glm-5.4:thinking-low'); "
        "when set, overrides --models and --profiles Cartesian expansion."
    ),
)
@click.option(
    "--thinking",
    type=click.Choice(["default", "low", "off"]),
    default=None,
    help="Optional override for profile thinking mode (auto-safeguards glm-5.4).",
)
@click.option(
    "--temperature",
    default=None,
    type=float,
    help="Optional single-variable temperature override on top of selected profile(s).",
)
@click.option(
    "--seed",
    default=None,
    type=int,
    help="Optional single-variable seed override on top of selected profile(s).",
)
@click.option(
    "--max-tokens",
    "max_tokens_opt",
    default=None,
    type=int,
    help="Optional single-variable max_tokens override on top of selected profile(s).",
)
@click.option(
    "--preserve-reasoning/--no-preserve-reasoning",
    default=None,
    help="Override echoing reasoning_content across multi-turn tool-calling rounds.",
)
@click.option(
    "--max-concurrent",
    "-c",
    default=1,
    type=int,
    show_default=True,
    help="Max concurrent requests per suite.",
)
@click.option(
    "--trust-env/--no-trust-env",
    default=False,
    show_default=True,
    help="Inherit HTTP(S)_PROXY env vars (disabled by default to prevent proxy 502s).",
)
@click.option(
    "--ledger-db",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional SQLite DB path for Norma SQLiteUsageLedger accounting.",
)
@click.option(
    "--output-dir",
    "-o",
    default="results/suites",
    type=click.Path(path_type=Path),
    show_default=True,
    help="Directory to write JSON and Markdown suite reports.",
)
@click.option(
    "--image-model",
    default="qwen-image-3.0-pro",
    show_default=True,
    help="Image generation model used by t2i-vlm-loop suite.",
)
@click.option(
    "--decision-model",
    default="decision-model",
    show_default=True,
    help="Decision model used by systemone-decision suite.",
)
def suite_cmd(
    list_only: bool,
    list_profiles_only: bool,
    validate_only: bool,
    benchmarks_dir: Path | None,
    profiles_dir: Path | None,
    profiles: str,
    suites: str,
    budget_sweep: str | None,
    models: str | None,
    model_profiles: str | None,
    thinking: str | None,
    temperature: float | None,
    seed: int | None,
    max_tokens_opt: int | None,
    preserve_reasoning: bool | None,
    max_concurrent: int,
    trust_env: bool,
    ledger_db: Path | None,
    output_dir: Path,
    image_model: str,
    decision_model: str,
) -> None:
    """Run deterministic multi-scenario & multi-modal Markdown suites across Model x Profile."""
    if validate_only:
        try:
            summary = validate_benchmarks_dir(benchmarks_dir, profiles_dir=profiles_dir)
        except Exception as exc:
            raise click.ClickException(f"Benchmark validation failed: {exc}") from exc
        click.echo(
            f"OK: validated {summary['suite_count']} suites / {summary['total_cases']} cases / "
            f"{summary['profile_count']} profiles in {summary['benchmarks_dir']}"
        )
        for sname, count in summary["cases_per_suite"].items():
            click.echo(f"  - {sname:26s}: {count:2d} cases")
        if summary["profiles"]:
            click.echo(f"Profiles: {', '.join(summary['profiles'])}")
        return

    available_profiles = discover_profiles(
        benchmarks_dir=benchmarks_dir, profiles_dir=profiles_dir
    )
    if list_profiles_only:
        click.echo("Available execution parameter profiles:")
        for pname, prof in available_profiles.items():
            tok_rule = (
                f"max={prof.max_tokens_override}"
                if prof.max_tokens_override is not None
                else (f"floor={prof.max_tokens_floor}" if prof.max_tokens_floor else "case")
            )
            click.echo(
                f"  - {pname:15s} (temp={prof.temperature}, think={prof.thinking}, "
                f"{tok_rule}, echo_rc={prof.preserve_reasoning_history}, "
                f"rf={prof.response_format_mode}): {prof.description}"
            )
        return

    manifests = discover_suites(benchmarks_dir)
    if list_only:
        click.echo("Available scenario suites:")
        for name, manifest in manifests.items():
            tag = f" [{manifest.tier}]" if manifest.tier else ""
            click.echo(
                f"  - {name:26s} ({manifest.modality:17s}){tag}: {manifest.description}"
            )
        if available_profiles:
            click.echo(f"\nProfiles (--list-profiles for details): {', '.join(available_profiles)}")
        return

    if suites == "default":
        selected_suites = default_suites(benchmarks_dir=benchmarks_dir)
    elif suites == "hard":
        selected_suites = hard_suites(benchmarks_dir=benchmarks_dir)
    elif suites == "all":
        selected_suites = [name for name, m in manifests.items() if m.runner != "t2i_vlm"]
    else:
        selected_suites = _parse_csv(suites)
        unknown = [s for s in selected_suites if s not in manifests]
        if unknown:
            raise click.ClickException(
                f"Unknown suite(s): {', '.join(unknown)}. "
                f"Valid: {', '.join(list_suites(benchmarks_dir=benchmarks_dir))}"
            )

    selected_profiles = _resolve_selected_profiles(
        profiles,
        available_profiles,
        benchmarks_dir=benchmarks_dir,
        profiles_dir=profiles_dir,
        thinking=thinking,
        temperature=temperature,
        seed=seed,
        max_tokens_override=max_tokens_opt,
        preserve_reasoning=preserve_reasoning,
    )

    budgets: list[int | None] = (
        [int(x) for x in _parse_csv(budget_sweep)] if budget_sweep else [None]
    )

    config = load_config()
    endpoint_cfg = get_model_config(config, None)
    endpoint_cfg.trust_env = trust_env

    if model_profiles:
        try:
            target_pairs = parse_model_profile_specs(
                model_profiles,
                available_profiles,
                fallback_profile=selected_profiles[0],
            )
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        model_names = [m for m, _ in target_pairs]
    else:
        model_names = _parse_csv(models) if models else [endpoint_cfg.name]
        target_pairs = [(m, p) for p in selected_profiles for m in model_names]

    async def _run_all() -> list[dict]:
        runs: list[dict] = []
        for sname in selected_suites:
            runner = manifests[sname].runner
            if runner == "systemone":
                runs.append(
                    await run_systemone_suite(
                        endpoint_cfg,
                        suite_name=sname,
                        decision_model=decision_model,
                        benchmarks_dir=benchmarks_dir,
                        ledger_db=ledger_db,
                    )
                )
            elif runner == "t2i_vlm":
                runs.append(
                    await run_t2i_vlm_loop_suite(
                        endpoint_cfg,
                        suite_name=sname,
                        image_model=image_model,
                        judge_model=model_names[0],
                        benchmarks_dir=benchmarks_dir,
                        ledger_db=ledger_db,
                    )
                )
            elif runner == "protocol_parity":
                for mname, prof in target_pairs:
                    mcfg = _same_endpoint_model(endpoint_cfg, mname)
                    runs.append(
                        await run_protocol_parity_suite(
                            mcfg,
                            suite_name=sname,
                            profile=prof,
                            benchmarks_dir=benchmarks_dir,
                            ledger_db=ledger_db,
                        )
                    )
            elif runner == "agent_multiturn":
                for mname, prof in target_pairs:
                    mcfg = _same_endpoint_model(endpoint_cfg, mname)
                    runs.append(
                        await run_agent_guardrail_suite(
                            mcfg,
                            suite_name=sname,
                            profile=prof,
                            benchmarks_dir=benchmarks_dir,
                            ledger_db=ledger_db,
                        )
                    )
            else:
                for budget in budgets:
                    for mname, prof in target_pairs:
                        mcfg = _same_endpoint_model(endpoint_cfg, mname)
                        runs.append(
                            await run_chat_suite(
                                mcfg,
                                sname,
                                max_concurrent=max_concurrent,
                                max_tokens_override=budget,
                                profile=prof,
                                benchmarks_dir=benchmarks_dir,
                                ledger_db=ledger_db,
                            )
                        )
        return runs

    runs = asyncio.run(_run_all())
    json_path, md_path = write_suite_report(
        runs, endpoint_base_url=endpoint_cfg.base_url, output_dir=output_dir
    )
    html_path = json_path.with_suffix(".html")
    report_payload = json.loads(json_path.read_text(encoding="utf-8"))
    html_text = render_suite_observability_html(
        report_payload,
        title=f"LLM Suite Observability Report ({', '.join(selected_suites[:4])}{'...' if len(selected_suites) > 4 else ''})",
        subtitle=f"Endpoint: {endpoint_cfg.base_url} | Suites: {len(selected_suites)} | Runs: {len(runs)}",
    )
    html_path.write_text(html_text, encoding="utf-8")

    for r in runs:
        r_pct = int(round(r["reasoning_ratio"] * 100))
        prof_tag = r.get("profile", "default")
        click.echo(
            f"[{r['suite']:26s}] {r['model']:24s} ({prof_tag:13s}) | {r['passed']}/{r['cases']} "
            f"({r['score']:.0%}) | mean={r['latency_mean_ms']:.0f}ms "
            f"p95={r['latency_p95_ms']:.0f}ms | tok={r['total_tokens']} (R={r_pct}%) "
            f"img={r['image_tokens']} | err={r['errors']} [{r['backend']}]"
        )
    click.echo(f"\nJSON report: {json_path}")
    click.echo(f"Markdown report: {md_path}")
    click.echo(f"HTML report: {html_path}")


@main.command("ladder")
@click.option(
    "--models",
    default=None,
    help="Comma-separated models to probe (defaults to LLM_MODEL from ~/.env).",
)
@click.option(
    "--model-profiles",
    default=None,
    help="Explicit model:profile pairs (e.g. 'qwen4-max:fair-default,glm-5.4:thinking-low').",
)
@click.option(
    "--profile",
    default="fair-default",
    show_default=True,
    help="Fallback execution profile when --model-profiles omits a profile.",
)
@click.option(
    "--profiles-dir",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional directory containing Markdown execution profiles.",
)
@click.option(
    "--ladders",
    default="all",
    show_default=True,
    help="Comma-separated ladders: tool-scale,context-hop,concurrency-grammar or 'all'.",
)
@click.option(
    "--tool-rungs",
    default="8,24,48,80",
    show_default=True,
    help="Comma-separated tool counts for Ladder 1A (tool-scale).",
)
@click.option(
    "--context-rungs",
    default="8000,32000,64000,110000",
    show_default=True,
    help="Comma-separated approximate target token sizes for Ladder 1B (context-hop).",
)
@click.option(
    "--concurrency-rungs",
    default="1,4,8,16",
    show_default=True,
    help="Comma-separated concurrency levels for Ladder 1C (concurrency-grammar).",
)
@click.option(
    "--grammar-trials",
    default=2,
    type=int,
    show_default=True,
    help="Trials per CFG complexity level in Ladder 1C-2.",
)
@click.option(
    "--include-anthropic/--no-anthropic",
    default=True,
    show_default=True,
    help="Run OpenAI vs Anthropic protocol burst comparison in Ladder 1C-3.",
)
@click.option(
    "--cooldown",
    default=1.5,
    type=float,
    show_default=True,
    help="Cooldown seconds between concurrency burst rungs.",
)
@click.option(
    "--trust-env/--no-trust-env",
    default=False,
    show_default=True,
    help="Inherit HTTP(S)_PROXY env vars (disabled by default).",
)
@click.option(
    "--ledger-db",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional SQLite DB path for Norma SQLiteUsageLedger accounting.",
)
@click.option(
    "--output-dir",
    "-o",
    default="results/step1-api-ladder",
    type=click.Path(path_type=Path),
    show_default=True,
    help="Directory to write JSON, Markdown, and HTML Step 1 observability reports.",
)
@click.option(
    "--stem",
    default="step1_api_ladder_report",
    show_default=True,
    help="Filename stem for generated report bundle.",
)
def ladder_cmd(
    models: str | None,
    model_profiles: str | None,
    profile: str,
    profiles_dir: Path | None,
    ladders: str,
    tool_rungs: str,
    context_rungs: str,
    concurrency_rungs: str,
    grammar_trials: int,
    include_anthropic: bool,
    cooldown: float,
    trust_env: bool,
    ledger_db: Path | None,
    output_dir: Path,
    stem: str,
) -> None:
    """Run Step 1 API & Gateway Boundary Ladders with full observability reports."""
    all_ladders = ("tool-scale", "context-hop", "concurrency-grammar")
    selected_ladders = list(all_ladders) if ladders.strip() == "all" else _parse_csv(ladders)
    unknown_l = [x for x in selected_ladders if x not in all_ladders]
    if unknown_l:
        raise click.ClickException(
            f"Unknown ladder(s): {', '.join(unknown_l)}. Valid: {', '.join(all_ladders)}"
        )

    available_profiles = discover_profiles(profiles_dir=profiles_dir)
    if profile not in available_profiles and available_profiles:
        raise click.ClickException(
            f"Unknown fallback profile {profile!r}. Valid: {', '.join(available_profiles)}"
        )
    fallback_prof = available_profiles.get(profile) or default_profile(profiles_dir=profiles_dir)

    config = load_config()
    endpoint_cfg = get_model_config(config, None)
    endpoint_cfg.trust_env = trust_env

    if model_profiles:
        try:
            pairs = parse_model_profile_specs(
                model_profiles, available_profiles, fallback_profile=fallback_prof
            )
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
    else:
        mnames = _parse_csv(models) if models else [endpoint_cfg.name]
        pairs = [(m, fallback_prof) for m in mnames]

    t_rungs = [int(x) for x in _parse_csv(tool_rungs)]
    c_rungs = [int(x) for x in _parse_csv(context_rungs)]
    k_rungs = [int(x) for x in _parse_csv(concurrency_rungs)]

    report = asyncio.run(
        run_api_boundary_ladders(
            endpoint_cfg,
            pairs,
            ladders=selected_ladders,
            tool_rungs=t_rungs,
            context_rungs=c_rungs,
            concurrency_rungs=k_rungs,
            grammar_trials=grammar_trials,
            include_anthropic=include_anthropic,
            cooldown_s=cooldown,
            ledger_db=ledger_db,
        )
    )
    json_path, md_path, html_path = save_ladder_report(report, output_dir, stem=stem)

    for tr in report.get("tool_scale") or []:
        click.echo(
            f"[tool-scale]  {tr['model']:26s} ({tr['profile']:12s}) | "
            f"max_clean={tr['max_clean_rung']} tools | first_break={tr['first_breaking_rung']}"
        )
    for cr in report.get("context_hop") or []:
        click.echo(
            f"[context-hop] {cr['model']:26s} ({cr['profile']:12s}) | "
            f"max_clean={cr['max_clean_rung']:,} tok | first_break={cr['first_breaking_rung']} | "
            f"peak_cache={cr['peak_warm_cache_hit_pct']}%"
        )
    for kr in report.get("concurrency_grammar") or []:
        click.echo(
            f"[concurrency] {kr['model']:26s} ({kr['profile']:12s}) | "
            f"peak_rps={kr['peak_effective_rps']:.2f} | first_429_c={kr['first_429_concurrency']} | "
            f"grammar_timeouts={kr['total_grammar_compile_timeouts']}"
        )
    click.echo(f"\nJSON report: {json_path}")
    click.echo(f"Markdown report: {md_path}")
    click.echo(f"HTML report: {html_path}")


@main.command("repo-patch")
@click.option(
    "--list",
    "list_only",
    is_flag=True,
    default=False,
    help="List discovered multi-file repo-patch tasks and exit.",
)
@click.option(
    "--suite-dir",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional directory containing repo-patch Markdown tasks and fixtures.",
)
@click.option(
    "--tasks",
    default=None,
    help="Comma-separated task IDs to execute (defaults to all discovered tasks).",
)
@click.option(
    "--models",
    default=None,
    help="Comma-separated models to evaluate (defaults to LLM_MODEL from ~/.env).",
)
@click.option(
    "--model-profiles",
    default=None,
    help="Explicit model:profile pairs (e.g. 'qwen4-max:fair-default,glm-5.4:thinking-low').",
)
@click.option(
    "--profile",
    default="fair-default",
    show_default=True,
    help="Fallback execution profile when --model-profiles omits a profile.",
)
@click.option(
    "--profiles-dir",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional directory containing Markdown execution profiles.",
)
@click.option(
    "--trust-env/--no-trust-env",
    default=False,
    show_default=True,
    help="Inherit HTTP(S)_PROXY env vars (disabled by default).",
)
@click.option(
    "--ledger-db",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional SQLite DB path for Norma SQLiteUsageLedger accounting.",
)
@click.option(
    "--output-dir",
    "-o",
    default="results/step3-repo-patch",
    type=click.Path(path_type=Path),
    show_default=True,
    help="Directory to write JSON, Markdown, and HTML Step 3 observability reports.",
)
@click.option(
    "--stem",
    default="step3_repo_patch_report",
    show_default=True,
    help="Filename stem for generated report bundle.",
)
def repo_patch_cmd(
    list_only: bool,
    suite_dir: Path | None,
    tasks: str | None,
    models: str | None,
    model_profiles: str | None,
    profile: str,
    profiles_dir: Path | None,
    trust_env: bool,
    ledger_db: Path | None,
    output_dir: Path,
    stem: str,
) -> None:
    """Run Step 3 isolated multi-file repo-patch tasks with hidden holdout verification."""
    discovered = discover_repo_patch_tasks(suite_dir)
    if list_only:
        click.echo("Available repo-patch tasks:")
        for t in discovered:
            click.echo(f"  - {t.task_id:24s} (max_turns={t.max_turns:2d}): {t.title}")
        return

    available_profiles = discover_profiles(profiles_dir=profiles_dir)
    if profile not in available_profiles and available_profiles:
        raise click.ClickException(
            f"Unknown fallback profile {profile!r}. Valid: {', '.join(available_profiles)}"
        )
    fallback_prof = available_profiles.get(profile) or default_profile(profiles_dir=profiles_dir)

    config = load_config()
    endpoint_cfg = get_model_config(config, None)
    endpoint_cfg.trust_env = trust_env

    if model_profiles:
        try:
            pairs = parse_model_profile_specs(
                model_profiles, available_profiles, fallback_profile=fallback_prof
            )
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
    else:
        mnames = _parse_csv(models) if models else [endpoint_cfg.name]
        pairs = [(m, fallback_prof) for m in mnames]

    selected_tasks = _parse_csv(tasks) if tasks else None
    report = asyncio.run(
        run_repo_patch_benchmark(
            endpoint_cfg,
            pairs,
            suite_dir=suite_dir,
            task_ids=selected_tasks,
            ledger_db=ledger_db,
        )
    )
    json_path, md_path, html_path = save_repo_patch_report(report, output_dir, stem=stem)

    for s in report.get("summary") or []:
        click.echo(
            f"[repo-patch] {s['model']:26s} ({s['profile']:12s}) | "
            f"holdout={s['holdout_pass']}/{s['tasks']} ({s['holdout_pass_rate']:.0%}) | "
            f"visible={s['visible_pass']}/{s['tasks']} | overfit={s['overfit_count']} | "
            f"tamper={s['tampered_count']} | avg_turns={s['avg_turns']:.1f} | "
            f"p50={s['p50_wall_ms']:.0f}ms | tok={s['total_tokens']:,} (cache={s['cache_hit_pct']:.0f}%)"
        )
    click.echo(f"\nJSON report: {json_path}")
    click.echo(f"Markdown report: {md_path}")
    click.echo(f"HTML report: {html_path}")


@main.command("trace-probe")
@click.option(
    "--from-jsonl",
    default=None,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Render an offline autopsy report directly from an existing trace.jsonl file (no API calls).",
)
@click.option(
    "--models",
    default=None,
    help="Comma-separated models to probe (defaults to LLM_MODEL from ~/.env).",
)
@click.option(
    "--model-profiles",
    default=None,
    help="Explicit model:profile pairs (e.g. 'qwen4-max:fair-default,glm-5.4:thinking-low').",
)
@click.option(
    "--profile",
    default="fair-default",
    show_default=True,
    help="Fallback execution profile when --model-profiles omits a profile.",
)
@click.option(
    "--profiles-dir",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional directory containing Markdown execution profiles.",
)
@click.option(
    "--modes",
    default="all",
    show_default=True,
    help=(
        "Comma-separated probe modes: sync-json,stream-think,cache-pair,tool-stream,budget-cliff "
        "or 'all'."
    ),
)
@click.option(
    "--prompt",
    "custom_prompt",
    default=None,
    help="Optional single custom prompt to autopsy instead of the built-in diagnostic battery.",
)
@click.option(
    "--stream/--no-stream",
    default=True,
    show_default=True,
    help="Use SSE streaming when running a custom --prompt.",
)
@click.option(
    "--trust-env/--no-trust-env",
    default=False,
    show_default=True,
    help="Inherit HTTP(S)_PROXY env vars (disabled by default).",
)
@click.option(
    "--trace-jsonl",
    default=None,
    type=click.Path(path_type=Path),
    help="Path to write per-call RequestTrace JSONL (defaults to <output-dir>/trace.jsonl).",
)
@click.option(
    "--ledger-db",
    default=None,
    type=click.Path(path_type=Path),
    help="Optional SQLite DB path for Norma SQLiteUsageLedger accounting.",
)
@click.option(
    "--output-dir",
    "-o",
    default="results/trace-probe",
    type=click.Path(path_type=Path),
    show_default=True,
    help="Directory to write trace.jsonl and JSON/Markdown/HTML autopsy reports.",
)
@click.option(
    "--stem",
    default="trace_autopsy_report",
    show_default=True,
    help="Filename stem for generated autopsy report bundle.",
)
def trace_probe_cmd(
    from_jsonl: Path | None,
    models: str | None,
    model_profiles: str | None,
    profile: str,
    profiles_dir: Path | None,
    modes: str,
    custom_prompt: str | None,
    stream: bool,
    trust_env: bool,
    trace_jsonl: Path | None,
    ledger_db: Path | None,
    output_dir: Path,
    stem: str,
) -> None:
    """Trace & verify LLM API calls with httpcore hooks, SSE phase split, 6-layer verifier & waterfalls."""
    if from_jsonl is not None:
        traces = TraceWriter.load_all(from_jsonl)
        if not traces:
            raise click.ClickException(f"No trace records found in {from_jsonl}")
        json_path, md_path, html_path = save_trace_autopsy_report(
            traces,
            output_dir,
            stem=stem,
            endpoint=str(traces[0].get("endpoint_host") or ""),
        )
        click.echo(f"Rendered autopsy for {len(traces)} trace(s) from {from_jsonl}")
        click.echo(f"JSON report: {json_path}")
        click.echo(f"Markdown report: {md_path}")
        click.echo(f"HTML report: {html_path}")
        return

    all_modes = ("sync-json", "stream-think", "cache-pair", "tool-stream", "budget-cliff")
    selected_modes = list(all_modes) if modes.strip() == "all" else _parse_csv(modes)
    unknown_m = [x for x in selected_modes if x not in all_modes]
    if unknown_m:
        raise click.ClickException(
            f"Unknown trace-probe mode(s): {', '.join(unknown_m)}. Valid: {', '.join(all_modes)}"
        )

    available_profiles = discover_profiles(profiles_dir=profiles_dir)
    if profile not in available_profiles and available_profiles:
        raise click.ClickException(
            f"Unknown fallback profile {profile!r}. Valid: {', '.join(available_profiles)}"
        )
    fallback_prof = available_profiles.get(profile) or default_profile(profiles_dir=profiles_dir)

    config = load_config()
    endpoint_cfg = get_model_config(config, None)
    endpoint_cfg.trust_env = trust_env

    if model_profiles:
        try:
            pairs = parse_model_profile_specs(
                model_profiles, available_profiles, fallback_profile=fallback_prof
            )
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
    else:
        mnames = _parse_csv(models) if models else [endpoint_cfg.name]
        pairs = [(m, fallback_prof) for m in mnames]

    eff_jsonl = trace_jsonl or (output_dir / "trace.jsonl")
    traces = asyncio.run(
        run_trace_probe(
            endpoint_cfg,
            pairs,
            modes=selected_modes,
            custom_prompt=custom_prompt,
            custom_stream=stream,
            trace_jsonl=eff_jsonl,
            ledger_db=ledger_db,
        )
    )
    json_path, md_path, html_path = save_trace_autopsy_report(
        traces,
        output_dir,
        stem=stem,
        endpoint=endpoint_cfg.base_url,
    )

    for t in traces:
        wf = t.get("waterfall_ms") or {}
        u = t.get("usage") or {}
        atts = t.get("attempts") or []
        fa = atts[-1] if atts else {}
        tps = fa.get("decode_tps")
        tps_s = f"{float(tps):.1f}tok/s" if tps is not None else "n/a"
        mode_s = "SSE" if t.get("stream") else "SYNC"
        click.echo(
            f"[{str(t.get('label', ''))[:28]:28s}] {mode_s:4s} | {str(t.get('verdict')):17s} | "
            f"att={len(atts)} | tot={float(t.get('total_elapsed_ms', 0)):5.0f}ms "
            f"(conn={float(wf.get('connect_ms', 0)):.0f} pre={float(wf.get('prefill_ttft_ms', 0)):.0f} "
            f"reas={float(wf.get('reasoning_ms', 0)):.0f} dec={float(wf.get('answer_decode_ms', 0)):.0f}) | "
            f"{tps_s:10s} | cache={float(u.get('cache_hit_ratio', 0))*100:4.0f}% | "
            f"finish={t.get('finish_reason')}"
        )
    click.echo(f"\nTrace JSONL: {eff_jsonl}")
    click.echo(f"JSON report: {json_path}")
    click.echo(f"Markdown report: {md_path}")
    click.echo(f"HTML report: {html_path}")


def _resolve_selected_profiles(
    profiles_spec: str,
    available: dict[str, ExecutionProfile],
    *,
    benchmarks_dir: Path | None,
    profiles_dir: Path | None,
    thinking: str | None,
    temperature: float | None,
    seed: int | None,
    max_tokens_override: int | None,
    preserve_reasoning: bool | None,
) -> list[ExecutionProfile]:
    """Resolve --profiles selection and apply any explicit CLI single-variable overrides."""
    spec = profiles_spec.strip()
    if spec == "all":
        chosen = list(available.values()) or [
            default_profile(benchmarks_dir=benchmarks_dir, profiles_dir=profiles_dir)
        ]
    elif spec == "matrix":
        names = [n for n in ("fair-default", "thinking-low", "greedy-t0") if n in available]
        chosen = [available[n] for n in names] or [
            default_profile(benchmarks_dir=benchmarks_dir, profiles_dir=profiles_dir)
        ]
    else:
        names = _parse_csv(spec)
        if names == ["fair-default"] and "fair-default" not in available:
            chosen = [default_profile(benchmarks_dir=benchmarks_dir, profiles_dir=profiles_dir)]
        else:
            unknown = [n for n in names if n not in available]
            if unknown:
                raise click.ClickException(
                    f"Unknown profile(s): {', '.join(unknown)}. "
                    f"Valid: {', '.join(available.keys())}"
                )
            chosen = [available[n] for n in names]

    overrides_used = any(
        x is not None
        for x in (thinking, temperature, seed, max_tokens_override, preserve_reasoning)
    )
    if not overrides_used:
        return chosen

    adjusted: list[ExecutionProfile] = []
    for prof in chosen:
        updates: dict[str, object] = {}
        suffix_parts: list[str] = []
        if thinking is not None:
            updates["thinking"] = thinking
            suffix_parts.append(f"think={thinking}")
        if temperature is not None:
            updates["temperature"] = temperature
            suffix_parts.append(f"t={temperature}")
        if seed is not None:
            updates["seed"] = seed
            suffix_parts.append(f"seed={seed}")
        if max_tokens_override is not None:
            updates["max_tokens_override"] = max_tokens_override
            suffix_parts.append(f"max={max_tokens_override}")
        if preserve_reasoning is not None:
            updates["preserve_reasoning_history"] = preserve_reasoning
            suffix_parts.append(f"rc={int(preserve_reasoning)}")
        updates["name"] = f"{prof.name}[{','.join(suffix_parts)}]"
        adjusted.append(replace(prof, **updates))
    return adjusted


main.add_command(strata)


if __name__ == "__main__":
    main()
