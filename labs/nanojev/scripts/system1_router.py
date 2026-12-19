#!/usr/bin/env python3
"""Local System-1 Decision Router & Risk Gate CLI powered by NanoJev HTTP service.

Demonstrates zero-decode parallel decision-making (boolean gate + dynamic choice routing
+ severity score) in a single forward pass on Apple Silicon MPS.

Note: The public `unified-games-v1` checkpoint is fine-tuned on Maze/Snake/ViZDoom on top
of Qwen3-0.6B. Treat its probabilities on general engineering text as a zero-shot baseline;
for production accuracy, distill domain-specific teacher distributions with NanoJev's SFT
pipeline.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from urllib.request import ProxyHandler, Request, build_opener

OPENER = build_opener(ProxyHandler({}))

DEMO_CASES = [
    {
        "id": "pr-drop-column",
        "title": "PR Diff: Production Schema Migration",
        "state": (
            "Pull request modifies prod_orders table migration: executes "
            "`ALTER TABLE prod_orders DROP COLUMN legacy_payment_ref;` without backfill "
            "or feature flag, touching billing reconciliation service."
        ),
        "gate_instructions": "Does this change require senior review or System-2 deep audit before merging?",
        "gate_criteria": {
            "false": "Low-risk routine formatting or doc change safe for fast path.",
            "true": "Schema drop or production-impacting change requiring human/System-2 review.",
        },
        "route_instructions": "Select the primary specialist tool/agent that should handle this request.",
        "routes": {
            "schema_guard": "Check database migrations, DDL compatibility, and rollback safety.",
            "docs_linter": "Fix typos, markdown links, and documentation formatting.",
            "unit_test_runner": "Execute fast unit tests for isolated pure functions.",
            "perf_profiler": "Benchmark CPU/GPU latency and memory allocations.",
        },
        "score_instructions": "Rate the operational risk severity of this change.",
        "score_levels": [
            "Negligible risk (comments or whitespace only).",
            "Low risk (isolated internal refactor with full tests).",
            "High risk (irreversible schema drop on production billing table).",
        ],
    },
    {
        "id": "incident-oom-spike",
        "title": "Alert: Inference Worker OOM CrashLoop",
        "state": (
            "Alert triggered at 03:12 UTC: inference-worker-04 restarted 6 times in 10 minutes "
            "with exit code 137 (OOMKilled). KV cache allocation jumped from 14GB to 23.8GB "
            "after enabling 32K context length."
        ),
        "gate_instructions": "Should this alert trigger immediate escalation to on-call / System-2 root-cause analysis?",
        "gate_criteria": {
            "false": "Transient noise that self-recovered without customer impact.",
            "true": "Active crashloop or resource exhaustion needing immediate diagnosis.",
        },
        "route_instructions": "Select the primary diagnostic skill to invoke first.",
        "routes": {
            "memory_oom_diagnose": "Inspect OOMKilled exit codes, KV cache memory usage, and allocation limits.",
            "css_a11y_audit": "Audit frontend HTML semantics and color contrast.",
            "git_branch_cleanup": "Clean merged local git branches and worktrees.",
            "license_checker": "Verify open-source dependency license headers.",
        },
        "score_instructions": "Rate the incident urgency.",
        "score_levels": [
            "Informational only.",
            "Degraded performance; investigate during business hours.",
            "Critical active crashloop requiring immediate action.",
        ],
    },
    {
        "id": "doc-typo-fix",
        "title": "Task: Fix Typo in README",
        "state": (
            "User asks to fix a spelling typo ('teh' -> 'the') in README.md line 14. "
            "No code, config, or build script is modified."
        ),
        "gate_instructions": "Does this request require high-cost System-2 deep security audit?",
        "gate_criteria": {
            "false": "Simple documentation typo fix safe to handle directly.",
            "true": "High-risk production code or security change needing deep audit.",
        },
        "route_instructions": "Select the primary tool/agent for this task.",
        "routes": {
            "docs_linter": "Edit README markdown text and fix spelling or formatting.",
            "schema_guard": "Audit production SQL schema drops and migrations.",
            "memory_oom_diagnose": "Debug container OOMKilled crashes and heap dumps.",
            "gpu_kernel_profiler": "Profile CUDA or Metal compute shader occupancy.",
        },
        "score_instructions": "Rate the operational risk severity of this task.",
        "score_levels": [
            "Negligible risk (documentation typo fix only).",
            "Moderate risk (code behavior change).",
            "Critical risk (production outage or data loss potential).",
        ],
    },
]


def entropy(probs: list[float]) -> float:
    return -sum(p * math.log2(p) for p in probs if p > 1e-12)


def build_state_payload(case: dict) -> dict:
    questions: dict = {}
    if case.get("gate_instructions"):
        q = {"type": "boolean", "instructions": case["gate_instructions"]}
        if case.get("gate_criteria"):
            q["criteria"] = case["gate_criteria"]
        questions["escalate_gate"] = q
    if case.get("routes"):
        questions["route"] = {
            "type": "choice",
            "instructions": case.get("route_instructions") or "Select the best matching route.",
            "criteria": case["routes"],
        }
    if case.get("score_levels"):
        questions["severity"] = {
            "type": "score",
            "instructions": case.get("score_instructions") or "Rate the severity.",
            "criteria": case["score_levels"],
        }
    return {"id": case["id"], "state": case["state"], "questions": questions}


def evaluate_cases(base_url: str, cases: list[dict], escalate_threshold: float) -> dict:
    payload = {"states": [build_state_payload(c) for c in cases]}
    req = Request(
        base_url.rstrip("/") + "/api/evaluate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with OPENER.open(req, timeout=120) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    http_ms = (time.perf_counter() - t0) * 1000.0

    decisions = []
    for case, state_out in zip(cases, raw["states"], strict=True):
        answers = state_out["answers"]
        entry: dict = {"id": case["id"], "title": case.get("title", case["id"])}
        if "escalate_gate" in answers:
            p_true = answers["escalate_gate"]["p_true"]
            entry["gate"] = {
                "p_escalate": round(p_true, 4),
                "action": "escalate_system2"
                if p_true >= escalate_threshold
                else "fast_path_system1",
            }
        if "route" in answers:
            probs = answers["route"]["probabilities"]
            ranked = sorted(probs.items(), key=lambda kv: kv[1], reverse=True)
            margin = ranked[0][1] - ranked[1][1] if len(ranked) > 1 else ranked[0][1]
            entry["route"] = {
                "selected": ranked[0][0],
                "confidence": round(ranked[0][1], 4),
                "margin": round(margin, 4),
                "entropy_bits": round(entropy(list(probs.values())), 3),
                "distribution": {k: round(v, 4) for k, v in ranked},
            }
        if "severity" in answers:
            sev = answers["severity"]
            entry["severity"] = {
                "expected_score": round(sev["score"], 3),
                "argmax_level": sev["level"],
                "probabilities": {k: round(v, 4) for k, v in sev["probabilities"].items()},
            }
        decisions.append(entry)

    return {
        "execution": {
            "device": raw["execution"]["device"],
            "precision": raw["execution"]["precision"],
            "states": raw["execution"]["states"],
            "questions": raw["execution"]["questions"],
            "candidate_paths": raw["execution"]["candidate_paths"],
            "forward_passes": raw["execution"]["forward_passes"],
            "autoregressive_decode_steps": raw["execution"]["autoregressive_decode_steps"],
            "server_ms": round(raw["execution"]["server_evaluation_seconds"] * 1000.0, 1),
            "http_ms": round(http_ms, 1),
        },
        "decisions": decisions,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument(
        "--threshold", type=float, default=0.5, help="Escalation probability threshold"
    )
    parser.add_argument(
        "--state", help="Custom input state text (omit to run built-in 3-case demo batch)"
    )
    parser.add_argument(
        "--route",
        action="append",
        metavar="NAME:DESC",
        help="Repeatable custom route option in 'name:description' format",
    )
    parser.add_argument("--gate", help="Optional custom boolean gate question")
    parser.add_argument("--output", help="Optional JSON output file path")
    args = parser.parse_args()

    if args.state:
        routes = {}
        for item in args.route or []:
            if ":" not in item:
                parser.error(f"--route must be 'name:description', got: {item}")
            k, v = item.split(":", 1)
            routes[k.strip()] = v.strip()
        if not routes and not args.gate:
            parser.error("Custom --state requires at least --gate or two --route options")
        cases = [
            {
                "id": "custom-01",
                "title": "Custom System-1 Request",
                "state": args.state,
                "gate_instructions": args.gate,
                "routes": routes if len(routes) >= 2 else None,
            }
        ]
    else:
        cases = DEMO_CASES

    result = evaluate_cases(args.url, cases, args.threshold)
    if args.output:
        from pathlib import Path

        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
