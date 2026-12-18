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
from llm_benchmark.scenarios.suites import (
    SUITE_CATALOG,
    ScenarioCase,
    build_systemone_cases,
    grade_systemone_case,
)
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
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Execute a chat/tool/vision scenario suite for a single model."""
    meta = SUITE_CATALOG[suite_name]
    cases: list[ScenarioCase] = meta["builder"]()
    client = LLMClient(
        model_config,
        ledger_db=ledger_db,
        namespace=f"suite:{suite_name}",
    )
    semaphore = asyncio.Semaphore(max(1, max_concurrent))
    thinking_opts = _model_thinking_overrides(model_config.name, thinking_mode)

    async def _eval_case(case: ScenarioCase) -> dict[str, Any]:
        async with semaphore:
            t0 = time.perf_counter()
            try:
                kwargs: dict[str, Any] = {
                    "messages": case.messages,
                    "max_tokens": case.max_tokens,
                }
                if case.tools is not None:
                    kwargs["tools"] = case.tools
                    kwargs["tool_choice"] = case.tool_choice
                if case.response_format is not None:
                    kwargs["response_format"] = case.response_format
                if "reasoning_effort" in thinking_opts:
                    kwargs["reasoning_effort"] = thinking_opts["reasoning_effort"]
                if "extra_body" in thinking_opts:
                    kwargs["extra_body"] = thinking_opts["extra_body"]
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

    return _summarize_suite(suite_name, meta["modality"], model_config.name, backend, items)


async def run_protocol_parity_suite(
    model_config: ModelConfig,
    *,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Compare identical prompts over OpenAI vs Anthropic protocols for the same model."""
    cases: list[ScenarioCase] = SUITE_CATALOG["protocol-parity"]["builder"]()
    openai_cfg = replace(model_config, provider="openai")
    anth_cfg = replace(
        model_config,
        provider="anthropic",
        base_url=derive_anthropic_base_url(model_config.base_url),
    )
    oa_client = LLMClient(openai_cfg, ledger_db=ledger_db, namespace="suite:protocol-parity:openai")
    an_client = LLMClient(
        anth_cfg, ledger_db=ledger_db, namespace="suite:protocol-parity:anthropic"
    )
    items: list[dict[str, Any]] = []
    try:
        backend = oa_client.backend
        for case in cases:
            t0 = time.perf_counter()
            try:
                oa_resp = await oa_client.chat(case.messages, max_tokens=case.max_tokens)
                an_resp = await an_client.chat(case.messages, max_tokens=case.max_tokens)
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
    return _summarize_suite("protocol-parity", "cross-protocol", model_config.name, backend, items)


async def run_systemone_suite(
    endpoint_config: ModelConfig,
    *,
    decision_model: str = "decision-model",
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Evaluate System-1 decision-model accuracy, escalation calibration, and monotonicity."""
    cases = build_systemone_cases()
    cfg = replace(endpoint_config, name=decision_model, provider="openai")
    client = LLMClient(cfg, ledger_db=ledger_db, namespace="suite:systemone-decision")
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

    summary = _summarize_suite("systemone-decision", "decision", decision_model, backend, items)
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
    image_model: str = "qwen-image-3.0-pro",
    judge_model: str | None = None,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Closed-loop Text-to-Image generation -> PNG header check -> VLM visual verification."""
    host = endpoint_config.base_url.split("/compatible-mode", 1)[0].rstrip("/")
    judge = judge_model or endpoint_config.name or "qwen4-max"
    prompt = (
        "A single solid red circle centered on a pure white background, "
        "flat minimalist vector icon, no text"
    )
    t0 = time.perf_counter()
    items: list[dict[str, Any]] = []
    backend = "norma"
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
                    "input": {"messages": [{"role": "user", "content": [{"text": prompt}]}]},
                    "parameters": {"size": "512*512"},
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
        judge_client = LLMClient(judge_cfg, ledger_db=ledger_db, namespace="suite:t2i-vlm-loop")
        try:
            backend = judge_client.backend
            vlm_resp = await judge_client.chat(
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": png_to_data_uri(png_bytes)}},
                            {
                                "type": "text",
                                "text": (
                                    "Inspect this generated image. Return ONLY JSON: "
                                    '{"has_red_circle": <bool>, "white_background": <bool>, '
                                    '"no_text": <bool>}.'
                                ),
                            },
                        ],
                    }
                ],
                max_tokens=512,
            )
        finally:
            await judge_client.close()

        verdict = json.loads(
            vlm_resp.text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        )
        passed = (
            bool(header["valid"])
            and verdict.get("has_red_circle") is True
            and verdict.get("white_background") is True
            and verdict.get("no_text") is True
        )
        items.append(
            {
                "case_id": "t2i_red_circle_roundtrip",
                "modality": "image-gen+vision",
                "description": f"{image_model} -> PNG check -> {judge} VLM verification",
                "score": 1.0 if passed else 0.0,
                "detail": (
                    f"png={header['width']}x{header['height']} ({len(png_bytes)}B) | "
                    f"gen_ms={gen_ms:.0f} | vlm_ms={vlm_resp.latency_ms:.0f} | verdict={verdict}"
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
                "case_id": "t2i_red_circle_roundtrip",
                "modality": "image-gen+vision",
                "description": f"{image_model} -> PNG check -> {judge} VLM verification",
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
        "t2i-vlm-loop", "image-gen+vision", f"{image_model}->{judge}", backend, items
    )


def _summarize_suite(
    suite_name: str,
    modality: str,
    model_name: str,
    backend: str,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    latencies = [float(x["latency_ms"]) for x in items]
    scores = [float(x["score"]) for x in items]
    completion_tokens = sum(int(x.get("completion_tokens", 0)) for x in items)
    reasoning_tokens = sum(int(x.get("reasoning_tokens", 0)) for x in items)
    return {
        "suite": suite_name,
        "modality": modality,
        "model": model_name,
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
        "| Suite | Modality | Model | Backend | Score | Passed | Mean ms | P95 ms | Tokens (R%) | Img Tok | Errors |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in suite_runs:
        r_pct = int(round(r["reasoning_ratio"] * 100))
        lines.append(
            f"| {r['suite']} | {r['modality']} | `{r['model']}` | {r['backend']} | "
            f"{r['score']:.2%} | {r['passed']}/{r['cases']} | "
            f"{r['latency_mean_ms']:.0f} | {r['latency_p95_ms']:.0f} | "
            f"{r['total_tokens']} ({r_pct}%) | {r['image_tokens']} | {r['errors']} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path
