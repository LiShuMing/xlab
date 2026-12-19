#!/usr/bin/env python3
"""Run real Maze and Snake closed-loop gameplay E2E via live NanoJev HTTP service."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

OPENER = build_opener(ProxyHandler({}))


def evaluate_http(base_url: str, payload: dict) -> tuple[dict, float]:
    req = Request(
        base_url.rstrip("/") + "/api/evaluate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with OPENER.open(req, timeout=120) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    return result, (time.perf_counter() - t0) * 1000.0


def run_episode(base_url: str, env, seed: int, policy_question: str, episode_id: str) -> dict:
    obs, info = env.reset(seed)
    latencies_ms: list[float] = []
    trace_sample: list[dict] = []
    while not info["terminated"]:
        candidates = obs["candidates"]
        if not candidates:
            break
        if len(candidates) == 1:
            action = next(iter(candidates))
            probs = {action: 1.0}
            lat_ms = 0.0
        else:
            payload = {
                "states": [
                    {
                        "id": f"{episode_id}-step-{obs['step']}",
                        "state": obs["state"],
                        "questions": {
                            "policy": {
                                "type": "choice",
                                "instructions": policy_question,
                                "criteria": candidates,
                            }
                        },
                    }
                ]
            }
            res, lat_ms = evaluate_http(base_url, payload)
            ans = res["states"][0]["answers"]["policy"]
            action = ans["choice"]
            probs = ans["probabilities"]
            latencies_ms.append(lat_ms)
        obs, reward, terminated, _truncated, info = env.step(action)
        if len(trace_sample) < 6:
            trace_sample.append(
                {
                    "decision_step": info["episode_metrics"]["decision_steps"],
                    "action": action,
                    "confidence": round(probs[action], 4),
                    "probabilities": {k: round(v, 4) for k, v in probs.items()},
                    "latency_ms": round(lat_ms, 1),
                    "outcome": info["outcome"],
                }
            )
    metrics = info["episode_metrics"]
    return {
        "episode_id": episode_id,
        "task": env.task,
        "seed": seed,
        "success": bool(info["success"]),
        "outcome": info["outcome"],
        "metrics": metrics,
        "model_calls": len(latencies_ms),
        "avg_decision_ms": round(sum(latencies_ms) / len(latencies_ms), 1) if latencies_ms else 0.0,
        "total_inference_s": round(sum(latencies_ms) / 1000.0, 2),
        "trace_head": trace_sample,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-dir", required=True, help="Path to NanoJev checkout")
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--maze-episodes", type=int, default=4)
    parser.add_argument("--snake-episodes", type=int, default=4)
    parser.add_argument("--output")
    args = parser.parse_args()

    sys.path.insert(0, str(Path(args.repo_dir).expanduser().resolve() / "scripts"))
    from unified_game_pipeline import POLICY_QUESTION
    from unified_grid_envs import UnifiedMazeEnv, UnifiedSnakeEnv

    results = []
    # Maze episodes covering all 4 official scaled_maze topologies
    maze_specs = [
        {"task": "maze", "size": 6, "topology": "corridor", "max_steps": 60},
        {"task": "maze", "size": 6, "topology": "tree", "max_steps": 60},
        {"task": "maze", "size": 8, "topology": "loops", "max_steps": 96},
        {"task": "maze", "size": 8, "topology": "random_obstacle", "max_steps": 96},
    ]
    for i in range(args.maze_episodes):
        spec = maze_specs[i % len(maze_specs)]
        env = UnifiedMazeEnv(spec)
        ep = run_episode(
            args.url, env, seed=100 + i, policy_question=POLICY_QUESTION, episode_id=f"maze-{i + 1}"
        )
        ep["spec"] = spec
        results.append(ep)
        env.close()
        print(
            f"[Maze {i + 1}/{args.maze_episodes}] size={spec['size']} ({spec['topology']}) "
            f"seed={100 + i} -> success={ep['success']} outcome={ep['outcome']} "
            f"steps={ep['metrics']['physical_steps']} collisions={ep['metrics']['collisions']} "
            f"calls={ep['model_calls']} avg={ep['avg_decision_ms']}ms",
            flush=True,
        )

    # Snake episodes (6x6 and 8x8, collect target_food items)
    snake_specs = [
        {"task": "snake", "size": 6, "target_food": 2, "max_steps": 60},
        {"task": "snake", "size": 6, "target_food": 3, "max_steps": 80},
        {"task": "snake", "size": 8, "target_food": 2, "max_steps": 80},
        {"task": "snake", "size": 8, "target_food": 3, "max_steps": 100},
    ]
    for i in range(args.snake_episodes):
        spec = snake_specs[i % len(snake_specs)]
        env = UnifiedSnakeEnv(spec)
        ep = run_episode(
            args.url,
            env,
            seed=200 + i,
            policy_question=POLICY_QUESTION,
            episode_id=f"snake-{i + 1}",
        )
        ep["spec"] = spec
        results.append(ep)
        env.close()
        print(
            f"[Snake {i + 1}/{args.snake_episodes}] size={spec['size']} target_food={spec['target_food']} "
            f"seed={200 + i} -> success={ep['success']} outcome={ep['outcome']} "
            f"food={ep['metrics']['food_collected']}/{spec['target_food']} "
            f"steps={ep['metrics']['physical_steps']} calls={ep['model_calls']} avg={ep['avg_decision_ms']}ms",
            flush=True,
        )

    summary = {}
    for task in ("maze", "snake"):
        group = [r for r in results if r["task"] == task]
        if group:
            all_calls = sum(r["model_calls"] for r in group)
            total_s = sum(r["total_inference_s"] for r in group)
            summary[task] = {
                "episodes": len(group),
                "successes": sum(r["success"] for r in group),
                "success_rate": round(sum(r["success"] for r in group) / len(group), 4),
                "total_model_calls": all_calls,
                "avg_decision_ms": round((total_s * 1000.0) / max(all_calls, 1), 1),
            }

    payload_out = {"url": args.url, "summary": summary, "episodes": results}
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(payload_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print("\nSummary:", json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
