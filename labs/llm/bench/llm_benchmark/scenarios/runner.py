"""Multi-scenario and multi-modal benchmark runner with Norma usage ledger integration."""

from __future__ import annotations

import asyncio
import json
import math
import statistics
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from llm_benchmark import __version__
from llm_benchmark.api.client import LLMClient, derive_anthropic_base_url
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios.graders import evaluate_json_rules, parse_json_safe
from llm_benchmark.scenarios.loader import (
    ScenarioCase,
    discover_suites,
    load_chat_suite_cases,
    load_systemone_cases,
    load_t2i_vlm_cases,
)
from llm_benchmark.scenarios.profiles import ExecutionProfile
from llm_benchmark.scenarios.suites import grade_systemone_case
from llm_benchmark.scenarios.vision_gen import inspect_png_header, png_to_data_uri


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, math.ceil(q * len(ordered)) - 1)
    return round(ordered[idx], 1)


def _model_thinking_overrides(model_name: str, thinking_mode: str) -> dict[str, Any]:
    """Resolve model-safe thinking controls (avoiding HTTP 400 on thinking-only models)."""
    lower = model_name.strip().lower()
    if thinking_mode == "default" or lower == "auto":
        return {}
    if thinking_mode == "low":
        return {"reasoning_effort": "low"}
    if thinking_mode == "off":
        # Some models (e.g. glm-5.4) reject enable_thinking=False with HTTP 400.
        if lower.startswith("glm-5.4"):
            return {"reasoning_effort": "low"}
        return {"extra_body": {"enable_thinking": False}}
    return {}


async def run_chat_suite(
    model_config: ModelConfig,
    suite_name: str,
    *,
    thinking_mode: str = "default",
    max_concurrent: int = 1,
    max_tokens_override: int | None = None,
    profile: ExecutionProfile | None = None,
    benchmarks_dir: Path | None = None,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Execute a Markdown-defined chat/tool/vision scenario suite for a single model + profile."""
    manifests = discover_suites(benchmarks_dir)
    manifest = manifests[suite_name]
    cases: list[ScenarioCase] = load_chat_suite_cases(suite_name, benchmarks_dir=benchmarks_dir)
    eff_cfg = profile.apply_to_config(model_config) if profile is not None else model_config
    profile_name = profile.name if profile is not None else "default"
    client = LLMClient(
        eff_cfg,
        ledger_db=ledger_db,
        namespace=f"suite:{suite_name}:{profile_name}",
    )
    semaphore = asyncio.Semaphore(max(1, max_concurrent))
    if profile is not None:
        eff_effort, eff_extra = profile.resolve_thinking_options(eff_cfg.name)
    else:
        thinking_opts = _model_thinking_overrides(eff_cfg.name, thinking_mode)
        eff_effort = thinking_opts.get("reasoning_effort")
        eff_extra = dict(thinking_opts.get("extra_body") or {})

    async def _eval_case(case: ScenarioCase) -> dict[str, Any]:
        async with semaphore:
            t0 = time.perf_counter()
            try:
                eff_max_tokens = (
                    profile.resolve_max_tokens(
                        case.max_tokens, explicit_override=max_tokens_override
                    )
                    if profile is not None
                    else (
                        max_tokens_override
                        if max_tokens_override is not None
                        else case.max_tokens
                    )
                )
                eff_rf = (
                    profile.resolve_response_format(case.response_format)
                    if profile is not None
                    else case.response_format
                )
                kwargs: dict[str, Any] = {
                    "messages": case.messages,
                    "max_tokens": eff_max_tokens,
                }
                if case.tools is not None:
                    kwargs["tools"] = case.tools
                    kwargs["tool_choice"] = case.tool_choice
                if eff_rf is not None:
                    kwargs["response_format"] = eff_rf
                if eff_effort is not None:
                    kwargs["reasoning_effort"] = eff_effort
                if eff_extra:
                    kwargs["extra_body"] = eff_extra
                resp = await client.chat(**kwargs)
                score, detail = case.grader(resp)
                return {
                    "case_id": case.case_id,
                    "modality": case.modality,
                    "description": case.description,
                    "score": score,
                    "detail": detail,
                    "finish_reason": resp.finish_reason,
                    "truncated": resp.finish_reason == "length",
                    "latency_ms": round(resp.latency_ms, 1),
                    "prompt_tokens": resp.prompt_tokens,
                    "completion_tokens": resp.completion_tokens,
                    "reasoning_tokens": resp.reasoning_tokens,
                    "cached_tokens": resp.cached_tokens,
                    "image_tokens": resp.image_tokens,
                    "total_tokens": resp.token_usage,
                    "returned_model": resp.model,
                    "error": None,
                }
            except Exception as exc:
                return {
                    "case_id": case.case_id,
                    "modality": case.modality,
                    "description": case.description,
                    "score": 0.0,
                    "detail": "",
                    "finish_reason": "error",
                    "truncated": False,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "reasoning_tokens": 0,
                    "cached_tokens": 0,
                    "image_tokens": 0,
                    "total_tokens": 0,
                    "returned_model": "",
                    "error": f"{type(exc).__name__}: {exc}",
                }

    try:
        items = list(await asyncio.gather(*(_eval_case(c) for c in cases)))
        backend = client.backend
    finally:
        await client.close()

    label = (
        f"{suite_name}@tok={max_tokens_override}"
        if max_tokens_override is not None
        else suite_name
    )
    summary = _summarize_suite(
        label,
        manifest.modality,
        eff_cfg.name,
        backend,
        items,
        profile_name=profile_name,
    )
    if profile is not None:
        summary["params"] = profile.to_metadata()
    if max_tokens_override is not None:
        summary["max_tokens_budget"] = max_tokens_override
    has_audit_tags = any(
        str(x.get("detail", "")).startswith(("TP:", "TN:", "FP:", "FN:")) for x in items
    )
    if suite_name == "systems-defect-audit" or has_audit_tags:
        tp = sum(1 for x in items if str(x.get("detail", "")).startswith("TP:"))
        tn = sum(1 for x in items if str(x.get("detail", "")).startswith("TN:"))
        fp = sum(1 for x in items if str(x.get("detail", "")).startswith("FP:"))
        fn = sum(
            1
            for x in items
            if str(x.get("detail", "")).startswith(("FN:", "wrong_", "ungrounded_"))
            or (x.get("truncated") and not str(x.get("detail", "")).startswith(("TN:", "FP:")))
        )
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        fpr = fp / (fp + tn) if (fp + tn) else 0.0
        summary["audit_metrics"] = {
            "tp": tp,
            "tn": tn,
            "fp": fp,
            "fn": fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "fpr": round(fpr, 4),
        }
    return summary


async def run_protocol_parity_suite(
    model_config: ModelConfig,
    *,
    suite_name: str = "protocol-parity",
    profile: ExecutionProfile | None = None,
    benchmarks_dir: Path | None = None,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Compare identical Markdown-defined prompts over OpenAI vs Anthropic protocols."""
    cases: list[ScenarioCase] = load_chat_suite_cases(suite_name, benchmarks_dir=benchmarks_dir)
    eff_cfg = profile.apply_to_config(model_config) if profile is not None else model_config
    profile_name = profile.name if profile is not None else "default"
    openai_cfg = replace(eff_cfg, provider="openai")
    anth_cfg = replace(
        eff_cfg,
        provider="anthropic",
        base_url=derive_anthropic_base_url(eff_cfg.base_url),
    )
    oa_client = LLMClient(
        openai_cfg, ledger_db=ledger_db, namespace=f"suite:{suite_name}:openai:{profile_name}"
    )
    an_client = LLMClient(
        anth_cfg, ledger_db=ledger_db, namespace=f"suite:{suite_name}:anthropic:{profile_name}"
    )
    items: list[dict[str, Any]] = []
    try:
        backend = oa_client.backend
        for case in cases:
            t0 = time.perf_counter()
            try:
                eff_max_tokens = (
                    profile.resolve_max_tokens(case.max_tokens)
                    if profile is not None
                    else case.max_tokens
                )
                oa_resp = await oa_client.chat(case.messages, max_tokens=eff_max_tokens)
                an_resp = await an_client.chat(case.messages, max_tokens=eff_max_tokens)
                oa_score, _ = case.grader(oa_resp)
                an_score, _ = case.grader(an_resp)
                parity = oa_score == 1.0 and an_score == 1.0
                items.append(
                    {
                        "case_id": case.case_id,
                        "modality": "cross-protocol",
                        "description": case.description,
                        "score": 1.0 if parity else 0.0,
                        "detail": (
                            f"openai=({oa_score:.0f}, {oa_resp.latency_ms:.0f}ms, "
                            f"ans={oa_resp.text.strip()[:30]!r}) | "
                            f"anthropic=({an_score:.0f}, {an_resp.latency_ms:.0f}ms, "
                            f"ans={an_resp.text.strip()[:30]!r})"
                        ),
                        "finish_reason": f"{oa_resp.finish_reason}/{an_resp.finish_reason}",
                        "truncated": (
                            oa_resp.finish_reason == "length"
                            or an_resp.finish_reason == "max_tokens"
                        ),
                        "latency_ms": round((oa_resp.latency_ms + an_resp.latency_ms) / 2.0, 1),
                        "openai_latency_ms": round(oa_resp.latency_ms, 1),
                        "anthropic_latency_ms": round(an_resp.latency_ms, 1),
                        "prompt_tokens": oa_resp.prompt_tokens + an_resp.prompt_tokens,
                        "completion_tokens": oa_resp.completion_tokens + an_resp.completion_tokens,
                        "reasoning_tokens": oa_resp.reasoning_tokens + an_resp.reasoning_tokens,
                        "cached_tokens": oa_resp.cached_tokens + an_resp.cached_tokens,
                        "image_tokens": 0,
                        "total_tokens": oa_resp.token_usage + an_resp.token_usage,
                        "returned_model": f"{oa_resp.model}/{an_resp.model}",
                        "error": None,
                    }
                )
            except Exception as exc:
                items.append(
                    {
                        "case_id": case.case_id,
                        "modality": "cross-protocol",
                        "description": case.description,
                        "score": 0.0,
                        "detail": "",
                        "finish_reason": "error",
                        "truncated": False,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "cached_tokens": 0,
                        "image_tokens": 0,
                        "total_tokens": 0,
                        "returned_model": "",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
    finally:
        await oa_client.close()
        await an_client.close()
    summary = _summarize_suite(
        suite_name,
        "cross-protocol",
        eff_cfg.name,
        backend,
        items,
        profile_name=profile_name,
    )
    if profile is not None:
        summary["params"] = profile.to_metadata()
    return summary


async def run_systemone_suite(
    endpoint_config: ModelConfig,
    *,
    suite_name: str = "systemone-decision",
    decision_model: str = "decision-model",
    benchmarks_dir: Path | None = None,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Evaluate System-1 decision-model accuracy, escalation calibration, and monotonicity."""
    cases = load_systemone_cases(suite_name, benchmarks_dir=benchmarks_dir)
    cfg = replace(endpoint_config, name=decision_model, provider="openai")
    client = LLMClient(cfg, ledger_db=ledger_db, namespace=f"suite:{suite_name}")
    items: list[dict[str, Any]] = []
    severities: list[tuple[int, float]] = []
    try:
        backend = client.backend
        for case in cases:
            t0 = time.perf_counter()
            try:
                resp = await client.systemone(case.state, case.questions, model=decision_model)
                score, info = grade_systemone_case(case, resp)
                severities.append((case.expected_severity_rank, info["severity_score"]))
                items.append(
                    {
                        "case_id": case.case_id,
                        "modality": "decision",
                        "description": case.description,
                        "score": score,
                        "detail": json.dumps(info, ensure_ascii=False),
                        "finish_reason": "stop",
                        "truncated": False,
                        "latency_ms": round(resp.latency_ms, 1),
                        "server_latency_ms": resp.server_latency_ms,
                        "prompt_tokens": resp.input_tokens,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "cached_tokens": 0,
                        "image_tokens": 0,
                        "total_tokens": resp.input_tokens,
                        "returned_model": resp.model,
                        "error": None,
                    }
                )
            except Exception as exc:
                items.append(
                    {
                        "case_id": case.case_id,
                        "modality": "decision",
                        "description": case.description,
                        "score": 0.0,
                        "detail": "",
                        "finish_reason": "error",
                        "truncated": False,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "cached_tokens": 0,
                        "image_tokens": 0,
                        "total_tokens": 0,
                        "returned_model": "",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
    finally:
        await client.close()

    summary = _summarize_suite(suite_name, "decision", decision_model, backend, items)
    ordered = [score for _, score in sorted(severities)]
    monotonic = len(ordered) >= 2 and ordered[0] < ordered[-1] and all(
        ordered[i] <= ordered[i + 1] + 0.15 for i in range(len(ordered) - 1)
    )
    summary["monotonic_severity"] = monotonic
    summary["severity_progression"] = ordered
    return summary


async def run_t2i_vlm_loop_suite(
    endpoint_config: ModelConfig,
    *,
    suite_name: str = "t2i-vlm-loop",
    image_model: str = "qwen-image-3.0-pro",
    judge_model: str | None = None,
    benchmarks_dir: Path | None = None,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Closed-loop Text-to-Image generation -> PNG header check -> VLM visual verification."""
    docs = load_t2i_vlm_cases(suite_name, benchmarks_dir=benchmarks_dir)
    host = endpoint_config.base_url.split("/compatible-mode", 1)[0].rstrip("/")
    judge = judge_model or endpoint_config.name or "qwen4-max"
    items: list[dict[str, Any]] = []
    backend = "norma"

    for doc in docs:
        t0 = time.perf_counter()
        size = str(doc.frontmatter.get("size") or "512*512")
        judge_prompt = str(doc.oracle["judge_prompt"])
        rules = list(doc.oracle["rules"])
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(max(90.0, endpoint_config.timeout)),
                trust_env=endpoint_config.trust_env,
            ) as http:
                r = await http.post(
                    f"{host}/api/v1/services/aigc/multimodal-generation/generation",
                    headers={"Authorization": f"Bearer {endpoint_config.api_key}"},
                    json={
                        "model": image_model,
                        "input": {
                            "messages": [{"role": "user", "content": [{"text": doc.prompt}]}]
                        },
                        "parameters": {"size": size},
                    },
                )
                r.raise_for_status()
                gen_ms = (time.perf_counter() - t0) * 1000.0
                data = r.json()
                contents = data["output"]["choices"][0]["message"]["content"]
                image_url = next(
                    (c["image"] for c in contents if isinstance(c, dict) and c.get("image")),
                    "",
                )
                if not image_url:
                    raise ValueError("Image generation response contained no image URL")
                img_resp = await http.get(image_url)
                img_resp.raise_for_status()
                png_bytes = img_resp.content
                header = inspect_png_header(png_bytes)

            judge_cfg = replace(endpoint_config, name=judge, provider="openai")
            judge_client = LLMClient(
                judge_cfg, ledger_db=ledger_db, namespace=f"suite:{suite_name}"
            )
            try:
                backend = judge_client.backend
                vlm_resp = await judge_client.chat(
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "image_url",
                                    "image_url": {"url": png_to_data_uri(png_bytes)},
                                },
                                {"type": "text", "text": judge_prompt},
                            ],
                        }
                    ],
                    max_tokens=doc.max_tokens,
                )
            finally:
                await judge_client.close()

            verdict, err = parse_json_safe(vlm_resp.text)
            if err or not isinstance(verdict, dict):
                passed = False
                rule_detail = err or "expected JSON object"
            else:
                rules_ok, rule_detail = evaluate_json_rules(verdict, rules)
                passed = bool(header["valid"]) and rules_ok
            items.append(
                {
                    "case_id": doc.case_id,
                    "modality": doc.modality,
                    "description": f"{doc.title} ({image_model} -> {judge})",
                    "score": 1.0 if passed else 0.0,
                    "detail": (
                        f"png={header['width']}x{header['height']} ({len(png_bytes)}B) | "
                        f"gen_ms={gen_ms:.0f} | vlm_ms={vlm_resp.latency_ms:.0f} | {rule_detail}"
                    ),
                    "finish_reason": vlm_resp.finish_reason,
                    "truncated": False,
                    "latency_ms": round(gen_ms + vlm_resp.latency_ms, 1),
                    "gen_latency_ms": round(gen_ms, 1),
                    "vlm_latency_ms": round(vlm_resp.latency_ms, 1),
                    "prompt_tokens": vlm_resp.prompt_tokens,
                    "completion_tokens": vlm_resp.completion_tokens,
                    "reasoning_tokens": vlm_resp.reasoning_tokens,
                    "cached_tokens": vlm_resp.cached_tokens,
                    "image_tokens": vlm_resp.image_tokens,
                    "total_tokens": vlm_resp.token_usage,
                    "returned_model": f"{image_model}->{vlm_resp.model}",
                    "error": None,
                }
            )
        except Exception as exc:
            items.append(
                {
                    "case_id": doc.case_id,
                    "modality": doc.modality,
                    "description": f"{doc.title} ({image_model} -> {judge})",
                    "score": 0.0,
                    "detail": "",
                    "finish_reason": "error",
                    "truncated": False,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "reasoning_tokens": 0,
                    "cached_tokens": 0,
                    "image_tokens": 0,
                    "total_tokens": 0,
                    "returned_model": "",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    return _summarize_suite(
        suite_name, "image-gen+vision", f"{image_model}->{judge}", backend, items
    )


def _summarize_suite(
    suite_name: str,
    modality: str,
    model_name: str,
    backend: str,
    items: list[dict[str, Any]],
    *,
    profile_name: str = "default",
) -> dict[str, Any]:
    latencies = [float(x["latency_ms"]) for x in items]
    scores = [float(x["score"]) for x in items]
    completion_tokens = sum(int(x.get("completion_tokens", 0)) for x in items)
    reasoning_tokens = sum(int(x.get("reasoning_tokens", 0)) for x in items)
    return {
        "suite": suite_name,
        "modality": modality,
        "model": model_name,
        "profile": profile_name,
        "backend": backend,
        "cases": len(items),
        "score": round(sum(scores) / len(scores), 4) if scores else 0.0,
        "passed": sum(1 for s in scores if s >= 1.0),
        "errors": sum(1 for x in items if x.get("error")),
        "truncated": sum(1 for x in items if x.get("truncated")),
        "latency_mean_ms": round(statistics.mean(latencies), 1) if latencies else 0.0,
        "latency_p50_ms": _percentile(latencies, 0.5),
        "latency_p95_ms": _percentile(latencies, 0.95),
        "prompt_tokens": sum(int(x.get("prompt_tokens", 0)) for x in items),
        "completion_tokens": completion_tokens,
        "reasoning_tokens": reasoning_tokens,
        "reasoning_ratio": (
            round(reasoning_tokens / completion_tokens, 3) if completion_tokens else 0.0
        ),
        "image_tokens": sum(int(x.get("image_tokens", 0)) for x in items),
        "total_tokens": sum(int(x.get("total_tokens", 0)) for x in items),
        "items": items,
    }


def write_suite_report(
    suite_runs: list[dict[str, Any]],
    *,
    endpoint_base_url: str,
    output_dir: Path,
) -> tuple[Path, Path]:
    """Write JSON + Markdown summary report for multi-scenario / multi-modal runs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    json_path = output_dir / f"suite_report_{ts}.json"
    md_path = output_dir / f"suite_report_{ts}.md"

    payload = {
        "meta": {
            "benchmark_version": __version__,
            "timestamp": datetime.now(UTC).isoformat(),
            "endpoint_base_url": endpoint_base_url,
            "run_count": len(suite_runs),
        },
        "runs": suite_runs,
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        "# Multi-Scenario & Multi-Modal LLM Benchmark Report",
        "",
        f"- Timestamp: `{payload['meta']['timestamp']}`",
        f"- Endpoint: `{endpoint_base_url}`",
        "",
        "| Suite | Modality | Model | Profile | Backend | Score | Passed | Mean ms | P95 ms | Tokens (R%) | Img Tok | Errors |",
        "| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in suite_runs:
        r_pct = int(round(r["reasoning_ratio"] * 100))
        prof = r.get("profile", "default")
        lines.append(
            f"| {r['suite']} | {r['modality']} | `{r['model']}` | `{prof}` | {r['backend']} | "
            f"{r['score']:.2%} | {r['passed']}/{r['cases']} | "
            f"{r['latency_mean_ms']:.0f} | {r['latency_p95_ms']:.0f} | "
            f"{r['total_tokens']} ({r_pct}%) | {r['image_tokens']} | {r['errors']} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path
