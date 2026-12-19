#!/usr/bin/env python3
"""Action Chunking 与推理延迟抖动微实验：量化同步执行下的控制周期退化与有效频率。"""

from __future__ import annotations

import argparse
import pathlib
import time

import numpy as np
from lerobot.envs.factory import make_env, make_env_config


def run_trial(env, total_steps: int, infer_ms: float, chunk_size: int) -> dict:
    """在同步控制循环中注入固定模型推理耗时，测量真实控制周期与吞吐。"""
    env.reset(seed=7)
    step_lat_ms: list[float] = []
    infer_calls = 0

    t_wall_start = time.perf_counter()
    for idx in range(total_steps):
        t0 = time.perf_counter()
        if idx % chunk_size == 0:
            infer_calls += 1
            if infer_ms > 0:
                time.sleep(infer_ms / 1000.0)
            chunk_actions = [env.action_space.sample() for _ in range(chunk_size)]
        action = chunk_actions[idx % chunk_size]
        _, _, terminated, truncated, _ = env.step(action)
        step_lat_ms.append((time.perf_counter() - t0) * 1000.0)
        if bool(np.any(terminated)) or bool(np.any(truncated)):
            env.reset(seed=7)

    wall_s = time.perf_counter() - t_wall_start
    arr = np.array(step_lat_ms, dtype=np.float64)
    return {
        "infer_ms": infer_ms,
        "chunk_size": chunk_size,
        "infer_calls": infer_calls,
        "eff_hz": total_steps / wall_s,
        "p50_ms": float(np.percentile(arr, 50)),
        "p95_ms": float(np.percentile(arr, 95)),
        "p99_ms": float(np.percentile(arr, 99)),
        "max_ms": float(np.max(arr)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Action Chunking vs inference latency")
    parser.add_argument("--env", default="aloha", choices=["aloha", "pusht", "metaworld"])
    parser.add_argument("--steps", type=int, default=40)
    parser.add_argument(
        "--out", type=pathlib.Path, default=pathlib.Path(".local/latency-report.md")
    )
    args = parser.parse_args()

    cfg = (
        make_env_config(args.env, task="pick-place-v3")
        if args.env == "metaworld"
        else make_env_config(args.env)
    )
    envs = make_env(cfg, n_envs=1)
    env = next(iter(next(iter(envs.values())).values()))

    # 覆盖 0ms(基线) / 40ms(量化端侧) / 120ms(7B VLM) 与 chunk=1 / 10 / 25
    configs = [
        (0.0, 1),
        (40.0, 1),
        (40.0, 10),
        (120.0, 1),
        (120.0, 10),
        (120.0, 20),
    ]
    rows = [run_trial(env, args.steps, infer_ms, chunk) for infer_ms, chunk in configs]
    env.close()

    lines = [
        f"# Action Chunking 与推理延迟抖动实测（env=`{args.env}`, steps={args.steps}）",
        "",
        "> 同步闭环下，增大 `chunk_size` 可显著摊薄平均控制频率（`eff_hz`），"
        "但 chunk 边界步依然存在与单次推理等价的 `max_ms / P99` 卡顿尖峰——"
        "这正是工业界必须引入异步实时分块（RTC）隐藏推理延迟的物理原因。",
        "",
        "| 模拟推理耗时 (ms) | Chunk 长度 | 推理次数 | 有效控制频率 (Hz) | 单步 P50 (ms) | 单步 P95 (ms) | 单步 Max/边界尖峰 (ms) |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| {r['infer_ms']:.0f} | {r['chunk_size']} | {r['infer_calls']} | "
            f"{r['eff_hz']:.1f} | {r['p50_ms']:.2f} | {r['p95_ms']:.2f} | {r['max_ms']:.2f} |"
        )

    report = "\n".join(lines) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Saved report -> {args.out}")


if __name__ == "__main__":
    main()
