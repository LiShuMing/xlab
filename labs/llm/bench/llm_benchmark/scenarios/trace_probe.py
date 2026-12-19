"""Diagnostic LLM API Trace Probe (`llm-bench trace-probe`).

Executes a compact, deterministic battery of probes (sync JSON, streaming SSE phase split,
cold->warm prefix-cache verification pair, streaming tool-call contract, and an intentional
tight-budget cliff probe) OR a single custom prompt, emitting ``trace.jsonl`` plus a
standalone JSON/Markdown/HTML autopsy report with inline SVG phase waterfalls.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from llm_benchmark.api.client import LLMClient
from llm_benchmark.api.trace import (
    TraceWriter,
    VerificationContract,
    verify_request_trace,
)
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios.graders import parse_json_safe
from llm_benchmark.scenarios.observability import save_trace_autopsy_report
from llm_benchmark.scenarios.profiles import ExecutionProfile

logger = logging.getLogger(__name__)

_PROBE_TOOL: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "lookup_service_slo",
            "description": "Fetch live latency and error budget SLO for a service.",
            "parameters": {
                "type": "object",
                "properties": {
                    "service": {"type": "string"},
                    "window_minutes": {"type": "integer"},
                },
                "required": ["service", "window_minutes"],
            },
        },
    }
]


def _build_cache_prefix(nonce: str, target_blocks: int = 120) -> str:
    """Build a ~5K-token realistic static prefix guaranteed unique per probe run."""
    lines = [
        f"# Service Architecture & Runbook Compendium (probe_nonce={nonce})",
        "Answer user queries strictly in compact JSON using the exact values below.",
        "",
    ]
    for i in range(target_blocks):
        lines.append(
            f"[MOD-{i:03d}] service=edge_router_{i:03d} region=eu-west-{(i % 4) + 1} "
            f"port={8000 + i} p99_slo_ms={35 + (i % 40)} owner=platform-{(i % 9) + 1}"
        )
    lines.append(
        f"[TARGET_RECORD] service=billing_core_{nonce[:4]} primary_port=9443 "
        f"failover_region=ap-northeast-1 slo_p99_ms=42"
    )
    return "\n".join(lines)


async def run_trace_probe(
    endpoint_cfg: ModelConfig,
    model_profiles: Sequence[tuple[str, ExecutionProfile]],
    *,
    modes: Sequence[str] = (
        "sync-json",
        "stream-think",
        "cache-pair",
        "tool-stream",
        "budget-cliff",
    ),
    custom_prompt: str | None = None,
    custom_stream: bool = True,
    trace_jsonl: Path | None = None,
    ledger_db: Path | None = None,
) -> list[dict[str, Any]]:
    """Execute diagnostic trace probes and return serialized ``RequestTrace`` dicts."""
    collected: list[dict[str, Any]] = []

    for model_name, prof in model_profiles:
        eff_cfg = prof.apply_to_config(replace(endpoint_cfg, name=model_name))
        think_effort, think_extra = prof.resolve_thinking_options(model_name)
        think_kw: dict[str, Any] = {}
        if think_effort is not None:
            think_kw["reasoning_effort"] = think_effort
        if think_extra:
            think_kw["extra_body"] = think_extra

        client = LLMClient(
            eff_cfg,
            ledger_db=ledger_db,
            trace_jsonl=trace_jsonl,
            namespace=f"trace-probe:{prof.name}",
        )
        run_trace_id = f"probe-{uuid.uuid4().hex[:10]}"
        try:
            if custom_prompt is not None:
                try:
                    resp = await client.chat(
                        [{"role": "user", "content": custom_prompt}],
                        max_tokens=prof.resolve_max_tokens(2048),
                        stream=custom_stream,
                        trace_id=run_trace_id,
                        label=f"custom:{model_name}@{prof.name}",
                        **think_kw,
                    )
                    if resp.trace is not None:
                        collected.append(resp.trace.to_dict())
                except Exception as exc:
                    logger.warning("trace-probe custom(%s) failed: %s", model_name, exc)
                continue

            # 1. Sync JSON contract probe (httpcore connect/TTFB + L4 strict JSON)
            if "sync-json" in modes:
                try:
                    resp = await client.chat(
                        [
                            {
                                "role": "system",
                                "content": 'Output compact JSON only: {"sum": <int>, "status": "ok"}.',
                            },
                            {"role": "user", "content": "Compute 37 * 19 + 41 and return JSON."},
                        ],
                        max_tokens=prof.resolve_max_tokens(1024),
                        stream=False,
                        trace_id=run_trace_id,
                        turn_idx=1,
                        label=f"sync-json:{model_name}",
                        verification_contract=VerificationContract(expect_json=True),
                        **think_kw,
                    )
                    if resp.trace is not None:
                        parsed, _ = parse_json_safe(resp.text)
                        ok = isinstance(parsed, dict) and parsed.get("sum") == 744
                        verify_request_trace(
                            resp.trace,
                            response_text=resp.text,
                            contract=VerificationContract(
                                expect_json=True,
                                semantic_score=1.0 if ok else 0.0,
                                semantic_detail="sum==744" if ok else f"got={parsed!r}",
                            ),
                        )
                        collected.append(resp.trace.to_dict())
                except Exception as exc:
                    logger.warning("trace-probe sync-json(%s) failed: %s", model_name, exc)
            # 2. Streaming SSE phase split probe (connect | prefill/TTFT | reasoning | decode)
            if "stream-think" in modes:
                try:
                    resp = await client.chat(
                        [
                            {
                                "role": "system",
                                "content": 'Solve carefully and output compact JSON only: {"answer": <int>}.',
                            },
                            {
                                "role": "user",
                                "content": (
                                    "A cluster processes 180 req/s across 3 nodes. One node drops "
                                    "and the remaining 2 nodes take a 25% latency penalty that cuts "
                                    "each node's throughput by 20%. What is the new total req/s?"
                                ),
                            },
                        ],
                        max_tokens=prof.resolve_max_tokens(2048),
                        stream=True,
                        trace_id=run_trace_id,
                        turn_idx=2,
                        label=f"stream-think:{model_name}",
                        verification_contract=VerificationContract(expect_json=True),
                        **think_kw,
                    )
                    if resp.trace is not None:
                        parsed, _ = parse_json_safe(resp.text)
                        # Each node baseline = 60 req/s -> 20% drop = 48 req/s -> 2 nodes = 96
                        ok = isinstance(parsed, dict) and parsed.get("answer") == 96
                        verify_request_trace(
                            resp.trace,
                            response_text=resp.text,
                            contract=VerificationContract(
                                expect_json=True,
                                semantic_score=1.0 if ok else 0.0,
                                semantic_detail="answer==96" if ok else f"got={parsed!r}",
                            ),
                        )
                        collected.append(resp.trace.to_dict())
                except Exception as exc:
                    logger.warning("trace-probe stream-think(%s) failed: %s", model_name, exc)

            # 3. Cold -> Warm Prefix Cache Verification Pair (identical prefix_sha256!)
            if "cache-pair" in modes:
                nonce = uuid.uuid4().hex[:8]
                prefix_doc = _build_cache_prefix(nonce)
                try:
                    r_cold = await client.chat(
                        [
                            {"role": "system", "content": prefix_doc},
                            {
                                "role": "user",
                                "content": (
                                    f"For billing_core_{nonce[:4]}, return JSON only: "
                                    '{"primary_port": <int>}'
                                ),
                            },
                        ],
                        max_tokens=prof.resolve_max_tokens(1024),
                        stream=True,
                        trace_id=run_trace_id,
                        turn_idx=3,
                        label=f"cache-cold:{model_name}",
                        verification_contract=VerificationContract(expect_json=True),
                        **think_kw,
                    )
                    if r_cold.trace is not None:
                        p1, _ = parse_json_safe(r_cold.text)
                        ok1 = isinstance(p1, dict) and p1.get("primary_port") == 9443
                        verify_request_trace(
                            r_cold.trace,
                            response_text=r_cold.text,
                            contract=VerificationContract(
                                expect_json=True,
                                semantic_score=1.0 if ok1 else 0.0,
                                semantic_detail="primary_port==9443" if ok1 else f"got={p1!r}",
                            ),
                        )
                        collected.append(r_cold.trace.to_dict())

                    r_warm = await client.chat(
                        [
                            {"role": "system", "content": prefix_doc},
                            {
                                "role": "user",
                                "content": (
                                    f"For billing_core_{nonce[:4]}, return JSON only: "
                                    '{"failover_region": "<str>", "slo_p99_ms": <int>}'
                                ),
                            },
                        ],
                        max_tokens=prof.resolve_max_tokens(1024),
                        stream=True,
                        trace_id=run_trace_id,
                        turn_idx=4,
                        label=f"cache-warm:{model_name}",
                        verification_contract=VerificationContract(
                            expect_json=True,
                            expect_cache_hit=True,
                            min_cache_hit_ratio=0.5,
                        ),
                        **think_kw,
                    )
                    if r_warm.trace is not None:
                        p2, _ = parse_json_safe(r_warm.text)
                        ok2 = (
                            isinstance(p2, dict)
                            and p2.get("failover_region") == "ap-northeast-1"
                            and p2.get("slo_p99_ms") == 42
                        )
                        verify_request_trace(
                            r_warm.trace,
                            response_text=r_warm.text,
                            contract=VerificationContract(
                                expect_json=True,
                                expect_cache_hit=True,
                                min_cache_hit_ratio=0.5,
                                semantic_score=1.0 if ok2 else 0.0,
                                semantic_detail="warm match" if ok2 else f"got={p2!r}",
                            ),
                        )
                        collected.append(r_warm.trace.to_dict())
                except Exception as exc:
                    logger.warning("trace-probe cache-pair(%s) failed: %s", model_name, exc)

            # 4. Streaming tool-call contract probe
            if "tool-stream" in modes:
                try:
                    r_tool = await client.chat(
                        [
                            {
                                "role": "system",
                                "content": "Use the registered tool to look up the requested service SLO.",
                            },
                            {
                                "role": "user",
                                "content": "Check SLO for service 'payments-api' over the last 30 minutes.",
                            },
                        ],
                        tools=_PROBE_TOOL,
                        tool_choice="auto",
                        max_tokens=prof.resolve_max_tokens(1024),
                        stream=True,
                        trace_id=run_trace_id,
                        turn_idx=5,
                        label=f"tool-stream:{model_name}",
                        verification_contract=VerificationContract(
                            allowed_tools=frozenset({"lookup_service_slo"}),
                            expect_tool_call=True,
                        ),
                        **think_kw,
                    )
                    if r_tool.trace is not None:
                        ok_tc = False
                        if r_tool.tool_calls:
                            fn = r_tool.tool_calls[0].get("function") or {}
                            p_args, p_err = parse_json_safe(str(fn.get("arguments") or ""))
                            ok_tc = (
                                fn.get("name") == "lookup_service_slo"
                                and not p_err
                                and isinstance(p_args, dict)
                                and p_args.get("service") == "payments-api"
                                and p_args.get("window_minutes") == 30
                            )
                        verify_request_trace(
                            r_tool.trace,
                            response_text=r_tool.text,
                            tool_calls=r_tool.tool_calls,
                            contract=VerificationContract(
                                allowed_tools=frozenset({"lookup_service_slo"}),
                                expect_tool_call=True,
                                semantic_score=1.0 if ok_tc else 0.0,
                                semantic_detail="exact streamed tool_call"
                                if ok_tc
                                else "tool args mismatch",
                            ),
                        )
                        collected.append(r_tool.trace.to_dict())
                except Exception as exc:
                    logger.warning("trace-probe tool-stream(%s) failed: %s", model_name, exc)

            # 5. Intentional tight-budget cliff probe (exercises L3 BUDGET_EXHAUSTED detection!)
            if "budget-cliff" in modes:
                try:
                    r_cliff = await client.chat(
                        [
                            {
                                "role": "user",
                                "content": (
                                    "Write a comprehensive 10-section technical RFC comparing "
                                    "Raft, Multi-Paxos, Viewstamped Replication, and Zab with "
                                    "step-by-step proofs and pseudocode for every phase."
                                ),
                            }
                        ],
                        max_tokens=96,
                        stream=True,
                        trace_id=run_trace_id,
                        turn_idx=6,
                        label=f"budget-cliff:{model_name}",
                        **think_kw,
                    )
                    if r_cliff.trace is not None:
                        collected.append(r_cliff.trace.to_dict())
                except Exception as exc:
                    logger.warning("trace-probe budget-cliff(%s) failed: %s", model_name, exc)
        finally:
            await client.close()

    # If any request threw an exception and wrote to trace_jsonl, prefer trace_jsonl when non-empty
    # unless we updated semantic_score in-memory (write final enriched traces back cleanly!).
    if trace_jsonl is not None and collected:
        trace_jsonl.parent.mkdir(parents=True, exist_ok=True)
        # Keep any error-only traces already written to jsonl that aren't in collected
        existing = TraceWriter.load_all(trace_jsonl)
        seen_spans = {t["span_id"] for t in collected}
        merged = [e for e in existing if e.get("span_id") not in seen_spans] + collected
        trace_jsonl.write_text(
            "\n".join(json_dumps_line(t) for t in merged) + "\n", encoding="utf-8"
        )
        return merged
    return collected


def json_dumps_line(obj: dict[str, Any]) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False)


__all__ = [
    "run_trace_probe",
    "save_trace_autopsy_report",
]
