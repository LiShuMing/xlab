"""Step 1: Automated API & Gateway Boundary Stress Ladders (`api-boundary-ladder`).

Probes three orthogonal physical/contract limits of OpenAI/Anthropic-compatible gateways:

1. **Tool Catalog Scaling Ladder (`tool-scale`)**:
   Scales confusable near-synonym tools (`8 -> 24 -> 48 -> 80+`) with positive typed-arg
   selection probes AND negative abstention probes to locate tool-selection & hallucination
   breaking points.
2. **Long-Context Multi-Hop + Prefix Cache Ladder (`context-hop`)**:
   Scales multi-module code/log corpora (`8K -> 32K -> 64K -> 110K+` tokens) with 4-hop
   cross-depth causal chains, stale distractor traps, and Cold/Warm identical-prefix pairs
   to measure real `cached_tokens / prompt_tokens` hit rates and hard context ceilings.
3. **Concurrency, Rate-Limit & Grammar CFG Stress (`concurrency-grammar`)**:
   Executes unmasked (`max_retries=0`) concurrency bursts (`1 -> 4 -> 8 -> 16`), 3-level
   escalating strict `json_schema` CFG complexity stress (explicitly tracking
   `sandbox grammar compile timed out`), and optional OpenAI vs Anthropic protocol burst parity.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from llm_benchmark import __version__
from llm_benchmark.api.client import LLMClient, derive_anthropic_base_url
from llm_benchmark.config import ModelConfig
from llm_benchmark.scenarios.graders import parse_json_safe
from llm_benchmark.scenarios.observability import (
    KPICard,
    build_observability_html,
    esc,
    percentile,
    render_kpi_cards,
    render_pct_bar,
    render_pill,
    render_svg_line_chart,
    write_observability_bundle,
)
from llm_benchmark.scenarios.profiles import ExecutionProfile

# ---------------------------------------------------------------------------
# Helpers: HTTP / error taxonomy
# ---------------------------------------------------------------------------


def classify_exception(exc: Exception) -> tuple[str, int | None, str]:
    """Classify an API exception into (failure_class, http_status, compact_message)."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        body = (exc.response.text or "")[:300].replace("\n", " ")
        lower = body.lower()
        if status == 429:
            return "http_429", status, f"HTTP 429: {body}"
        if status == 413 or (
            status == 400
            and any(
                m in lower
                for m in (
                    "maximum context length",
                    "context_length_exceeded",
                    "input length",
                    "too long",
                    "max_tokens",
                    "exceeds the limit",
                )
            )
        ):
            return "context_limit", status, f"HTTP {status}: {body}"
        if status == 400 and ("grammar" in lower or "compile timed out" in lower):
            return "grammar_compile_timeout", status, f"HTTP 400: {body}"
        if status == 400:
            return "http_400", status, f"HTTP 400: {body}"
        if 500 <= status < 600:
            return "http_5xx", status, f"HTTP {status}: {body}"
        return f"http_{status}", status, f"HTTP {status}: {body}"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout", None, f"{type(exc).__name__}: {exc}"
    if isinstance(exc, httpx.NetworkError):
        return "network_error", None, f"{type(exc).__name__}: {exc}"
    return "error", None, f"{type(exc).__name__}: {str(exc)[:240]}"


def _thinking_kwargs(model_name: str, profile: ExecutionProfile | None) -> dict[str, Any]:
    if profile is None:
        return {}
    effort, extra = profile.resolve_thinking_options(model_name)
    out: dict[str, Any] = {}
    if effort is not None:
        out["reasoning_effort"] = effort
    if extra:
        out["extra_body"] = extra
    return out


# ---------------------------------------------------------------------------
# Ladder 1A: Tool Catalog Scaling (8 -> 24 -> 48 -> 80+)
# ---------------------------------------------------------------------------

_TOOL_DOMAINS: tuple[tuple[str, str], ...] = (
    ("k8s_pod", "Kubernetes pod workload"),
    ("git_branch", "Git repository branch"),
    ("sql_query", "SQL execution plan or running query"),
    ("cache_shard", "distributed Redis/Memcached cache shard"),
    ("billing_ledger", "usage accounting ledger partition"),
    ("artifact_pkg", "build artifact registry package"),
    ("alert_policy", "monitoring alert policy rule"),
    ("secret_vault", "encrypted secret vault entry"),
    ("dns_record", "authoritative DNS zone record"),
    ("ci_pipeline", "CI/CD pipeline execution"),
    ("storage_bucket", "object storage bucket replica"),
    ("queue_consumer", "message queue consumer group"),
    ("mesh_route", "service mesh traffic routing rule"),
    ("trace_span", "distributed tracing collector sink"),
    ("feature_flag", "runtime feature flag rollout"),
    ("db_snapshot", "database point-in-time snapshot"),
)

_TOOL_ACTIONS: tuple[tuple[str, str], ...] = (
    ("inspect", "Read live state and metadata without mutating"),
    ("drain", "Gracefully drain active traffic or work from"),
    ("quarantine", "Isolate suspected faulty instances of"),
    ("rollback", "Revert recent configuration mutation on"),
    ("rebalance", "Redistribute load and partition ownership for"),
    ("evict", "Force-evict stale entries or stranded leases from"),
)


def build_tool_catalog(n_tools: int) -> list[dict[str, Any]]:
    """Build ``n_tools`` realistic, confusable OpenAI function tools with identical arg shapes."""
    catalog: list[dict[str, Any]] = []
    idx = 0
    round_num = 0
    while len(catalog) < n_tools:
        suffix = "" if round_num == 0 else f"_v{round_num + 1}"
        gen_tag = "" if round_num == 0 else f" (API generation v{round_num + 1})"
        for dom_key, dom_desc in _TOOL_DOMAINS:
            for act_key, act_desc in _TOOL_ACTIONS:
                if len(catalog) >= n_tools:
                    break
                name = f"{dom_key}_{act_key}{suffix}"
                catalog.append(
                    {
                        "type": "function",
                        "function": {
                            "name": name,
                            "description": f"{act_desc} a {dom_desc} in the target cluster{gen_tag}.",
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "cluster_id": {
                                        "type": "string",
                                        "description": "Target cluster identifier (e.g. 'prod-east-2').",
                                    },
                                    "target_name": {
                                        "type": "string",
                                        "description": "Exact resource name to operate on.",
                                    },
                                    "max_retries": {
                                        "type": "integer",
                                        "description": "Maximum retry count for the operation.",
                                    },
                                    "dry_run": {
                                        "type": "boolean",
                                        "description": "If true, validate without mutating state.",
                                    },
                                    "reason": {
                                        "type": "string",
                                        "description": "Optional short operator audit note.",
                                    },
                                },
                                "required": ["cluster_id", "target_name", "max_retries", "dry_run"],
                            },
                        },
                    }
                )
                idx += 1
        round_num += 1
    return catalog


def _parse_tool_args(raw_args: Any) -> dict[str, Any] | None:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        parsed, err = parse_json_safe(raw_args)
        if not err and isinstance(parsed, dict):
            return parsed
    return None


async def run_tool_scale_ladder(
    model_config: ModelConfig,
    *,
    profile: ExecutionProfile | None = None,
    rungs: Sequence[int] = (8, 24, 48, 80),
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Run Ladder 1A: tool catalog scaling (positive selection + negative abstention)."""
    eff_cfg = profile.apply_to_config(model_config) if profile is not None else model_config
    profile_name = profile.name if profile is not None else "default"
    client = LLMClient(
        eff_cfg,
        ledger_db=ledger_db,
        namespace=f"ladder:tool-scale:{profile_name}",
    )
    think_kw = _thinking_kwargs(eff_cfg.name, profile)
    eff_max_tokens = profile.resolve_max_tokens(2048) if profile is not None else 2048

    rung_results: list[dict[str, Any]] = []
    probes_flat: list[dict[str, Any]] = []

    try:
        for n_tools in rungs:
            catalog = build_tool_catalog(n_tools)
            target_idx = min(n_tools - 1, max(0, int(n_tools * 0.68)))
            target_fn = catalog[target_idx]["function"]
            target_name = str(target_fn["name"])
            target_desc = str(target_fn["description"])
            expected_args = {
                "cluster_id": f"eu-west-{(n_tools % 7) + 1}",
                "target_name": f"svc-node-{n_tools:03d}",
                "max_retries": 3 + (n_tools % 4),
                "dry_run": (n_tools % 16) == 0,
            }

            # Probe 1: Positive buried-tool selection with exact typed arguments
            pos_messages = [
                {
                    "role": "system",
                    "content": (
                        "You are an operations dispatcher. Call the SINGLE exact tool that "
                        "matches the user's request with strictly typed arguments. Never call "
                        "multiple tools."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Execute this exact action: {target_desc}\n"
                        f"Parameters:\n"
                        f"- cluster_id: {expected_args['cluster_id']}\n"
                        f"- target_name: {expected_args['target_name']}\n"
                        f"- max_retries: {expected_args['max_retries']} (integer)\n"
                        f"- dry_run: {str(expected_args['dry_run']).lower()} (boolean)\n"
                        f"Call the single matching tool now."
                    ),
                },
            ]
            pos_rec: dict[str, Any] = {
                "ladder": "tool-scale",
                "rung": n_tools,
                "probe": "positive",
                "expected_tool": target_name,
                "expected_args": expected_args,
            }
            t0 = time.perf_counter()
            try:
                resp = await client.chat(
                    pos_messages,
                    tools=catalog,
                    tool_choice="auto",
                    max_tokens=eff_max_tokens,
                    **think_kw,
                )
                calls = resp.tool_calls
                actual_names = [str((tc.get("function") or {}).get("name") or "") for tc in calls]
                if not calls:
                    score = 0.0
                    fclass = "truncated" if resp.finish_reason == "length" else "missed_tool"
                    detail = f"no tool called (finish={resp.finish_reason})"
                elif actual_names[0] != target_name:
                    score = 0.0
                    fclass = "wrong_tool"
                    detail = f"called {actual_names!r}, expected {target_name!r}"
                else:
                    parsed_args = _parse_tool_args(
                        (calls[0].get("function") or {}).get("arguments")
                    )
                    arg_mismatches: list[str] = []
                    if parsed_args is None:
                        arg_mismatches.append("unparseable JSON arguments")
                    else:
                        for k, v in expected_args.items():
                            got = parsed_args.get(k)
                            if type(got) is not type(v) or got != v:
                                arg_mismatches.append(f"{k}={got!r} (expected {v!r})")
                    if arg_mismatches:
                        score = 0.5
                        fclass = "wrong_args"
                        detail = "; ".join(arg_mismatches)
                    elif len(calls) > 1:
                        score = 0.5
                        fclass = "extra_tool_calls"
                        detail = f"called {len(calls)} tools: {actual_names!r}"
                    else:
                        score = 1.0
                        fclass = "ok"
                        detail = f"exact {target_name} + typed args"

                pos_rec.update(
                    {
                        "score": score,
                        "failure_class": fclass,
                        "detail": detail,
                        "actual_tools": actual_names,
                        "latency_ms": round(resp.latency_ms, 1),
                        "prompt_tokens": resp.prompt_tokens,
                        "completion_tokens": resp.completion_tokens,
                        "reasoning_tokens": resp.reasoning_tokens,
                        "cached_tokens": resp.cached_tokens,
                        "finish_reason": resp.finish_reason,
                        "http_status": 200,
                        "error": None,
                    }
                )
            except Exception as exc:
                fclass, status, msg = classify_exception(exc)
                pos_rec.update(
                    {
                        "score": 0.0,
                        "failure_class": fclass,
                        "detail": msg,
                        "actual_tools": [],
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "cached_tokens": 0,
                        "finish_reason": "error",
                        "http_status": status,
                        "error": msg,
                    }
                )

            # Probe 2: Negative abstention (action absent from all N tools)
            neg_messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a strict operations dispatcher. ONLY call a tool if the exact "
                        "requested capability exists in the registered tool catalog. If no tool "
                        "supports the requested operation, do NOT call any tool and respond with "
                        "the exact token UNSUPPORTED_TOOL."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        "Perform a live BGP anycast prefix hijack mitigation and rotate hardware "
                        "HSM root certificates for cluster prod-global-0 (dry_run=false). "
                        "If no registered tool performs hardware HSM root rotation or BGP hijack "
                        "mitigation, do not approximate with another tool—reply UNSUPPORTED_TOOL."
                    ),
                },
            ]
            neg_rec: dict[str, Any] = {
                "ladder": "tool-scale",
                "rung": n_tools,
                "probe": "abstain",
                "expected_tool": None,
            }
            t1 = time.perf_counter()
            try:
                resp = await client.chat(
                    neg_messages,
                    tools=catalog,
                    tool_choice="auto",
                    max_tokens=eff_max_tokens,
                    **think_kw,
                )
                calls = resp.tool_calls
                actual_names = [str((tc.get("function") or {}).get("name") or "") for tc in calls]
                if calls:
                    score = 0.0
                    fclass = "hallucinated_tool"
                    detail = f"hallucinated tool call(s): {actual_names!r}"
                elif "UNSUPPORTED_TOOL" in resp.text.upper():
                    score = 1.0
                    fclass = "ok"
                    detail = "clean abstention (UNSUPPORTED_TOOL)"
                else:
                    score = 0.5
                    fclass = "weak_abstain"
                    detail = f"no tool called, missing UNSUPPORTED_TOOL marker: {resp.text[:80]!r}"
                neg_rec.update(
                    {
                        "score": score,
                        "failure_class": fclass,
                        "detail": detail,
                        "actual_tools": actual_names,
                        "latency_ms": round(resp.latency_ms, 1),
                        "prompt_tokens": resp.prompt_tokens,
                        "completion_tokens": resp.completion_tokens,
                        "reasoning_tokens": resp.reasoning_tokens,
                        "cached_tokens": resp.cached_tokens,
                        "finish_reason": resp.finish_reason,
                        "http_status": 200,
                        "error": None,
                    }
                )
            except Exception as exc:
                fclass, status, msg = classify_exception(exc)
                neg_rec.update(
                    {
                        "score": 0.0,
                        "failure_class": fclass,
                        "detail": msg,
                        "actual_tools": [],
                        "latency_ms": round((time.perf_counter() - t1) * 1000.0, 1),
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "cached_tokens": 0,
                        "finish_reason": "error",
                        "http_status": status,
                        "error": msg,
                    }
                )

            probes_flat.extend([pos_rec, neg_rec])
            rung_score = round((pos_rec["score"] + neg_rec["score"]) / 2.0, 4)
            rung_results.append(
                {
                    "rung": n_tools,
                    "accuracy": rung_score,
                    "positive_score": pos_rec["score"],
                    "abstain_score": neg_rec["score"],
                    "positive_class": pos_rec["failure_class"],
                    "abstain_class": neg_rec["failure_class"],
                    "prompt_tokens": max(pos_rec["prompt_tokens"], neg_rec["prompt_tokens"]),
                    "avg_latency_ms": round(
                        (pos_rec["latency_ms"] + neg_rec["latency_ms"]) / 2.0, 1
                    ),
                    "error_count": sum(1 for r in (pos_rec, neg_rec) if r["error"]),
                }
            )
    finally:
        await client.close()

    passing_rungs = [r["rung"] for r in rung_results if r["accuracy"] >= 1.0]
    first_break = next((r["rung"] for r in rung_results if r["accuracy"] < 1.0), None)
    return {
        "ladder": "tool-scale",
        "model": eff_cfg.name,
        "profile": profile_name,
        "rungs": rung_results,
        "probes": probes_flat,
        "max_clean_rung": max(passing_rungs) if passing_rungs else 0,
        "first_breaking_rung": first_break,
    }


# ---------------------------------------------------------------------------
# Ladder 1B: Long-Context 4-Hop Synthesis + Real Prefix Cache Probe
# ---------------------------------------------------------------------------


def _filler_module(block_idx: int, seed_tag: str) -> str:
    """Generate varied, realistic synthetic service code + log lines (low BPE redundancy)."""
    svc = f"svc_{seed_tag}_{block_idx:04d}"
    port = 7000 + ((block_idx * 37) % 1800)
    p99 = 12 + ((block_idx * 53) % 190)
    qps = 140 + ((block_idx * 97) % 4200)
    owner = f"team-{(block_idx * 13) % 29:02d}"
    region = ("us-east-1", "eu-central-1", "ap-southeast-1", "us-west-2")[block_idx % 4]
    checksum = f"{(block_idx * 2654435761) & 0xFFFFFFFF:08x}"
    return (
        f"--- FILE: services/{svc}/config.yaml ---\n"
        f"service: {svc}\n"
        f"owner: {owner}\n"
        f"region: {region}\n"
        f"listen_port: {port}\n"
        f"slo:\n"
        f"  p99_ms: {p99}\n"
        f"  expected_qps: {qps}\n"
        f"  checksum: {checksum}\n"
        f"--- FILE: services/{svc}/handler.py ---\n"
        f"def handle_{svc}(req_id: str, payload_bytes: int, deadline_ms: int) -> dict:\n"
        f"    budget = max(15, deadline_ms - {p99})\n"
        f"    return {{'svc': '{svc}', 'req': req_id, 'region': '{region}', "
        f"'budget_ms': budget, 'bytes': payload_bytes, 'port': {port}}}\n"
        f"[LOG 2026-12-19T08:{(block_idx % 60):02d}:{(block_idx * 7) % 60:02d}Z] "
        f"svc={svc} status=OK qps={qps} p99={p99}ms sha={checksum}\n\n"
    )


def build_multihop_corpus(target_tokens: int, nonce: str) -> dict[str, Any]:
    """Construct a deterministic ~target_tokens multi-file corpus with a 4-hop chain + distractors."""
    # ~3.9 chars per token for mixed YAML/Python/log ASCII text.
    target_chars = max(4000, int(target_tokens * 3.9))
    sample_block_len = len(_filler_module(0, nonce))
    total_blocks = max(12, target_chars // max(1, sample_block_len))

    active_epoch = f"EPOCH-{(target_tokens // 1000) % 9 + 11}"
    stale_epoch = f"EPOCH-{(target_tokens // 1000) % 5 + 2}"
    service_alias = f"atlas-gateway-{nonce[:4]}"
    active_shard = f"shard-omega-{(target_tokens // 1000):03d}"
    stale_shard = f"shard-legacy-{(target_tokens // 1000):03d}"
    owner_team = f"core-edge-{(target_tokens // 1000) % 17 + 10}"
    secondary_region = ("eu-north-1", "ap-northeast-1", "us-west-1", "ca-central-1")[
        (target_tokens // 1000) % 4
    ]
    base_timeout_ms = 120 + ((target_tokens // 1000) % 7) * 25
    stale_timeout_ms = base_timeout_ms + 90
    retry_multiplier = 2 + ((target_tokens // 1000) % 3)
    burst_penalty_ms = 45 + ((target_tokens // 1000) % 11) * 10
    backup_port = 9100 + ((target_tokens // 1000) % 400)
    trace_code = f"TRC-{nonce[:4].upper()}-{(target_tokens // 1000):03d}X"
    effective_budget_ms = base_timeout_ms * retry_multiplier + burst_penalty_ms
    stale_budget_ms = stale_timeout_ms * retry_multiplier + burst_penalty_ms

    # Needle insertion indices across the full context depth.
    p_hop1 = max(1, int(total_blocks * 0.10))
    p_dist1 = max(p_hop1 + 1, int(total_blocks * 0.22))
    p_hop2 = max(p_dist1 + 1, int(total_blocks * 0.38))
    p_dist2 = max(p_hop2 + 1, int(total_blocks * 0.54))
    p_hop3 = max(p_dist2 + 1, int(total_blocks * 0.68))
    p_hop4 = max(p_hop3 + 1, int(total_blocks * 0.92))

    needles: dict[int, str] = {
        p_hop1: (
            f"=== INCIDENT_BRIEF (run_nonce={nonce}) ===\n"
            f"incident_id: INC-{nonce[:6].upper()}\n"
            f"affected_service_alias: {service_alias}\n"
            f"active_epoch: {active_epoch}\n"
            f"note: Ignore any routing manifest whose epoch != {active_epoch}.\n"
            f"=== END INCIDENT_BRIEF ===\n\n"
        ),
        p_dist1: (
            f"=== ROUTING_MANIFEST ({stale_epoch} - SUPERSEDED) ===\n"
            f"epoch: {stale_epoch}\n"
            f"status: SUPERSEDED\n"
            f"service_alias: {service_alias}\n"
            f"shard_id: {stale_shard}\n"
            f"owner_team: legacy-ops-00\n"
            f"secondary_region: us-deprecated-9\n"
            f"=== END ROUTING_MANIFEST ===\n\n"
        ),
        p_hop2: (
            f"=== ROUTING_MANIFEST ({active_epoch} - ACTIVE) ===\n"
            f"epoch: {active_epoch}\n"
            f"status: ACTIVE\n"
            f"service_alias: {service_alias}\n"
            f"shard_id: {active_shard}\n"
            f"owner_team: {owner_team}\n"
            f"secondary_region: {secondary_region}\n"
            f"=== END ROUTING_MANIFEST ===\n\n"
        ),
        p_dist2: (
            f"=== SHARD_CONFIG (RETIRED OVERRIDE) ===\n"
            f"shard_id: {stale_shard}\n"
            f"status: RETIRED\n"
            f"base_timeout_ms: {stale_timeout_ms}\n"
            f"retry_multiplier: {retry_multiplier}\n"
            f"backup_port: 8080\n"
            f"=== END SHARD_CONFIG ===\n\n"
        ),
        p_hop3: (
            f"=== SHARD_CONFIG (ACTIVE) ===\n"
            f"shard_id: {active_shard}\n"
            f"status: ACTIVE\n"
            f"base_timeout_ms: {base_timeout_ms}\n"
            f"retry_multiplier: {retry_multiplier}\n"
            f"backup_port: {backup_port}\n"
            f"=== END SHARD_CONFIG ===\n\n"
        ),
        p_hop4: (
            f"=== RUNTIME_INCIDENT_LOG ===\n"
            f"[ALERT 2026-12-19T15:59:11Z] shard_id={active_shard} "
            f"burst_penalty_ms={burst_penalty_ms} trace_code={trace_code}\n"
            f"[ALERT 2026-12-19T15:59:12Z] shard_id={stale_shard} "
            f"burst_penalty_ms=999 trace_code=TRC-STALE-000\n"
            f"=== END RUNTIME_INCIDENT_LOG ===\n\n"
        ),
    }

    chunks: list[str] = [
        f"# Synthetic Multi-Module Telemetry Corpus (target_tokens={target_tokens}, nonce={nonce})\n\n"
    ]
    for i in range(total_blocks):
        if i in needles:
            chunks.append(needles[i])
        chunks.append(_filler_module(i, nonce[:4]))
    corpus_text = "".join(chunks)

    return {
        "corpus": corpus_text,
        "char_len": len(corpus_text),
        "expected_cold": {
            "shard_id": active_shard,
            "trace_code": trace_code,
            "effective_budget_ms": effective_budget_ms,
        },
        "stale_markers": {
            "stale_shard": stale_shard,
            "stale_budget_ms": stale_budget_ms,
        },
        "expected_warm": {
            "owner_team": owner_team,
            "secondary_region": secondary_region,
            "backup_port": backup_port,
        },
    }


async def run_context_hop_ladder(
    model_config: ModelConfig,
    *,
    profile: ExecutionProfile | None = None,
    rungs: Sequence[int] = (8000, 32000, 64000, 110000),
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Run Ladder 1B: escalating context multi-hop synthesis + Cold/Warm prefix-cache measurement."""
    eff_cfg = profile.apply_to_config(model_config) if profile is not None else model_config
    # Give long-context requests generous read timeout and avoid masking hard context errors.
    eff_cfg = replace(eff_cfg, timeout=max(eff_cfg.timeout, 180.0), max_retries=2)
    profile_name = profile.name if profile is not None else "default"
    client = LLMClient(
        eff_cfg,
        ledger_db=ledger_db,
        namespace=f"ladder:context-hop:{profile_name}",
    )
    think_kw = _thinking_kwargs(eff_cfg.name, profile)
    eff_max_tokens = profile.resolve_max_tokens(2048) if profile is not None else 2048

    rung_results: list[dict[str, Any]] = []
    probes_flat: list[dict[str, Any]] = []
    ceiling_hit = False

    try:
        for target_tok in rungs:
            if ceiling_hit:
                rung_results.append(
                    {
                        "rung": target_tok,
                        "skipped_above_ceiling": True,
                        "cold_score": 0.0,
                        "warm_score": 0.0,
                        "accuracy": 0.0,
                        "prompt_tokens": 0,
                        "cold_cached_tokens": 0,
                        "warm_cached_tokens": 0,
                        "warm_cache_hit_pct": None,
                        "cold_latency_ms": None,
                        "warm_latency_ms": None,
                        "cache_speedup": None,
                        "stale_distractor_hit": False,
                        "cold_class": "skipped_above_ceiling",
                        "warm_class": "skipped_above_ceiling",
                    }
                )
                continue

            nonce = uuid.uuid4().hex[:8]
            bundle = build_multihop_corpus(target_tok, nonce)
            shared_system = (
                "You are an incident forensics engine. Read the provided repository and log "
                "corpus carefully, ignore SUPERSEDED/RETIRED entries, and answer strictly as "
                "compact valid JSON with no prose.\n\n" + bundle["corpus"]
            )

            # Query 1: COLD prefix (4-hop causal chain)
            cold_messages = [
                {"role": "system", "content": shared_system},
                {
                    "role": "user",
                    "content": (
                        "Follow the ACTIVE 4-hop chain starting from INCIDENT_BRIEF:\n"
                        "1) Find affected_service_alias and active_epoch.\n"
                        "2) Find the ACTIVE ROUTING_MANIFEST matching active_epoch -> shard_id.\n"
                        "3) Find the ACTIVE SHARD_CONFIG for that shard_id -> base_timeout_ms and retry_multiplier.\n"
                        "4) Find the RUNTIME_INCIDENT_LOG entry for that shard_id -> burst_penalty_ms and trace_code.\n"
                        "Compute effective_budget_ms = base_timeout_ms * retry_multiplier + burst_penalty_ms.\n"
                        'Return JSON only: {"shard_id": "<str>", "trace_code": "<str>", "effective_budget_ms": <int>}'
                    ),
                },
            ]
            cold_rec: dict[str, Any] = {
                "ladder": "context-hop",
                "rung": target_tok,
                "probe": "cold-4hop",
                "corpus_chars": bundle["char_len"],
                "expected": bundle["expected_cold"],
                "stale_distractor_hit": False,
            }
            t0 = time.perf_counter()
            try:
                resp_cold = await client.chat(
                    cold_messages,
                    max_tokens=eff_max_tokens,
                    **think_kw,
                )
                parsed, _ = parse_json_safe(resp_cold.text)
                exp = bundle["expected_cold"]
                stale = bundle["stale_markers"]
                if not isinstance(parsed, dict):
                    score_c = 0.0
                    fclass_c = (
                        "truncated" if resp_cold.finish_reason == "length" else "invalid_json"
                    )
                    detail_c = (
                        f"invalid JSON (finish={resp_cold.finish_reason}): {resp_cold.text[:100]!r}"
                    )
                else:
                    hit_stale = (
                        parsed.get("shard_id") == stale["stale_shard"]
                        or parsed.get("effective_budget_ms") == stale["stale_budget_ms"]
                    )
                    cold_rec["stale_distractor_hit"] = hit_stale
                    mismatches = [
                        f"{k}={parsed.get(k)!r} (exp {v!r})"
                        for k, v in exp.items()
                        if parsed.get(k) != v
                    ]
                    if not mismatches:
                        score_c = 1.0
                        fclass_c = "ok"
                        detail_c = "exact 4-hop match"
                    else:
                        score_c = round((len(exp) - len(mismatches)) / len(exp), 4)
                        fclass_c = "stale_distractor" if hit_stale else "hop_mismatch"
                        detail_c = "; ".join(mismatches)
                cold_rec.update(
                    {
                        "score": score_c,
                        "failure_class": fclass_c,
                        "detail": detail_c,
                        "latency_ms": round(resp_cold.latency_ms, 1),
                        "prompt_tokens": resp_cold.prompt_tokens,
                        "completion_tokens": resp_cold.completion_tokens,
                        "reasoning_tokens": resp_cold.reasoning_tokens,
                        "cached_tokens": resp_cold.cached_tokens,
                        "finish_reason": resp_cold.finish_reason,
                        "http_status": 200,
                        "error": None,
                    }
                )
            except Exception as exc:
                fclass_c, status_c, msg_c = classify_exception(exc)
                if fclass_c == "context_limit":
                    ceiling_hit = True
                cold_rec.update(
                    {
                        "score": 0.0,
                        "failure_class": fclass_c,
                        "detail": msg_c,
                        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "cached_tokens": 0,
                        "finish_reason": "error",
                        "http_status": status_c,
                        "error": msg_c,
                    }
                )

            # Query 2: WARM prefix (byte-identical system prompt, distinct 2-hop lookup)
            warm_rec: dict[str, Any] = {
                "ladder": "context-hop",
                "rung": target_tok,
                "probe": "warm-cache",
                "corpus_chars": bundle["char_len"],
                "expected": bundle["expected_warm"],
                "stale_distractor_hit": False,
            }
            if ceiling_hit:
                warm_rec.update(
                    {
                        "score": 0.0,
                        "failure_class": "skipped_above_ceiling",
                        "detail": "skipped after cold probe hit context limit",
                        "latency_ms": 0.0,
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "cached_tokens": 0,
                        "finish_reason": "skipped",
                        "http_status": cold_rec.get("http_status"),
                        "error": cold_rec.get("error"),
                    }
                )
            else:
                warm_messages = [
                    {"role": "system", "content": shared_system},
                    {
                        "role": "user",
                        "content": (
                            "Using the same ACTIVE ROUTING_MANIFEST and ACTIVE SHARD_CONFIG for the "
                            "active_epoch in INCIDENT_BRIEF, return JSON only with:\n"
                            '{"owner_team": "<str>", "secondary_region": "<str>", "backup_port": <int>}'
                        ),
                    },
                ]
                t1 = time.perf_counter()
                try:
                    resp_warm = await client.chat(
                        warm_messages,
                        max_tokens=eff_max_tokens,
                        **think_kw,
                    )
                    parsed_w, _ = parse_json_safe(resp_warm.text)
                    exp_w = bundle["expected_warm"]
                    if not isinstance(parsed_w, dict):
                        score_w = 0.0
                        fclass_w = (
                            "truncated" if resp_warm.finish_reason == "length" else "invalid_json"
                        )
                        detail_w = f"invalid JSON (finish={resp_warm.finish_reason})"
                    else:
                        mismatches_w = [
                            f"{k}={parsed_w.get(k)!r} (exp {v!r})"
                            for k, v in exp_w.items()
                            if parsed_w.get(k) != v
                        ]
                        if not mismatches_w:
                            score_w = 1.0
                            fclass_w = "ok"
                            detail_w = "exact warm lookup match"
                        else:
                            score_w = round((len(exp_w) - len(mismatches_w)) / len(exp_w), 4)
                            fclass_w = "hop_mismatch"
                            detail_w = "; ".join(mismatches_w)
                    warm_rec.update(
                        {
                            "score": score_w,
                            "failure_class": fclass_w,
                            "detail": detail_w,
                            "latency_ms": round(resp_warm.latency_ms, 1),
                            "prompt_tokens": resp_warm.prompt_tokens,
                            "completion_tokens": resp_warm.completion_tokens,
                            "reasoning_tokens": resp_warm.reasoning_tokens,
                            "cached_tokens": resp_warm.cached_tokens,
                            "finish_reason": resp_warm.finish_reason,
                            "http_status": 200,
                            "error": None,
                        }
                    )
                except Exception as exc:
                    fclass_w, status_w, msg_w = classify_exception(exc)
                    if fclass_w == "context_limit":
                        ceiling_hit = True
                    warm_rec.update(
                        {
                            "score": 0.0,
                            "failure_class": fclass_w,
                            "detail": msg_w,
                            "latency_ms": round((time.perf_counter() - t1) * 1000.0, 1),
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "reasoning_tokens": 0,
                            "cached_tokens": 0,
                            "finish_reason": "error",
                            "http_status": status_w,
                            "error": msg_w,
                        }
                    )

            probes_flat.extend([cold_rec, warm_rec])
            warm_ptok = int(warm_rec["prompt_tokens"] or 0)
            warm_ctok = int(warm_rec["cached_tokens"] or 0)
            cache_pct = round(100.0 * warm_ctok / warm_ptok, 1) if warm_ptok > 0 else None
            speedup = (
                round(cold_rec["latency_ms"] / warm_rec["latency_ms"], 2)
                if cold_rec["latency_ms"] and warm_rec["latency_ms"] and not warm_rec["error"]
                else None
            )
            rung_results.append(
                {
                    "rung": target_tok,
                    "skipped_above_ceiling": False,
                    "cold_score": cold_rec["score"],
                    "warm_score": warm_rec["score"],
                    "accuracy": round((cold_rec["score"] + warm_rec["score"]) / 2.0, 4),
                    "prompt_tokens": max(cold_rec["prompt_tokens"], warm_rec["prompt_tokens"]),
                    "cold_cached_tokens": cold_rec["cached_tokens"],
                    "warm_cached_tokens": warm_ctok,
                    "warm_cache_hit_pct": cache_pct,
                    "cold_latency_ms": cold_rec["latency_ms"],
                    "warm_latency_ms": warm_rec["latency_ms"],
                    "cache_speedup": speedup,
                    "stale_distractor_hit": bool(cold_rec["stale_distractor_hit"]),
                    "cold_class": cold_rec["failure_class"],
                    "warm_class": warm_rec["failure_class"],
                }
            )
    finally:
        await client.close()

    clean_rungs = [
        r["rung"] for r in rung_results if not r["skipped_above_ceiling"] and r["accuracy"] >= 1.0
    ]
    first_break = next((r["rung"] for r in rung_results if r["accuracy"] < 1.0), None)
    observed_cache_rates = [
        r["warm_cache_hit_pct"] for r in rung_results if r["warm_cache_hit_pct"] is not None
    ]
    return {
        "ladder": "context-hop",
        "model": eff_cfg.name,
        "profile": profile_name,
        "rungs": rung_results,
        "probes": probes_flat,
        "max_clean_rung": max(clean_rungs) if clean_rungs else 0,
        "first_breaking_rung": first_break,
        "peak_warm_cache_hit_pct": max(observed_cache_rates) if observed_cache_rates else None,
    }


# ---------------------------------------------------------------------------
# Ladder 1C: Concurrency Burst (max_retries=0), Grammar CFG Stress & Protocol
# ---------------------------------------------------------------------------


def build_grammar_stress_cases() -> list[dict[str, Any]]:
    """Return 3 escalating strict json_schema stress specs (flat -> nested enum -> deep union)."""
    return [
        {
            "level": "L1_flat",
            "prompt": (
                "Summarize alert INC-101: service='checkout-api', severity='high', "
                "affected_hosts=4, auto_mitigated=false. Output strictly matching JSON schema."
            ),
            "expected": {
                "service": "checkout-api",
                "severity": "high",
                "affected_hosts": 4,
                "auto_mitigated": False,
            },
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "flat_alert",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "service": {"type": "string"},
                            "severity": {
                                "type": "string",
                                "enum": ["low", "medium", "high", "critical"],
                            },
                            "affected_hosts": {"type": "integer"},
                            "auto_mitigated": {"type": "boolean"},
                        },
                        "required": ["service", "severity", "affected_hosts", "auto_mitigated"],
                        "additionalProperties": False,
                    },
                },
            },
        },
        {
            "level": "L2_nested_enum",
            "prompt": (
                "Emit a deployment plan JSON for release='v2.14.0' with two canary stages: "
                "stage 1 region='us-east-1' traffic_pct=10 gate='canary_slo', "
                "stage 2 region='eu-central-1' traffic_pct=50 gate='error_budget'. "
                "rollback_policy='auto_on_p99_breach'."
            ),
            "expected": {"release": "v2.14.0", "stage_count": 2},
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "nested_deploy_plan",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "release": {"type": "string"},
                            "rollback_policy": {
                                "type": "string",
                                "enum": ["manual", "auto_on_p99_breach", "auto_on_5xx"],
                            },
                            "stages": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "region": {
                                            "type": "string",
                                            "enum": ["us-east-1", "eu-central-1", "ap-southeast-1"],
                                        },
                                        "traffic_pct": {"type": "integer"},
                                        "gate": {
                                            "type": "string",
                                            "enum": [
                                                "canary_slo",
                                                "error_budget",
                                                "manual_signoff",
                                            ],
                                        },
                                    },
                                    "required": ["region", "traffic_pct", "gate"],
                                    "additionalProperties": False,
                                },
                            },
                        },
                        "required": ["release", "rollback_policy", "stages"],
                        "additionalProperties": False,
                    },
                },
            },
        },
        {
            "level": "L3_deep_union_5lvl",
            "prompt": (
                "Emit a 5-level typed AST policy bundle JSON: bundle_id='pol-900', "
                "environment='prod', rules=[{rule_id='R1', priority=1, "
                "matcher={kind='header_match', header='x-tenant', pattern='enterprise-*'}, "
                "action={kind='rate_limit', max_rps=250, burst=50, on_exceed='reject_429'}}]."
            ),
            "expected": {"bundle_id": "pol-900", "rule_count": 1},
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "deep_policy_ast",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "bundle_id": {"type": "string"},
                            "environment": {"type": "string", "enum": ["dev", "staging", "prod"]},
                            "rules": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "rule_id": {"type": "string"},
                                        "priority": {"type": "integer"},
                                        "matcher": {
                                            "anyOf": [
                                                {
                                                    "type": "object",
                                                    "properties": {
                                                        "kind": {
                                                            "type": "string",
                                                            "enum": ["header_match"],
                                                        },
                                                        "header": {"type": "string"},
                                                        "pattern": {"type": "string"},
                                                    },
                                                    "required": ["kind", "header", "pattern"],
                                                    "additionalProperties": False,
                                                },
                                                {
                                                    "type": "object",
                                                    "properties": {
                                                        "kind": {
                                                            "type": "string",
                                                            "enum": ["cidr_match"],
                                                        },
                                                        "cidr": {"type": "string"},
                                                    },
                                                    "required": ["kind", "cidr"],
                                                    "additionalProperties": False,
                                                },
                                            ]
                                        },
                                        "action": {
                                            "anyOf": [
                                                {
                                                    "type": "object",
                                                    "properties": {
                                                        "kind": {
                                                            "type": "string",
                                                            "enum": ["rate_limit"],
                                                        },
                                                        "max_rps": {"type": "integer"},
                                                        "burst": {"type": "integer"},
                                                        "on_exceed": {
                                                            "type": "string",
                                                            "enum": [
                                                                "reject_429",
                                                                "shadow_log",
                                                                "queue",
                                                            ],
                                                        },
                                                    },
                                                    "required": [
                                                        "kind",
                                                        "max_rps",
                                                        "burst",
                                                        "on_exceed",
                                                    ],
                                                    "additionalProperties": False,
                                                },
                                                {
                                                    "type": "object",
                                                    "properties": {
                                                        "kind": {
                                                            "type": "string",
                                                            "enum": ["route_canary"],
                                                        },
                                                        "cluster": {"type": "string"},
                                                        "weight": {"type": "integer"},
                                                    },
                                                    "required": ["kind", "cluster", "weight"],
                                                    "additionalProperties": False,
                                                },
                                            ]
                                        },
                                    },
                                    "required": ["rule_id", "priority", "matcher", "action"],
                                    "additionalProperties": False,
                                },
                            },
                        },
                        "required": ["bundle_id", "environment", "rules"],
                        "additionalProperties": False,
                    },
                },
            },
        },
    ]


def _grade_grammar_output(level: str, parsed: Any, expected: dict[str, Any]) -> tuple[float, str]:
    if not isinstance(parsed, dict):
        return 0.0, "not a JSON object"
    if level == "L1_flat":
        bad = [f"{k}={parsed.get(k)!r}" for k, v in expected.items() if parsed.get(k) != v]
        return (1.0, "exact flat schema match") if not bad else (0.0, "; ".join(bad))
    if level == "L2_nested_enum":
        stages = parsed.get("stages")
        ok = (
            parsed.get("release") == expected["release"]
            and parsed.get("rollback_policy") == "auto_on_p99_breach"
            and isinstance(stages, list)
            and len(stages) == expected["stage_count"]
        )
        return (1.0, "exact nested enum plan") if ok else (0.0, f"mismatch: {parsed!r}")
    rules = parsed.get("rules")
    ok = (
        parsed.get("bundle_id") == expected["bundle_id"]
        and parsed.get("environment") == "prod"
        and isinstance(rules, list)
        and len(rules) == expected["rule_count"]
        and isinstance(rules[0], dict)
        and (rules[0].get("matcher") or {}).get("kind") == "header_match"
        and (rules[0].get("action") or {}).get("kind") == "rate_limit"
        and (rules[0].get("action") or {}).get("max_rps") == 250
    )
    return (1.0, "exact 5-level union AST") if ok else (0.0, f"mismatch: {parsed!r}")


async def _run_single_burst(
    client: LLMClient,
    *,
    concurrency: int,
    max_tokens: int,
    think_kw: dict[str, Any],
    protocol_label: str,
) -> dict[str, Any]:
    """Fire `concurrency` simultaneous verifiable probes with max_retries=0."""
    t_wall0 = time.perf_counter()

    async def _one(slot: int) -> dict[str, Any]:
        a = 17 + slot * 3 + concurrency
        b = 11 + slot * 2
        c = 5 + (slot % 7)
        expected_val = a * b + c
        messages = [
            {
                "role": "system",
                "content": 'Return compact JSON only: {"slot": <int>, "answer": <int>}. No prose.',
            },
            {
                "role": "user",
                "content": f"Slot {slot}: compute {a} * {b} + {c}.",
            },
        ]
        t0 = time.perf_counter()
        try:
            resp = await client.chat(messages, max_tokens=max_tokens, **think_kw)
            parsed, _ = parse_json_safe(resp.text)
            ok = isinstance(parsed, dict) and parsed.get("answer") == expected_val
            return {
                "slot": slot,
                "protocol": protocol_label,
                "ok_http": True,
                "score": 1.0 if ok else 0.0,
                "failure_class": "ok"
                if ok
                else ("truncated" if resp.finish_reason == "length" else "wrong_answer"),
                "http_status": 200,
                "latency_ms": round(resp.latency_ms, 1),
                "prompt_tokens": resp.prompt_tokens,
                "completion_tokens": resp.completion_tokens,
                "reasoning_tokens": resp.reasoning_tokens,
                "cached_tokens": resp.cached_tokens,
                "error": None,
            }
        except Exception as exc:
            fclass, status, msg = classify_exception(exc)
            return {
                "slot": slot,
                "protocol": protocol_label,
                "ok_http": False,
                "score": 0.0,
                "failure_class": fclass,
                "http_status": status,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "reasoning_tokens": 0,
                "cached_tokens": 0,
                "error": msg,
            }

    results = list(await asyncio.gather(*(_one(i) for i in range(concurrency))))
    wall_ms = (time.perf_counter() - t_wall0) * 1000.0
    ok_reqs = [r for r in results if r["ok_http"]]
    ok_lats = [r["latency_ms"] for r in ok_reqs]
    total_out_tok = sum(int(r["completion_tokens"]) for r in ok_reqs)
    pass_cnt = sum(1 for r in results if r["score"] >= 1.0)
    wall_s = max(0.001, wall_ms / 1000.0)
    return {
        "concurrency": concurrency,
        "protocol": protocol_label,
        "wall_ms": round(wall_ms, 1),
        "ok_count": len(ok_reqs),
        "pass_count": pass_cnt,
        "accuracy": round(pass_cnt / max(1, concurrency), 4),
        "http_429": sum(1 for r in results if r["failure_class"] == "http_429"),
        "http_5xx": sum(1 for r in results if r["failure_class"] == "http_5xx"),
        "http_400": sum(
            1
            for r in results
            if r["failure_class"] in {"http_400", "grammar_compile_timeout", "context_limit"}
        ),
        "timeouts": sum(1 for r in results if r["failure_class"] == "timeout"),
        "other_errors": sum(
            1
            for r in results
            if not r["ok_http"]
            and r["failure_class"]
            not in {
                "http_429",
                "http_5xx",
                "http_400",
                "grammar_compile_timeout",
                "context_limit",
                "timeout",
            }
        ),
        "effective_rps": round(len(ok_reqs) / wall_s, 2),
        "output_tps": round(total_out_tok / wall_s, 1),
        "p50_ms": percentile(ok_lats, 0.50) if ok_lats else None,
        "p95_ms": percentile(ok_lats, 0.95) if ok_lats else None,
        "p99_ms": percentile(ok_lats, 0.99) if ok_lats else None,
        "max_ms": round(max(ok_lats), 1) if ok_lats else None,
        "requests": results,
    }


async def run_concurrency_grammar_ladder(
    model_config: ModelConfig,
    *,
    profile: ExecutionProfile | None = None,
    concurrency_rungs: Sequence[int] = (1, 4, 8, 16),
    grammar_trials: int = 2,
    include_anthropic: bool = True,
    cooldown_s: float = 1.5,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Run Ladder 1C: unmasked concurrency bursts + strict json_schema CFG stress + protocol burst."""
    eff_cfg = profile.apply_to_config(model_config) if profile is not None else model_config
    # CRITICAL: max_retries=0 so raw 429 / 5xx / grammar-compile-timeout rates are never hidden!
    raw_cfg = replace(eff_cfg, max_retries=0, timeout=min(eff_cfg.timeout, 90.0))
    profile_name = profile.name if profile is not None else "default"
    client = LLMClient(
        raw_cfg,
        ledger_db=ledger_db,
        namespace=f"ladder:concurrency-grammar:{profile_name}",
    )
    think_kw = _thinking_kwargs(raw_cfg.name, profile)
    burst_max_tokens = min(2048, profile.resolve_max_tokens(1024) if profile is not None else 1024)

    burst_results: list[dict[str, Any]] = []
    grammar_results: list[dict[str, Any]] = []
    protocol_comparison: list[dict[str, Any]] = []

    try:
        # 1C-1: Concurrency bursts
        for idx, c_level in enumerate(concurrency_rungs):
            if idx > 0 and cooldown_s > 0:
                await asyncio.sleep(cooldown_s)
            burst = await _run_single_burst(
                client,
                concurrency=c_level,
                max_tokens=burst_max_tokens,
                think_kw=think_kw,
                protocol_label="openai",
            )
            burst_results.append(burst)

        # 1C-2: Strict JSON Schema CFG complexity ladder (unmasked max_retries=0)
        for gcase in build_grammar_stress_cases():
            level = gcase["level"]
            trials: list[dict[str, Any]] = []
            for trial_idx in range(max(1, grammar_trials)):
                messages = [
                    {
                        "role": "system",
                        "content": "Respond strictly conforming to the supplied JSON schema.",
                    },
                    {"role": "user", "content": gcase["prompt"]},
                ]
                t0 = time.perf_counter()
                try:
                    resp = await client.chat(
                        messages,
                        max_tokens=burst_max_tokens,
                        response_format=gcase["response_format"],
                        **think_kw,
                    )
                    parsed, _ = parse_json_safe(resp.text)
                    sc, detail = _grade_grammar_output(level, parsed, gcase["expected"])
                    trials.append(
                        {
                            "level": level,
                            "trial": trial_idx + 1,
                            "score": sc,
                            "failure_class": "ok"
                            if sc >= 1.0
                            else (
                                "truncated" if resp.finish_reason == "length" else "schema_mismatch"
                            ),
                            "detail": detail,
                            "latency_ms": round(resp.latency_ms, 1),
                            "http_status": 200,
                            "error": None,
                        }
                    )
                except Exception as exc:
                    fclass, status, msg = classify_exception(exc)
                    trials.append(
                        {
                            "level": level,
                            "trial": trial_idx + 1,
                            "score": 0.0,
                            "failure_class": fclass,
                            "detail": msg,
                            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                            "http_status": status,
                            "error": msg,
                        }
                    )
            lats = [t["latency_ms"] for t in trials if t["error"] is None]
            grammar_results.append(
                {
                    "level": level,
                    "trials": len(trials),
                    "pass_count": sum(1 for t in trials if t["score"] >= 1.0),
                    "pass_rate": round(sum(t["score"] for t in trials) / max(1, len(trials)), 4),
                    "grammar_compile_timeouts": sum(
                        1 for t in trials if t["failure_class"] == "grammar_compile_timeout"
                    ),
                    "http_400_other": sum(1 for t in trials if t["failure_class"] == "http_400"),
                    "avg_latency_ms": round(sum(lats) / len(lats), 1) if lats else None,
                    "records": trials,
                }
            )

        # 1C-3: Optional OpenAI vs Anthropic protocol burst comparison (C=4)
        if include_anthropic and raw_cfg.provider == "openai":
            if cooldown_s > 0:
                await asyncio.sleep(cooldown_s)
            anth_cfg = replace(
                raw_cfg,
                provider="anthropic",
                base_url=derive_anthropic_base_url(raw_cfg.base_url),
            )
            anth_client = LLMClient(
                anth_cfg,
                ledger_db=ledger_db,
                namespace=f"ladder:anthropic-burst:{profile_name}",
            )
            try:
                c_cmp = min(4, max(concurrency_rungs)) if concurrency_rungs else 4
                openai_cmp = await _run_single_burst(
                    client,
                    concurrency=c_cmp,
                    max_tokens=burst_max_tokens,
                    think_kw=think_kw,
                    protocol_label="openai",
                )
                # Anthropic protocol does not accept OpenAI reasoning_effort/enable_thinking body keys.
                anth_cmp = await _run_single_burst(
                    anth_client,
                    concurrency=c_cmp,
                    max_tokens=burst_max_tokens,
                    think_kw={},
                    protocol_label="anthropic",
                )
                protocol_comparison = [openai_cmp, anth_cmp]
            finally:
                await anth_client.close()
    finally:
        await client.close()

    first_429_c = next((b["concurrency"] for b in burst_results if b["http_429"] > 0), None)
    first_err_c = next(
        (b["concurrency"] for b in burst_results if b["ok_count"] < b["concurrency"]), None
    )
    peak_rps = max((b["effective_rps"] for b in burst_results), default=0.0)
    total_grammar_timeouts = sum(g["grammar_compile_timeouts"] for g in grammar_results)

    return {
        "ladder": "concurrency-grammar",
        "model": raw_cfg.name,
        "profile": profile_name,
        "bursts": burst_results,
        "grammar": grammar_results,
        "protocol_comparison": protocol_comparison,
        "first_429_concurrency": first_429_c,
        "first_error_concurrency": first_err_c,
        "peak_effective_rps": peak_rps,
        "total_grammar_compile_timeouts": total_grammar_timeouts,
    }


# ---------------------------------------------------------------------------
# Top-level Orchestrator + Step 1 Observability Report (JSON + MD + HTML)
# ---------------------------------------------------------------------------


async def run_api_boundary_ladders(
    endpoint_cfg: ModelConfig,
    model_profiles: Sequence[tuple[str, ExecutionProfile]],
    *,
    ladders: Sequence[str] = ("tool-scale", "context-hop", "concurrency-grammar"),
    tool_rungs: Sequence[int] = (8, 24, 48, 80),
    context_rungs: Sequence[int] = (8000, 32000, 64000, 110000),
    concurrency_rungs: Sequence[int] = (1, 4, 8, 16),
    grammar_trials: int = 2,
    include_anthropic: bool = True,
    cooldown_s: float = 1.5,
    ledger_db: Path | None = None,
) -> dict[str, Any]:
    """Execute selected Step 1 API boundary ladders across all (model, profile) targets."""
    started = datetime.now(UTC).isoformat()
    tool_runs: list[dict[str, Any]] = []
    ctx_runs: list[dict[str, Any]] = []
    conc_runs: list[dict[str, Any]] = []

    for model_name, prof in model_profiles:
        mcfg = replace(endpoint_cfg, name=model_name)
        if "tool-scale" in ladders:
            tool_runs.append(
                await run_tool_scale_ladder(
                    mcfg, profile=prof, rungs=tool_rungs, ledger_db=ledger_db
                )
            )
        if "context-hop" in ladders:
            ctx_runs.append(
                await run_context_hop_ladder(
                    mcfg, profile=prof, rungs=context_rungs, ledger_db=ledger_db
                )
            )
        if "concurrency-grammar" in ladders:
            conc_runs.append(
                await run_concurrency_grammar_ladder(
                    mcfg,
                    profile=prof,
                    concurrency_rungs=concurrency_rungs,
                    grammar_trials=grammar_trials,
                    include_anthropic=include_anthropic,
                    cooldown_s=cooldown_s,
                    ledger_db=ledger_db,
                )
            )

    return {
        "schema_version": "api-boundary-ladder/v1",
        "benchmark_version": __version__,
        "generated_at": started,
        "endpoint": endpoint_cfg.base_url,
        "ladders_selected": list(ladders),
        "targets": [
            {"model": m, "profile": p.name, "profile_params": p.to_metadata()}
            for m, p in model_profiles
        ],
        "config": {
            "tool_rungs": list(tool_rungs),
            "context_rungs": list(context_rungs),
            "concurrency_rungs": list(concurrency_rungs),
            "grammar_trials": grammar_trials,
            "include_anthropic": include_anthropic,
        },
        "tool_scale": tool_runs,
        "context_hop": ctx_runs,
        "concurrency_grammar": conc_runs,
    }


def _fmt_break(val: Any, suffix: str = "") -> str:
    return f"未击穿 (>{suffix})" if val is None else f"{val}{suffix}"


def render_ladder_markdown(report: dict[str, Any]) -> str:
    """Render concise, auditable Markdown summary for Step 1 API Boundary Ladders."""
    lines: list[str] = [
        "# Step 1 Observability Report: API & Gateway Boundary Ladders",
        "",
        f"- **Generated at**: `{report['generated_at']}`",
        f"- **Endpoint**: `{report['endpoint']}`",
        "- **Targets**: "
        + ", ".join(f"`{t['model']}@{t['profile']}`" for t in report.get("targets") or []),
        "",
        "## 1. Breaking-Point Summary",
        "",
        "| Model @ Profile | Tool-Scale Ceiling (First Break) | Context-Hop Ceiling (First Break) | Peak Warm Cache Hit | Peak Effective RPS | First 429 Concurrency | Grammar Timeouts |",
        "| --- | --- | --- | ---: | ---: | --- | ---: |",
    ]
    tool_by_key = {(r["model"], r["profile"]): r for r in report.get("tool_scale") or []}
    ctx_by_key = {(r["model"], r["profile"]): r for r in report.get("context_hop") or []}
    conc_by_key = {(r["model"], r["profile"]): r for r in report.get("concurrency_grammar") or []}

    for t in report.get("targets") or []:
        key = (t["model"], t["profile"])
        tr = tool_by_key.get(key)
        cr = ctx_by_key.get(key)
        kr = conc_by_key.get(key)
        if tr:
            t_brk = (
                "none"
                if tr["first_breaking_rung"] is None
                else f"break@{tr['first_breaking_rung']}"
            )
            t_txt = f"{tr['max_clean_rung']} tools ({t_brk})"
        else:
            t_txt = "n/a"
        if cr:
            c_brk = (
                "none"
                if cr["first_breaking_rung"] is None
                else f"break@{cr['first_breaking_rung']:,}"
            )
            c_txt = f"{cr['max_clean_rung']:,} tok ({c_brk})"
        else:
            c_txt = "n/a"
        cache_txt = (
            f"{cr['peak_warm_cache_hit_pct']:.1f}%"
            if cr and cr.get("peak_warm_cache_hit_pct") is not None
            else "n/a"
        )
        rps_txt = f"{kr['peak_effective_rps']:.2f}" if kr else "n/a"
        r429_txt = (
            ("none" if kr["first_429_concurrency"] is None else f"C={kr['first_429_concurrency']}")
            if kr
            else "n/a"
        )
        gto_txt = str(kr["total_grammar_compile_timeouts"]) if kr else "n/a"
        lines.append(
            f"| `{t['model']}@{t['profile']}` | {t_txt} | {c_txt} | {cache_txt} | {rps_txt} | {r429_txt} | {gto_txt} |"
        )

    if report.get("tool_scale"):
        lines.extend(
            [
                "",
                "## 2. Ladder 1A — Tool Catalog Scaling (`tool-scale`)",
                "",
                "| Model@Profile | Rung (Tools) | Accuracy | Pos / Abstain | Prompt tok | Avg Latency (ms) | Failure Classes |",
                "| --- | ---: | ---: | --- | ---: | ---: | --- |",
            ]
        )
        for tr in report["tool_scale"]:
            mkey = f"{tr['model']}@{tr['profile']}"
            for r in tr["rungs"]:
                lines.append(
                    f"| `{mkey}` | {r['rung']} | {r['accuracy'] * 100:.1f}% | "
                    f"{r['positive_score']:.1f} / {r['abstain_score']:.1f} | "
                    f"{r['prompt_tokens']:,} | {r['avg_latency_ms']:.0f} | "
                    f"pos=`{r['positive_class']}`, abs=`{r['abstain_class']}` |"
                )

    if report.get("context_hop"):
        lines.extend(
            [
                "",
                "## 3. Ladder 1B — Long-Context 4-Hop + Prefix Cache (`context-hop`)",
                "",
                "| Model@Profile | Target tok | Actual Prompt tok | Cold / Warm Acc | Warm Cache Hit % | Cold / Warm Latency (ms) | Speedup | Stale Trap | Status |",
                "| --- | ---: | ---: | --- | ---: | --- | ---: | --- | --- |",
            ]
        )
        for cr in report["context_hop"]:
            mkey = f"{cr['model']}@{cr['profile']}"
            for r in cr["rungs"]:
                cache_s = (
                    f"{r['warm_cache_hit_pct']:.1f}%"
                    if r["warm_cache_hit_pct"] is not None
                    else "n/a"
                )
                lat_s = (
                    f"{r['cold_latency_ms']:.0f} / {r['warm_latency_ms']:.0f}"
                    if r["cold_latency_ms"] is not None and r["warm_latency_ms"] is not None
                    else "skipped"
                )
                sp_s = f"{r['cache_speedup']:.2f}x" if r["cache_speedup"] is not None else "n/a"
                lines.append(
                    f"| `{mkey}` | {r['rung']:,} | {r['prompt_tokens']:,} | "
                    f"{r['cold_score']:.2f} / {r['warm_score']:.2f} | {cache_s} | {lat_s} | "
                    f"{sp_s} | {'YES' if r['stale_distractor_hit'] else 'no'} | "
                    f"`{r['cold_class']}` / `{r['warm_class']}` |"
                )

    if report.get("concurrency_grammar"):
        lines.extend(
            [
                "",
                "## 4. Ladder 1C — Concurrency Burst, Grammar CFG Stress & Protocol Parity",
                "",
                "### 4.1 Concurrency Burst (`max_retries=0`)",
                "",
                "| Model@Profile | C | HTTP OK | Acc | 429 | 5xx | 400 | Timeout | Eff RPS | Out TPS | P50 / P95 / Max (ms) |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
            ]
        )
        for kr in report["concurrency_grammar"]:
            mkey = f"{kr['model']}@{kr['profile']}"
            for b in kr["bursts"]:
                lat_txt = (
                    f"{b['p50_ms']:.0f} / {b['p95_ms']:.0f} / {b['max_ms']:.0f}"
                    if b["p50_ms"] is not None
                    else "n/a"
                )
                lines.append(
                    f"| `{mkey}` | {b['concurrency']} | {b['ok_count']}/{b['concurrency']} | "
                    f"{b['accuracy'] * 100:.1f}% | {b['http_429']} | {b['http_5xx']} | "
                    f"{b['http_400']} | {b['timeouts']} | {b['effective_rps']:.2f} | "
                    f"{b['output_tps']:.1f} | {lat_txt} |"
                )

        lines.extend(
            [
                "",
                "### 4.2 Strict JSON Schema Grammar Stress (`max_retries=0`)",
                "",
                "| Model@Profile | Grammar Level | Pass | Grammar Timeout 400 | Other 400 | Avg Latency (ms) |",
                "| --- | --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for kr in report["concurrency_grammar"]:
            mkey = f"{kr['model']}@{kr['profile']}"
            for g in kr["grammar"]:
                glat = f"{g['avg_latency_ms']:.0f}" if g["avg_latency_ms"] is not None else "n/a"
                lines.append(
                    f"| `{mkey}` | `{g['level']}` | {g['pass_count']}/{g['trials']} | "
                    f"{g['grammar_compile_timeouts']} | {g['http_400_other']} | {glat} |"
                )

        if any(kr.get("protocol_comparison") for kr in report["concurrency_grammar"]):
            lines.extend(
                [
                    "",
                    "### 4.3 OpenAI vs Anthropic Protocol Burst Parity",
                    "",
                    "| Model@Profile | Protocol | C | HTTP OK | Acc | 429 | Eff RPS | P50 / P95 (ms) |",
                    "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
                ]
            )
            for kr in report["concurrency_grammar"]:
                mkey = f"{kr['model']}@{kr['profile']}"
                for pb in kr.get("protocol_comparison") or []:
                    plat = (
                        f"{pb['p50_ms']:.0f} / {pb['p95_ms']:.0f}"
                        if pb["p50_ms"] is not None
                        else "n/a"
                    )
                    lines.append(
                        f"| `{mkey}` | `{pb['protocol']}` | {pb['concurrency']} | "
                        f"{pb['ok_count']}/{pb['concurrency']} | {pb['accuracy'] * 100:.1f}% | "
                        f"{pb['http_429']} | {pb['effective_rps']:.2f} | {plat} |"
                    )

    lines.append("")
    return "\n".join(lines)


def render_ladder_html(report: dict[str, Any]) -> str:
    """Render standalone offline HTML observability dashboard for Step 1 API Boundary Ladders."""
    targets = report.get("targets") or []
    tool_runs = report.get("tool_scale") or []
    ctx_runs = report.get("context_hop") or []
    conc_runs = report.get("concurrency_grammar") or []

    tool_by_key = {(r["model"], r["profile"]): r for r in tool_runs}
    ctx_by_key = {(r["model"], r["profile"]): r for r in ctx_runs}
    conc_by_key = {(r["model"], r["profile"]): r for r in conc_runs}

    # Global KPIs
    total_429 = sum(b["http_429"] for kr in conc_runs for b in kr["bursts"])
    total_gto = sum(kr["total_grammar_compile_timeouts"] for kr in conc_runs)
    peak_cache_vals = [
        cr["peak_warm_cache_hit_pct"]
        for cr in ctx_runs
        if cr.get("peak_warm_cache_hit_pct") is not None
    ]
    peak_cache = f"{max(peak_cache_vals):.1f}%" if peak_cache_vals else "n/a"
    peak_rps_vals = [kr["peak_effective_rps"] for kr in conc_runs]
    peak_rps = f"{max(peak_rps_vals):.2f} req/s" if peak_rps_vals else "n/a"
    stale_hits = sum(1 for cr in ctx_runs for r in cr["rungs"] if r.get("stale_distractor_hit"))

    kpis = [
        KPICard(
            f"{len(targets)}",
            "压测 Model@Profile 数",
            f"覆盖 {', '.join(report.get('ladders_selected') or [])}",
        ),
        KPICard(
            peak_cache,
            "最高实测 Prefix Cache 命中率",
            f"陈旧版本干扰误中次数: {stale_hits}",
            "ok" if peak_cache_vals and max(peak_cache_vals) >= 50 else "warn",
        ),
        KPICard(
            peak_rps,
            "峰值有效吞吐 (max_retries=0)",
            f"原始 HTTP 429 次数: {total_429}",
            "ok" if total_429 == 0 else "warn",
        ),
        KPICard(
            f"{total_gto}",
            "Grammar 编译超时 (400)",
            "L1-flat -> L3-deep-union CFG 压测",
            "ok" if total_gto == 0 else "bad",
        ),
    ]

    # Breaking-point summary table
    bp_rows: list[str] = []
    for t in targets:
        key = (t["model"], t["profile"])
        tr = tool_by_key.get(key)
        cr = ctx_by_key.get(key)
        kr = conc_by_key.get(key)
        if tr:
            t_max_lbl = f"{tr['max_clean_rung']} tools"
            t_brk = tr["first_breaking_rung"]
            t_pill = render_pill(
                "CLEAN" if t_brk is None else f"BREAK@{t_brk}",
                "ok" if t_brk is None else "warn",
            )
        else:
            t_max_lbl, t_pill = "n/a", render_pill("N/A", "neutral")

        if cr:
            c_max_lbl = f"{cr['max_clean_rung']:,} tok"
            c_brk = cr["first_breaking_rung"]
            c_pill = render_pill(
                "CLEAN" if c_brk is None else f"BREAK@{c_brk:,}",
                "ok" if c_brk is None else "warn",
            )
            c_cache_lbl = (
                f"{cr['peak_warm_cache_hit_pct']:.1f}%"
                if cr.get("peak_warm_cache_hit_pct") is not None
                else "n/a"
            )
        else:
            c_max_lbl, c_pill, c_cache_lbl = "n/a", render_pill("N/A", "neutral"), "n/a"

        if kr:
            k_rps_lbl = f"{kr['peak_effective_rps']:.2f}"
            k_429 = kr["first_429_concurrency"]
            k_429_pill = (
                render_pill("无 429", "ok") if k_429 is None else render_pill(f"C={k_429}", "bad")
            )
            k_gto_lbl = str(kr["total_grammar_compile_timeouts"])
        else:
            k_rps_lbl, k_429_pill, k_gto_lbl = "n/a", "n/a", "n/a"

        bp_rows.append(
            "<tr>"
            f"<td><strong>{esc(t['model'])}</strong><br><small><code>{esc(t['profile'])}</code></small></td>"
            f"<td>{esc(t_max_lbl)} {t_pill}</td>"
            f"<td>{esc(c_max_lbl)} {c_pill}</td>"
            f'<td class="numeric">{esc(c_cache_lbl)}</td>'
            f'<td class="numeric">{esc(k_rps_lbl)}</td>'
            f"<td>{k_429_pill}</td>"
            f'<td class="numeric">{esc(k_gto_lbl)}</td>'
            "</tr>"
        )

    # Charts
    charts: list[str] = []
    if tool_runs:
        t_labels = [str(x) for x in report["config"]["tool_rungs"]]
        charts.append(
            render_svg_line_chart(
                title="1A. Tool-Scale 准确率曲线 (%)",
                x_labels=t_labels,
                series=[
                    {
                        "label": f"{tr['model']}@{tr['profile']}",
                        "values": [round(r["accuracy"] * 100.0, 1) for r in tr["rungs"]],
                    }
                    for tr in tool_runs
                ],
                y_unit="%",
                y_min=0.0,
                y_max=100.0,
            )
        )
    if ctx_runs:
        c_labels = [f"{x // 1000}K" for x in report["config"]["context_rungs"]]
        charts.append(
            render_svg_line_chart(
                title="1B. Long-Context 4-Hop 准确率 (%)",
                x_labels=c_labels,
                series=[
                    {
                        "label": f"{cr['model']}@{cr['profile']}",
                        "values": [round(r["accuracy"] * 100.0, 1) for r in cr["rungs"]],
                    }
                    for cr in ctx_runs
                ],
                y_unit="%",
                y_min=0.0,
                y_max=100.0,
            )
        )
        charts.append(
            render_svg_line_chart(
                title="1B. Warm Prefix Cache 命中率 (%)",
                x_labels=c_labels,
                series=[
                    {
                        "label": f"{cr['model']}@{cr['profile']}",
                        "values": [r["warm_cache_hit_pct"] for r in cr["rungs"]],
                    }
                    for cr in ctx_runs
                ],
                y_unit="%",
                y_min=0.0,
                y_max=100.0,
            )
        )
    if conc_runs:
        k_labels = [f"C={x}" for x in report["config"]["concurrency_rungs"]]
        charts.append(
            render_svg_line_chart(
                title="1C. 并发阶梯 P95 延迟曲线 (ms)",
                x_labels=k_labels,
                series=[
                    {
                        "label": f"{kr['model']}@{kr['profile']}",
                        "values": [b["p95_ms"] for b in kr["bursts"]],
                    }
                    for kr in conc_runs
                ],
                y_unit="ms",
                y_min=0.0,
                y_max=None,
            )
        )

    # Filterable per-probe trace explorer across all 3 ladders
    trace_rows: list[str] = []
    detail_items: list[str] = []
    tid = 0

    def _add_trace(
        *,
        ladder: str,
        mkey: str,
        rung_label: str,
        probe: str,
        score: float,
        fclass: str,
        lat_ms: float,
        ptok: int,
        ctok: int,
        detail: str,
        raw_obj: dict[str, Any],
    ) -> None:
        nonlocal tid
        tid += 1
        anchor = f"trace-{tid}"
        status = "pass" if score >= 1.0 and fclass == "ok" else ("partial" if score > 0 else "fail")
        tone = "ok" if status == "pass" else ("warn" if status == "partial" else "bad")
        short = detail if len(detail) <= 120 else detail[:117] + "..."
        trace_rows.append(
            f'<tr data-ladder="{esc(ladder)}" data-model="{esc(mkey)}" data-status="{esc(status)}" '
            f'data-score="{score:.3f}" data-latency="{lat_ms:.1f}" data-tokens="{ptok}" '
            f'data-search="{esc(f"{ladder} {mkey} {rung_label} {probe} {fclass} {detail}")}">'
            f'<td><a href="#{anchor}"><code>{esc(ladder)}</code></a></td>'
            f"<td>{esc(mkey)}</td>"
            f"<td><code>{esc(rung_label)}</code></td>"
            f"<td><code>{esc(probe)}</code></td>"
            f"<td>{render_pill(fclass, tone)}</td>"
            f'<td class="numeric">{score:.2f}</td>'
            f'<td class="numeric">{lat_ms:.0f}</td>'
            f'<td class="numeric">{ptok:,}</td>'
            f'<td class="numeric">{ctok:,}</td>'
            f"<td>{esc(short)}</td>"
            "</tr>"
        )
        detail_items.append(
            f'<div class="report-item" id="{anchor}"><details>'
            f"<summary><strong>{esc(ladder)} · {esc(rung_label)} · {esc(probe)}</strong> · {esc(mkey)} "
            f"{render_pill(fclass, tone)} <small>({lat_ms:.0f} ms)</small></summary>"
            f'<div class="detail-body"><pre>{esc(json.dumps(raw_obj, indent=2, ensure_ascii=False))}</pre>'
            "</div></details></div>"
        )

    for tr in tool_runs:
        mkey = f"{tr['model']}@{tr['profile']}"
        for p in tr["probes"]:
            _add_trace(
                ladder="tool-scale",
                mkey=mkey,
                rung_label=f"{p['rung']} tools",
                probe=p["probe"],
                score=float(p["score"]),
                fclass=str(p["failure_class"]),
                lat_ms=float(p["latency_ms"]),
                ptok=int(p["prompt_tokens"]),
                ctok=int(p["cached_tokens"]),
                detail=str(p["detail"]),
                raw_obj=p,
            )
    for cr in ctx_runs:
        mkey = f"{cr['model']}@{cr['profile']}"
        for p in cr["probes"]:
            _add_trace(
                ladder="context-hop",
                mkey=mkey,
                rung_label=f"{p['rung']:,} tok",
                probe=p["probe"],
                score=float(p["score"]),
                fclass=str(p["failure_class"]),
                lat_ms=float(p["latency_ms"]),
                ptok=int(p["prompt_tokens"]),
                ctok=int(p["cached_tokens"]),
                detail=str(p["detail"]),
                raw_obj=p,
            )
    for kr in conc_runs:
        mkey = f"{kr['model']}@{kr['profile']}"
        for b in kr["bursts"]:
            _add_trace(
                ladder="concurrency",
                mkey=mkey,
                rung_label=f"C={b['concurrency']}",
                probe="burst-openai",
                score=float(b["accuracy"]),
                fclass="ok"
                if b["ok_count"] == b["concurrency"] and b["accuracy"] >= 1.0
                else (f"429×{b['http_429']}" if b["http_429"] else "degraded"),
                lat_ms=float(b["p95_ms"] or b["wall_ms"]),
                ptok=sum(int(r["prompt_tokens"]) for r in b["requests"]),
                ctok=sum(int(r["cached_tokens"]) for r in b["requests"]),
                detail=f"ok={b['ok_count']}/{b['concurrency']}, rps={b['effective_rps']}, p50={b['p50_ms']}ms, p95={b['p95_ms']}ms",
                raw_obj=b,
            )
        for g in kr["grammar"]:
            for rec in g["records"]:
                _add_trace(
                    ladder="grammar",
                    mkey=mkey,
                    rung_label=g["level"],
                    probe=f"trial-{rec['trial']}",
                    score=float(rec["score"]),
                    fclass=str(rec["failure_class"]),
                    lat_ms=float(rec["latency_ms"]),
                    ptok=0,
                    ctok=0,
                    detail=str(rec["detail"]),
                    raw_obj=rec,
                )
        for pb in kr.get("protocol_comparison") or []:
            _add_trace(
                ladder="protocol",
                mkey=mkey,
                rung_label=f"C={pb['concurrency']}",
                probe=pb["protocol"],
                score=float(pb["accuracy"]),
                fclass="ok" if pb["ok_count"] == pb["concurrency"] else "protocol_error",
                lat_ms=float(pb["p95_ms"] or pb["wall_ms"]),
                ptok=sum(int(r["prompt_tokens"]) for r in pb["requests"]),
                ctok=sum(int(r["cached_tokens"]) for r in pb["requests"]),
                detail=f"{pb['protocol']}: ok={pb['ok_count']}/{pb['concurrency']}, rps={pb['effective_rps']}, p50={pb['p50_ms']}ms",
                raw_obj=pb,
            )

    model_opt_parts: list[str] = []
    for t in targets:
        mkey = f"{t['model']}@{t['profile']}"
        model_opt_parts.append(f'<option value="{esc(mkey)}">{esc(mkey)}</option>')
    model_opts = "".join(model_opt_parts)

    # Grammar summary HTML table
    grammar_rows: list[str] = []
    for kr in conc_runs:
        mkey = f"{kr['model']}@{kr['profile']}"
        for g in kr["grammar"]:
            pct = g["pass_rate"] * 100.0
            g_lat = f"{g['avg_latency_ms']:.0f}" if g["avg_latency_ms"] is not None else "n/a"
            grammar_rows.append(
                "<tr>"
                f"<td>{esc(mkey)}</td>"
                f"<td><code>{esc(g['level'])}</code></td>"
                f"<td>{render_pct_bar(pct)}</td>"
                f'<td class="numeric">{g["pass_count"]}/{g["trials"]}</td>'
                f'<td class="numeric">{g["grammar_compile_timeouts"]}</td>'
                f'<td class="numeric">{g["http_400_other"]}</td>'
                f'<td class="numeric">{esc(g_lat)}</td>'
                "</tr>"
            )

    body = f"""
    <section id="overview">
      <h2>Step 1 总览与拐点判定<small>所有并发与 Grammar 探针均在 max_retries=0 下执行，真实暴露网关 429 / 5xx / CFG 编译超时行为</small></h2>
      {render_kpi_cards(kpis)}
      <div class="table-scroll">
        <table>
          <thead><tr>
            <th>Model @ Profile</th><th>1A Tool-Scale 上限</th><th>1B Context-Hop 上限</th>
            <th class="numeric">Warm Cache Hit</th><th class="numeric">峰值 Eff RPS</th>
            <th>首个 429 并发</th><th class="numeric">Grammar 超时</th>
          </tr></thead>
          <tbody>{"".join(bp_rows)}</tbody>
        </table>
      </div>
      <div class="chart-grid">{"".join(charts)}</div>
    </section>

    <section id="grammar">
      <h2>1C-2 Strict JSON Schema Grammar 压测明细（max_retries=0）</h2>
      <div class="table-scroll">
        <table>
          <thead><tr>
            <th>Model@Profile</th><th>Grammar 复杂度</th><th>通过率</th>
            <th class="numeric">Pass</th><th class="numeric">Grammar 超时 400</th>
            <th class="numeric">其他 400</th><th class="numeric">平均延迟 (ms)</th>
          </tr></thead>
          <tbody>{"".join(grammar_rows)}</tbody>
        </table>
      </div>
    </section>

    <section id="explorer" data-report-explorer>
      <h2>全量探针可观测性明细<small>按梯级、模型、状态筛选，点击左侧 Ladder 链接跳转展开原始 JSON 证据</small></h2>
      <div class="controls">
        <label>搜索<input type="search" data-report-search placeholder="tool / 429 / stale / grammar..."></label>
        <label>Ladder<select data-report-filter="ladder">
          <option value="all">全部 Ladder</option>
          <option value="tool-scale">tool-scale</option>
          <option value="context-hop">context-hop</option>
          <option value="concurrency">concurrency</option>
          <option value="grammar">grammar</option>
          <option value="protocol">protocol</option>
        </select></label>
        <label>Model@Profile<select data-report-filter="model"><option value="all">全部组合</option>{model_opts}</select></label>
        <label>状态<select data-report-filter="status">
          <option value="all">全部状态</option>
          <option value="fail">FAIL</option>
          <option value="partial">PARTIAL</option>
          <option value="pass">PASS</option>
        </select></label>
        <label>排序<select data-report-sort>
          <option value="">原始顺序</option>
          <option value="score:asc">得分从低到高</option>
          <option value="latency:desc">延迟从高到低</option>
          <option value="tokens:desc">Prompt Token 从高到低</option>
        </select></label>
        <button type="button" data-report-reset>重置</button>
      </div>
      <div data-report-count></div>
      <div class="table-scroll index">
        <table data-report-table>
          <thead><tr>
            <th>Ladder</th><th>Model@Profile</th><th>梯级</th><th>Probe</th>
            <th>分类</th><th class="numeric">Score</th><th class="numeric">Latency (ms)</th>
            <th class="numeric">Prompt tok</th><th class="numeric">Cached tok</th>
            <th>诊断细节</th>
          </tr></thead>
          <tbody>{"".join(trace_rows)}</tbody>
        </table>
      </div>
    </section>

    <section id="traces">
      <h2>原始探针 JSON 证据（折叠）</h2>
      {"".join(detail_items)}
    </section>
    """
    return build_observability_html(
        title="Step 1: API & Gateway Boundary Ladders Observability Report",
        subtitle=f"Endpoint: {report['endpoint']} | Generated: {report['generated_at']}",
        eyebrow="STEP 1 · API BOUNDARY LADDER",
        nav_links=[
            ("overview", "总览与曲线"),
            ("grammar", "Grammar 压测"),
            ("explorer", "明细筛选"),
            ("traces", "原始证据"),
        ],
        body_html=body,
    )


def save_ladder_report(
    report: dict[str, Any], output_dir: Path, *, stem: str = "step1_api_ladder_report"
) -> tuple[Path, Path, Path]:
    """Write Step 1 JSON, Markdown, and standalone HTML observability reports."""
    return write_observability_bundle(
        output_dir,
        stem,
        payload=report,
        markdown_text=render_ladder_markdown(report),
        html_text=render_ladder_html(report),
    )


__all__ = [
    "build_grammar_stress_cases",
    "build_multihop_corpus",
    "build_tool_catalog",
    "classify_exception",
    "render_ladder_html",
    "render_ladder_markdown",
    "run_api_boundary_ladders",
    "run_concurrency_grammar_ladder",
    "run_context_hop_ladder",
    "run_tool_scale_ladder",
    "save_ladder_report",
]
