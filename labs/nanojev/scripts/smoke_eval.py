#!/usr/bin/env python3
"""Smoke test NanoJev inference across boolean, choice, and score primitives."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

SAMPLE_PAYLOAD = {
    "states": [
        {
            "id": "smoke-maze-01",
            "state": (
                "Maze 5x5 local view around player P at (2,2); goal G is east.\n"
                "#####\n"
                "#...#\n"
                "#.P.#\n"
                "#.#.#\n"
                "#####"
            ),
            "questions": {
                "east_safe": {
                    "type": "boolean",
                    "instructions": "Is moving east one cell safe and unobstructed?",
                    "criteria": {
                        "false": "East cell is blocked by a wall or hazard.",
                        "true": "East cell is open and safe to enter.",
                    },
                },
                "next_move": {
                    "type": "choice",
                    "instructions": "Choose the best immediate movement direction toward goal G (east).",
                    "criteria": {
                        "north": "Move up to (1,2).",
                        "south": "Move down to (3,2), which is a wall.",
                        "west": "Move left to (2,1), away from goal.",
                        "east": "Move right to (2,3), open and toward goal.",
                    },
                },
                "progress_score": {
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


def verify_result(result: dict) -> None:
    states = result.get("states", [])
    assert len(states) == 1, f"Expected 1 state, got {len(states)}"
    answers = states[0]["answers"]
    for qid in ("east_safe", "next_move", "progress_score"):
        assert qid in answers, f"Missing answer for {qid}"
        probs = answers[qid]["probabilities"]
        total = sum(probs.values())
        assert abs(total - 1.0) < 1e-4, f"Probabilities for {qid} sum to {total}"


def run_http_smoke(base_url: str) -> None:
    url = base_url.rstrip("/")
    with urlopen(f"{url}/api/health", timeout=10) as resp:
        health = json.loads(resp.read().decode("utf-8"))
    print("Health:", json.dumps(health, ensure_ascii=False))
    assert health.get("ready") is True

    body = json.dumps(SAMPLE_PAYLOAD).encode("utf-8")
    req = Request(
        f"{url}/api/evaluate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urlopen(req, timeout=120) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    verify_result(result)
    print(f"HTTP /api/evaluate succeeded in {elapsed_ms:.1f} ms")
    print(json.dumps(result, ensure_ascii=False, indent=2))


def run_local_smoke(repo_dir: str, checkpoint_dir: str, device: str, precision: str) -> None:
    scripts_dir = str(Path(repo_dir).expanduser().resolve() / "scripts")
    sys.path.insert(0, scripts_dir)
    from predict_toy_decisions import DecisionPredictor

    t_load = time.perf_counter()
    engine = DecisionPredictor(
        checkpoint_dir,
        device_name=device,
        precision=precision,
    )
    load_s = time.perf_counter() - t_load
    print(f"Loaded checkpoint on {engine.device} ({engine.precision}) in {load_s:.2f}s")

    # Warmup pass + timed pass
    _ = engine.predict(SAMPLE_PAYLOAD)
    t0 = time.perf_counter()
    result = engine.predict(SAMPLE_PAYLOAD)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    verify_result(result)
    print(f"Warm local predict succeeded in {elapsed_ms:.1f} ms")
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url", help="Running NanoJev HTTP service base URL, e.g. http://127.0.0.1:8765"
    )
    parser.add_argument("--repo-dir", help="Path to NanoJev checkout")
    parser.add_argument("--checkpoint-dir", help="Path to downloaded checkpoint directory")
    parser.add_argument("--device", default="auto")
    parser.add_argument("--precision", default="auto")
    args = parser.parse_args()

    if args.url:
        run_http_smoke(args.url)
    else:
        if not args.repo_dir or not args.checkpoint_dir:
            parser.error("Provide either --url or both --repo-dir and --checkpoint-dir")
        run_local_smoke(args.repo_dir, args.checkpoint_dir, args.device, args.precision)


if __name__ == "__main__":
    main()
