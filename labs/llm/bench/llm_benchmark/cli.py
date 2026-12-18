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
from datetime import UTC, datetime
from pathlib import Path

import click

from llm_benchmark import __version__
from llm_benchmark.api.client import LLMClient
from llm_benchmark.config import ModelConfig, get_model_config, load_config
from llm_benchmark.datasets import build_dataset, list_datasets
from llm_benchmark.isolated_python import candidate_code
from llm_benchmark.metrics.code_metrics import compute_pass_at_k_scores
from llm_benchmark.metrics.math_metrics import math_score
from llm_benchmark.reporter.html_reporter import save_html_report
from llm_benchmark.reporter.json_reporter import build_result_json, diff_results, save_results
from llm_benchmark.runner.sandbox import CodeSandbox
from llm_benchmark.scenarios import (
    SUITE_CATALOG,
    default_suites,
    list_suites,
    run_chat_suite,
    run_protocol_parity_suite,
    run_systemone_suite,
    run_t2i_vlm_loop_suite,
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
@click.option("--list", "list_only", is_flag=True, help="List all built-in scenario suites.")
@click.option(
    "--suites",
    default="default",
    help=(
        "Comma-separated suite names, 'default' (text+tool+code+vision), "
        "or 'all' (includes protocol-parity and systemone-decision)."
    ),
)
@click.option(
    "--models",
    default=None,
    help="Comma-separated models to test (defaults to LLM_MODEL from ~/.env).",
)
@click.option(
    "--thinking",
    type=click.Choice(["default", "low", "off"]),
    default="default",
    show_default=True,
    help="Thinking mode control (auto-safeguards thinking-only models like glm-5.4).",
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
    suites: str,
    models: str | None,
    thinking: str,
    max_concurrent: int,
    trust_env: bool,
    ledger_db: Path | None,
    output_dir: Path,
    image_model: str,
    decision_model: str,
) -> None:
    """Run deterministic multi-scenario & multi-modal capability suites (backed by Norma)."""
    if list_only:
        click.echo("Available scenario suites:")
        for name in list_suites():
            meta = SUITE_CATALOG[name]
            tag = " [default]" if meta["default"] else ""
            click.echo(f"  - {name:20s} ({meta['modality']:16s}){tag}: {meta['description']}")
        return

    if suites == "default":
        selected_suites = default_suites()
    elif suites == "all":
        selected_suites = [*default_suites(), "protocol-parity", "systemone-decision"]
    else:
        selected_suites = _parse_csv(suites)
        unknown = [s for s in selected_suites if s not in SUITE_CATALOG]
        if unknown:
            raise click.ClickException(
                f"Unknown suite(s): {', '.join(unknown)}. Valid: {', '.join(list_suites())}"
            )

    config = load_config()
    endpoint_cfg = get_model_config(config, None)
    endpoint_cfg.trust_env = trust_env
    model_names = _parse_csv(models) if models else [endpoint_cfg.name]

    async def _run_all() -> list[dict]:
        runs: list[dict] = []
        for sname in selected_suites:
            if sname == "systemone-decision":
                runs.append(
                    await run_systemone_suite(
                        endpoint_cfg,
                        decision_model=decision_model,
                        ledger_db=ledger_db,
                    )
                )
            elif sname == "t2i-vlm-loop":
                runs.append(
                    await run_t2i_vlm_loop_suite(
                        endpoint_cfg,
                        image_model=image_model,
                        judge_model=model_names[0],
                        ledger_db=ledger_db,
                    )
                )
            elif sname == "protocol-parity":
                for mname in model_names:
                    mcfg = _same_endpoint_model(endpoint_cfg, mname)
                    runs.append(await run_protocol_parity_suite(mcfg, ledger_db=ledger_db))
            else:
                for mname in model_names:
                    mcfg = _same_endpoint_model(endpoint_cfg, mname)
                    runs.append(
                        await run_chat_suite(
                            mcfg,
                            sname,
                            thinking_mode=thinking,
                            max_concurrent=max_concurrent,
                            ledger_db=ledger_db,
                        )
                    )
        return runs

    runs = asyncio.run(_run_all())
    json_path, md_path = write_suite_report(
        runs, endpoint_base_url=endpoint_cfg.base_url, output_dir=output_dir
    )

    for r in runs:
        r_pct = int(round(r["reasoning_ratio"] * 100))
        click.echo(
            f"[{r['suite']:18s}] {r['model']:26s} | {r['passed']}/{r['cases']} "
            f"({r['score']:.0%}) | mean={r['latency_mean_ms']:.0f}ms "
            f"p95={r['latency_p95_ms']:.0f}ms | tok={r['total_tokens']} (R={r_pct}%) "
            f"img={r['image_tokens']} | err={r['errors']} [{r['backend']}]"
        )
    click.echo(f"\nJSON report: {json_path}")
    click.echo(f"Markdown report: {md_path}")


main.add_command(strata)


if __name__ == "__main__":
    main()
