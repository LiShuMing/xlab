"""Sequential local SSE measurements with explicit monitoring conditions."""

import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path
from uuid import uuid4

from llm_observe import manager, model
from llm_observe.client import probe
from llm_observe.paths import LOCAL, local_origin, write_json


def distribution(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "p50": None, "p95": None}
    return {
        "n": len(values),
        "p50": statistics.median(values),
        "p95": sorted(values)[math.ceil(0.95 * len(values)) - 1],
    }


def measurements(summary: dict) -> dict:
    """Use observed token IDs for token timing, never count SSE chunks as tokens."""
    start = summary["started_ns"]
    elapsed = (summary["done_ns"] - start) / 1e6
    count = (summary["usage"] or {}).get("completion_tokens")
    ids = summary["output_token_ids"]
    first = summary.get("first_token_ns")
    visible = summary.get("first_visible_ns")
    tpot = None
    if len(ids) > 1 and first is not None and summary["last_token_ns"] > first:
        tpot = (summary["last_token_ns"] - first) / 1e6 / (len(ids) - 1)
    return {
        "e2e_ms": elapsed,
        "ttft_ms": None if first is None else (first - start) / 1e6,
        "first_visible_ms": None if visible is None else (visible - start) / 1e6,
        "tpot_ms": tpot,
        "decode_tokens_s": 1000 / tpot if tpot else None,
        "completion_tokens": count,
        "e2e_tokens_s": count * 1000 / elapsed if count and elapsed > 0 else None,
    }


def condition(args: argparse.Namespace) -> dict:
    origin = local_origin(args.model_url)
    if args.rounds < 1 or args.warmups < 0 or args.max_tokens < 1:
        raise ValueError("Invalid measurement size")
    if args.backend != "vllm" and args.condition not in {"bare", "monitored"}:
        raise ValueError("Server tracing requires the vLLM backend")
    if args.condition in {"bare", "monitored"} and model.PROCESS.exists():
        managed = json.loads(model.PROCESS.read_text())
        if managed["model_url"] == origin and model.matches(managed["api"]):
            raise RuntimeError("Direct controls cannot target the lab's traced model")
    if args.condition == "bare":
        if manager.STATE.exists():
            raise RuntimeError("Bare requires the lab monitoring stack to be stopped")
        return {"server_instrumentation": "unverified"}
    state = json.loads(manager.STATE.read_text())
    if state["model_url"] != origin or manager.status() != 0:
        raise RuntimeError("Expected a healthy monitoring stack for this endpoint")
    if args.condition == "monitored":
        return {"server_instrumentation": "unverified", "monitor_run": state["run_id"]}
    process = json.loads(model.PROCESS.read_text())
    profile = json.loads(model.PROFILE.read_text())
    if (
        process["model_url"] != origin
        or not model.matches(process["api"])
        or model.listener(origin) != process["api"]["pid"]
        or profile["instrument"] != (args.condition != "base")
    ):
        raise RuntimeError("Managed model does not match the requested tracing condition")
    return {"monitor_run": state["run_id"], "model_run": process["run_id"], "profile": profile}


def benchmark(args: argparse.Namespace) -> dict:
    environment = condition(args)
    direct = args.condition in {"bare", "monitored"}
    artifact = LOCAL / "artifacts" / f"benchmark-{uuid4().hex}"
    artifact.mkdir()
    print(f"Benchmark artifacts: {artifact}", flush=True)
    write_json(artifact / "experiment.json", {**vars(args), **environment})
    rows = []
    try:
        for index in range(-args.warmups, args.rounds):
            result = probe(
                args.model,
                args.prompt,
                args.max_tokens,
                require_server_traces=not direct,
                quiet=True,
                trace_mode="off" if direct or args.condition == "base" else args.condition,
                direct_url=args.model_url if direct else None,
                backend=args.backend,
                require_core=args.condition in {"compact", "full"},
            )
            request = Path(result["artifact_dir"])
            summary = json.loads((request / "summary.json").read_text())
            if abs(summary["clock_difference_ms"]) > 50:
                raise RuntimeError("Wall/monotonic clocks diverged")
            if not direct:
                spans = json.loads((request / "trace.json").read_text())["data"][0]["spans"]
                if any(
                    tag["key"] == "error" and tag["value"] is True
                    for span in spans
                    for tag in span["tags"]
                ):
                    raise RuntimeError("Server trace contains an error")
                core = [s for s in spans if s["operationName"] == "core.request"]
                if len(core) != int(args.condition in {"compact", "full"}):
                    raise RuntimeError("Unexpected Core coverage for requested condition")
                if core:
                    attrs = {t["key"]: t["value"] for t in core[0]["tags"]}
                    if (attrs.get("llm.trace_mode"), attrs.get("llm.run_id")) != (
                        args.condition,
                        environment["model_run"],
                    ):
                        raise RuntimeError("Core trace mode or model run changed")
            ids = summary["output_token_ids"]
            rows.append(
                {
                    "warmup": index < 0,
                    "request": request.name,
                    "content_sha256": summary["content_sha256"],
                    "output_ids_sha256": hashlib.sha256(json.dumps(ids).encode()).hexdigest()
                    if ids
                    else None,
                    **measurements(summary),
                }
            )
            write_json(artifact / "rows.json", rows)
        if condition(args) != environment:
            raise RuntimeError("Monitoring or model environment changed during benchmark")
        measured = rows[args.warmups :]
        report = {
            "condition": args.condition,
            "backend": args.backend,
            "server_tracing_verified": not direct,
            "content_variants": len({r["content_sha256"] for r in measured})
            if all(r["content_sha256"] for r in measured)
            else None,
            "output_id_variants": len({r["output_ids_sha256"] for r in measured})
            if all(r["output_ids_sha256"] for r in measured)
            else None,
            "metrics": {
                name: distribution([r[name] for r in measured if r[name] is not None])
                for name in (
                    "ttft_ms",
                    "first_visible_ms",
                    "e2e_ms",
                    "tpot_ms",
                    "decode_tokens_s",
                    "completion_tokens",
                    "e2e_tokens_s",
                )
            },
        }
        write_json(artifact / "report.json", report)
    except BaseException as exc:
        write_json(
            artifact / "failure.json",
            {
                "error_type": type(exc).__name__,
                "completed": len(rows),
                "automatic_retry": False,
            },
        )
        raise
    print(json.dumps(report, indent=2))
    return report


def compare(baseline: str, candidate: str, max_e2e_regression_pct: float | None = None) -> dict:
    """Compare two completed local reports without sending another request."""
    if max_e2e_regression_pct is not None and (
        not math.isfinite(max_e2e_regression_pct) or max_e2e_regression_pct < 0
    ):
        raise ValueError("Expected a finite non-negative regression budget")
    artifacts = (LOCAL / "artifacts").resolve()
    dirs = [Path(name).resolve() for name in (baseline, candidate)]
    if dirs[0] == dirs[1]:
        raise ValueError("Choose two different benchmark runs")
    runs = []
    for directory in dirs:
        if directory.parent != artifacts or not directory.name.startswith("benchmark-"):
            raise ValueError("Expected a private benchmark directory in .local/artifacts")
        if (directory / "failure.json").exists():
            raise ValueError("Cannot compare a failed run")
        config = json.loads((directory / "experiment.json").read_text())
        rows = json.loads((directory / "rows.json").read_text())
        measured = [row for row in rows if not row["warmup"]]
        if len(measured) != config["rounds"] or not measured:
            raise ValueError("Incomplete benchmark run")
        report = json.loads((directory / "report.json").read_text())
        runs.append((config, measured, report["metrics"]))
    (before, left, a), (after, right, b) = runs
    for key in ("model", "model_url", "backend", "max_tokens", "prompt", "warmups", "rounds"):
        if before[key] != after[key]:
            raise ValueError(f"Benchmark input changed: {key}")
    key = "output_ids_sha256" if before["backend"] == "vllm" else "content_sha256"
    outputs = {row.get(key) for row in left + right}
    if len(outputs) != 1 or None in outputs:
        raise ValueError("Output changed or is unverifiable; inspect the separate runs")
    changes = {}
    for name, start in a.items():
        end = b[name]
        if start["n"] != len(left) or end["n"] != len(right):
            continue
        changes[name] = {
            q: (end[q] / start[q] - 1) * 100 if start[q] else None for q in ("p50", "p95")
        }
    delta = changes.get("e2e_ms", {}).get("p50")
    if delta is None:
        raise ValueError("Missing E2E baseline")
    failed = (
        max_e2e_regression_pct is not None
        and delta > max_e2e_regression_pct
        and not math.isclose(delta, max_e2e_regression_pct, abs_tol=1e-10)
    )
    result = {
        "runs": [d.name for d in dirs],
        "conditions": [before["condition"], after["condition"]],
        "samples_per_run": len(left),
        "output_check": key,
        "change_pct": changes,
        "max_e2e_regression_pct": max_e2e_regression_pct,
        "budget_exceeded": failed,
        "scope": "Client observations only. Cache, KV and background load are not verified.",
    }
    path = artifacts / f"comparison-{uuid4().hex}.json"
    write_json(path, result)
    print(json.dumps({"report": str(path), **result}, indent=2))
    if failed:
        raise RuntimeError("Median E2E regression exceeded the configured budget")
    return result
