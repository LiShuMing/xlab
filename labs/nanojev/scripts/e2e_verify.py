#!/usr/bin/env python3
"""Comprehensive E2E verification suite for a live NanoJev HTTP server."""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

OPENER = build_opener(ProxyHandler({}))


def http_request(
    base_url: str,
    path: str,
    payload: dict | bytes | None = None,
    extra_headers: dict[str, str] | None = None,
    timeout: float = 120.0,
) -> tuple[int, bytes]:
    url = base_url.rstrip("/") + path
    headers = dict(extra_headers or {})
    data = None
    if isinstance(payload, bytes):
        data = payload
        headers.setdefault("Content-Type", "application/json")
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except HTTPError as exc:
        return exc.code, exc.read()


def make_core_payload(state_id: str = "e2e-maze-01", q_prefix: str = "") -> dict:
    return {
        "states": [
            {
                "id": state_id,
                "state": (
                    "Maze 5x5 local view around player P at (2,2); goal G is east.\n"
                    "#####\n"
                    "#...#\n"
                    "#.P.#\n"
                    "#.#.#\n"
                    "#####"
                ),
                "questions": {
                    f"{q_prefix}east_safe": {
                        "type": "boolean",
                        "instructions": "Is moving east one cell safe and unobstructed?",
                        "criteria": {
                            "false": "East cell is blocked by a wall or hazard.",
                            "true": "East cell is open and safe to enter.",
                        },
                    },
                    f"{q_prefix}next_move": {
                        "type": "choice",
                        "instructions": "Choose the best immediate movement direction toward goal G (east).",
                        "criteria": {
                            "north": "Move up to (1,2).",
                            "south": "Move down to (3,2), which is a wall.",
                            "west": "Move left to (2,1), away from goal.",
                            "east": "Move right to (2,3), open and toward goal.",
                        },
                    },
                    f"{q_prefix}progress_score": {
                        "type": "score",
                        "instructions": "Rate how favorable the current open position is for reaching the goal.",
                        "criteria": [
                            "Trapped with no viable move.",
                            "Neutral open position.",
                            "Clear direct path toward the goal.",
                        ],
                    },
                },
            }
        ]
    }


def run_suite(
    base_url: str,
    repo_dir: str | None,
    checkpoint_dir: str | None,
    check_cpu_parity: bool,
    output_path: str | None,
) -> dict:
    report: dict = {"url": base_url, "checks": {}, "benchmarks": []}

    # 1. Health & static web pages
    status, body = http_request(base_url, "/api/health")
    assert status == 200, f"/api/health returned {status}"
    health = json.loads(body.decode("utf-8"))
    assert (
        health["ready"] is True
        and health["model_loaded_once"] is True
        and health["provider_calls"] == 0
    )
    static_routes = ["/", "/dev/index.html", "/dev/side-by-side.html", "/dev/predict-position.html"]
    route_sizes = {}
    for route in static_routes:
        st, raw = http_request(base_url, route)
        assert st == 200 and len(raw) > 200, f"Static route {route} failed: status={st}"
        route_sizes[route] = len(raw)
    st_trav, _ = http_request(base_url, "/../.env")
    assert st_trav == 404, f"Path traversal should return 404, got {st_trav}"
    report["checks"]["health_and_static"] = {
        "passed": True,
        "health": health,
        "routes": route_sizes,
    }

    # 2. Repeat determinism & execution invariants
    base_payload = make_core_payload()
    st1, raw1 = http_request(base_url, "/api/evaluate", base_payload)
    st2, raw2 = http_request(base_url, "/api/evaluate", base_payload)
    assert st1 == 200 and st2 == 200
    r1, r2 = json.loads(raw1), json.loads(raw2)
    for res in (r1, r2):
        ex = res["execution"]
        assert ex["forward_passes"] == 1
        assert ex["autoregressive_decode_steps"] == 0
        assert ex["network_model_calls"] == 0
        assert ex["persistent_model_load_count"] == 1
    assert r2["execution"]["inference_call_index"] == r1["execution"]["inference_call_index"] + 1
    repeat_deltas = []
    for qid, ans in r1["states"][0]["answers"].items():
        p1 = ans["probabilities"]
        p2 = r2["states"][0]["answers"][qid]["probabilities"]
        assert abs(sum(p1.values()) - 1.0) < 1e-4
        repeat_deltas.extend(abs(p1[k] - p2[k]) for k in p1)
    max_repeat_delta = max(repeat_deltas)
    assert max_repeat_delta < 1e-5, f"Non-deterministic repeat delta: {max_repeat_delta}"
    report["checks"]["repeat_determinism"] = {
        "passed": True,
        "max_abs_prob_delta": max_repeat_delta,
    }

    # 3. Choice permutation invariance (reversed options must preserve probabilities per option key)
    perm_payload = copy.deepcopy(base_payload)
    orig_criteria = perm_payload["states"][0]["questions"]["next_move"]["criteria"]
    perm_payload["states"][0]["questions"]["next_move"]["criteria"] = dict(
        reversed(list(orig_criteria.items()))
    )
    st_p, raw_p = http_request(base_url, "/api/evaluate", perm_payload)
    assert st_p == 200
    rp = json.loads(raw_p)
    orig_choice = r1["states"][0]["answers"]["next_move"]["probabilities"]
    perm_choice = rp["states"][0]["answers"]["next_move"]["probabilities"]
    perm_delta = max(abs(orig_choice[k] - perm_choice[k]) for k in orig_choice)
    assert (
        rp["states"][0]["answers"]["next_move"]["choice"]
        == r1["states"][0]["answers"]["next_move"]["choice"]
    )
    assert perm_delta < 1e-4, f"Choice permutation delta too large: {perm_delta}"
    report["checks"]["choice_permutation_invariance"] = {
        "passed": True,
        "choice": rp["states"][0]["answers"]["next_move"]["choice"],
        "max_abs_prob_delta": perm_delta,
    }

    # 4. Transport ID isolation (renaming state id & qid preserves probabilities)
    renamed_payload = make_core_payload(state_id="renamed-state-999", q_prefix="renamed_")
    st_id, raw_id = http_request(base_url, "/api/evaluate", renamed_payload)
    assert st_id == 200
    rid = json.loads(raw_id)
    id_deltas = []
    for qid, ans in r1["states"][0]["answers"].items():
        p_orig = ans["probabilities"]
        p_ren = rid["states"][0]["answers"][f"renamed_{qid}"]["probabilities"]
        id_deltas.extend(abs(p_orig[k] - p_ren[k]) for k in p_orig)
    max_id_delta = max(id_deltas)
    assert max_id_delta < 1e-5, f"ID isolation delta too large: {max_id_delta}"
    report["checks"]["transport_id_isolation"] = {
        "passed": True,
        "max_abs_prob_delta": max_id_delta,
    }

    # 5. Error & guardrail checks
    st_empty, _ = http_request(base_url, "/api/evaluate", {"states": []})
    st_bad_ep, _ = http_request(base_url, "/api/unknown", {"states": []})
    st_dup, _ = http_request(base_url, "/api/evaluate", b'{"states": [], "states": []}')
    st_cors, _ = http_request(
        base_url,
        "/api/evaluate",
        base_payload,
        extra_headers={"Origin": "https://evil.example.com"},
    )
    too_many_choices = {f"opt_{i}": f"Candidate option number {i}." for i in range(256)}
    st_limit, _ = http_request(
        base_url,
        "/api/evaluate",
        {
            "states": [
                {
                    "id": "limit-check",
                    "state": "Limit check state.",
                    "questions": {
                        "q": {
                            "type": "choice",
                            "instructions": "Pick one.",
                            "criteria": too_many_choices,
                        }
                    },
                }
            ]
        },
    )
    assert st_empty == 400, f"empty states: {st_empty}"
    assert st_bad_ep == 404, f"unknown endpoint: {st_bad_ep}"
    assert st_dup == 400, f"duplicate key: {st_dup}"
    assert st_cors == 400, f"cross-origin: {st_cors}"
    assert st_limit == 400, f"choice>255 limit: {st_limit}"
    report["checks"]["error_and_security_guards"] = {
        "passed": True,
        "codes": {
            "empty_states": st_empty,
            "unknown_endpoint": st_bad_ep,
            "duplicate_json_key": st_dup,
            "cross_origin_rejected": st_cors,
            "choice_limit_256": st_limit,
        },
    }

    # 6. Multi-state / batch-scaling latency benchmark on live server
    bench_configs = [
        ("1_state_1_choice_4paths", 1, 1),
        ("1_state_3_prims_8paths", 1, 3),
        ("4_states_12_prims_32paths", 4, 3),
        ("8_states_24_prims_64paths", 8, 3),
    ]
    for label, n_states, n_qs in bench_configs:
        states = []
        for idx in range(n_states):
            st_obj = copy.deepcopy(base_payload["states"][0])
            st_obj["id"] = f"bench-{label}-{idx}"
            if n_qs == 1:
                st_obj["questions"] = {"next_move": st_obj["questions"]["next_move"]}
            states.append(st_obj)
        req_payload = {"states": states}
        # 1 warmup + 3 timed runs
        st_w, _ = http_request(base_url, "/api/evaluate", req_payload)
        assert st_w == 200
        latencies = []
        server_latencies = []
        paths = 0
        for _ in range(3):
            t0 = time.perf_counter()
            st_b, raw_b = http_request(base_url, "/api/evaluate", req_payload)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            assert st_b == 200
            parsed = json.loads(raw_b)
            latencies.append(dt_ms)
            server_latencies.append(parsed["execution"]["server_evaluation_seconds"] * 1000.0)
            paths = parsed["execution"]["candidate_paths"]
        avg_ms = sum(latencies) / len(latencies)
        avg_srv_ms = sum(server_latencies) / len(server_latencies)
        report["benchmarks"].append(
            {
                "case": label,
                "states": n_states,
                "questions": n_states * n_qs,
                "candidate_paths": paths,
                "avg_http_ms": round(avg_ms, 2),
                "avg_server_ms": round(avg_srv_ms, 2),
                "ms_per_path": round(avg_srv_ms / max(paths, 1), 2),
            }
        )

    # 7. Optional MPS-vs-CPU numerical parity check on the real checkpoint
    if check_cpu_parity:
        if not repo_dir or not checkpoint_dir:
            raise ValueError("--check-cpu-parity requires --repo-dir and --checkpoint-dir")
        sys.path.insert(0, str(Path(repo_dir).expanduser().resolve() / "scripts"))
        from predict_toy_decisions import DecisionPredictor

        t_cpu_load = time.perf_counter()
        cpu_engine = DecisionPredictor(checkpoint_dir, device_name="cpu", precision="fp32")
        cpu_load_s = time.perf_counter() - t_cpu_load
        t_cpu = time.perf_counter()
        cpu_res = cpu_engine.predict(base_payload)
        cpu_ms = (time.perf_counter() - t_cpu) * 1000.0

        parity_deltas = {}
        argmax_match = True
        for qid, mps_ans in r1["states"][0]["answers"].items():
            cpu_ans = cpu_res["states"][0]["answers"][qid]
            diff = max(
                abs(mps_ans["probabilities"][k] - cpu_ans["probabilities"][k])
                for k in mps_ans["probabilities"]
            )
            parity_deltas[qid] = diff
            if mps_ans.get("choice", mps_ans.get("level", mps_ans.get("value"))) != cpu_ans.get(
                "choice", cpu_ans.get("level", cpu_ans.get("value"))
            ):
                argmax_match = False
        max_parity = max(parity_deltas.values())
        assert argmax_match, "MPS vs CPU argmax decision mismatch!"
        assert max_parity < 1e-3, f"MPS vs CPU probability drift too large: {max_parity}"
        report["checks"]["mps_vs_cpu_parity"] = {
            "passed": True,
            "argmax_identical": argmax_match,
            "max_abs_prob_diff": max_parity,
            "per_question_diff": parity_deltas,
            "cpu_load_seconds": round(cpu_load_s, 2),
            "cpu_eval_ms": round(cpu_ms, 1),
        }

    report["all_passed"] = all(item["passed"] for item in report["checks"].values())
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--repo-dir")
    parser.add_argument("--checkpoint-dir")
    parser.add_argument("--check-cpu-parity", action="store_true")
    parser.add_argument("--output")
    args = parser.parse_args()
    report = run_suite(
        args.url,
        args.repo_dir,
        args.checkpoint_dir,
        args.check_cpu_parity,
        args.output,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
