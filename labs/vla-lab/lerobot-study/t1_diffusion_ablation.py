#!/usr/bin/env python3
"""Diffusion Policy 受控消融与录像脚本（专题 #1）。

在固定随机种子上评估：
1. 去噪调度器 × 推理步数（DDPM vs DDIM）的延迟-成功率帕累托权衡；
2. Action Chunk 执行视野（n_action_steps）的倒 U 型控制权衡；
3. 可选使用原生 ``gym_pusht`` 渲染 384×384 对比回放 MP4（绕过纯关键点模式无 RGB 观测限制）。
"""

from __future__ import annotations

import argparse
import json
import time
from collections import deque
from pathlib import Path

import gym_pusht  # noqa: F401
import gymnasium as gym
import numpy as np
import torch
from diffusers.schedulers.scheduling_ddim import DDIMScheduler
from diffusers.schedulers.scheduling_ddpm import DDPMScheduler
from lerobot.configs import PreTrainedConfig
from lerobot.envs import (
    PushtEnvConfig,
    close_envs,
    make_env,
    make_env_pre_post_processors,
    prepare_canonical_observation,
    preprocess_observation,
)
from lerobot.policies import make_policy, make_pre_post_processors
from lerobot.utils.constants import ACTION
from lerobot.utils.io_utils import write_video


def resolve_device(requested: str) -> torch.device:
    """按优先级解析推理设备（auto -> cuda > mps > cpu）。"""
    if requested != "auto":
        return torch.device(requested)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def sync_device(device: torch.device) -> None:
    if device.type == "cuda":
        torch.cuda.synchronize()
    elif device.type == "mps":
        torch.mps.synchronize()


def build_scheduler(policy, scheduler_type: str):
    cfg = policy.config
    kwargs = {
        "num_train_timesteps": cfg.num_train_timesteps,
        "beta_start": cfg.beta_start,
        "beta_end": cfg.beta_end,
        "beta_schedule": cfg.beta_schedule,
        "clip_sample": cfg.clip_sample,
        "clip_sample_range": cfg.clip_sample_range,
        "prediction_type": cfg.prediction_type,
    }
    if scheduler_type == "DDPM":
        return DDPMScheduler(**kwargs)
    if scheduler_type == "DDIM":
        return DDIMScheduler(**kwargs)
    raise ValueError(f"Unsupported scheduler_type: {scheduler_type}")


def bench_single_chunk_ms(
    policy,
    sample_obs: dict[str, torch.Tensor],
    device: torch.device,
    warmup: int = 2,
    iters: int = 6,
) -> float:
    """测量 batch_size=1 单机器人场景下的单次 Action Chunk 推理延迟（ms）。"""
    policy.reset()
    with torch.inference_mode():
        for _ in range(warmup):
            policy._queues[ACTION].clear()
            policy.select_action(sample_obs)
        sync_device(device)
        t0 = time.perf_counter()
        for _ in range(iters):
            policy._queues[ACTION].clear()
            policy.select_action(sample_obs)
        sync_device(device)
        dt_ms = (time.perf_counter() - t0) / iters * 1000.0
    policy.reset()
    return dt_ms


def extract_step_success(info: dict, n_envs: int) -> np.ndarray:
    if "final_info" in info:
        final_info = info["final_info"]
        if isinstance(final_info, dict):
            return np.asarray(final_info.get("is_success", [False] * n_envs), dtype=bool)
        return np.array(
            [
                bool(item.get("is_success", False)) if isinstance(item, dict) else False
                for item in final_info
            ],
            dtype=bool,
        )
    if "is_success" in info:
        return np.asarray(info["is_success"], dtype=bool)
    return np.zeros(n_envs, dtype=bool)


def eval_arm(
    env,
    policy,
    env_pre,
    env_post,
    pre,
    post,
    seeds: list[int],
    scheduler_type: str,
    num_inference_steps: int,
    n_action_steps: int,
    sample_obs_b1: dict[str, torch.Tensor],
    device: torch.device,
) -> dict:
    """在固定种子组上运行单个消融臂并输出准确率与延迟指标。"""
    policy.diffusion.noise_scheduler = build_scheduler(policy, scheduler_type)
    policy.diffusion.num_inference_steps = num_inference_steps
    policy.config.n_action_steps = n_action_steps
    policy.reset()
    policy._queues[ACTION] = deque(maxlen=n_action_steps)

    chunk_ms = bench_single_chunk_ms(policy, sample_obs_b1, device)

    torch.manual_seed(1000)
    policy.reset()
    policy._queues[ACTION] = deque(maxlen=n_action_steps)
    pre.reset()
    post.reset()

    obs, _ = env.reset(seed=seeds)
    n_envs = env.num_envs
    done = np.zeros(n_envs, dtype=bool)
    success = np.zeros(n_envs, dtype=bool)
    max_reward = np.zeros(n_envs, dtype=np.float64)
    sum_reward = np.zeros(n_envs, dtype=np.float64)
    ep_steps = np.zeros(n_envs, dtype=np.int64)
    model_calls = 0

    prep_obs = (
        prepare_canonical_observation
        if env.metadata.get("canonical_observations", False)
        else preprocess_observation
    )
    max_steps = env.call("_max_episode_steps")[0]
    t0 = time.perf_counter()
    step = 0
    while not np.all(done) and step < max_steps:
        obs_t = pre(env_pre(prep_obs(obs)))
        if len(policy._queues[ACTION]) == 0:
            model_calls += 1
        with torch.inference_mode():
            action = policy.select_action(obs_t)
        action = env_post({ACTION: post(action)})[ACTION]
        obs, reward, terminated, truncated, info = env.step(action.to("cpu").numpy())

        step_succ = extract_step_success(info, n_envs)
        active = ~done
        reward_arr = np.asarray(reward, dtype=np.float64)
        sum_reward[active] += reward_arr[active]
        max_reward[active] = np.maximum(max_reward[active], reward_arr[active])
        success[active] |= step_succ[active]
        ep_steps[active] += 1
        done |= np.asarray(terminated, dtype=bool) | np.asarray(truncated, dtype=bool)
        step += 1

    wall_s = time.perf_counter() - t0
    calls_per_ep = np.ceil(ep_steps / n_action_steps)
    amortized_ms = chunk_ms / n_action_steps
    res = {
        "scheduler": scheduler_type,
        "num_inference_steps": num_inference_steps,
        "n_action_steps": n_action_steps,
        "n_episodes": n_envs,
        "n_success": int(success.sum()),
        "pc_success": float(success.mean() * 100.0),
        "avg_max_reward": float(max_reward.mean()),
        "avg_sum_reward": float(sum_reward.mean()),
        "avg_steps": float(ep_steps.mean()),
        "avg_model_calls_per_ep": float(calls_per_ep.mean()),
        "batch_model_calls": int(model_calls),
        "single_chunk_ms": round(chunk_ms, 2),
        "amortized_step_ms": round(amortized_ms, 2),
        "max_control_hz": round(1000.0 / amortized_ms, 1),
        "wall_s": round(wall_s, 2),
    }
    print(
        f"[{scheduler_type:4s} steps={num_inference_steps:3d} chunk={n_action_steps:2d}] "
        f"succ={res['pc_success']:5.1f}% ({res['n_success']:2d}/{n_envs}) "
        f"maxR={res['avg_max_reward']:.3f} avgSteps={res['avg_steps']:5.1f} "
        f"calls/ep={res['avg_model_calls_per_ep']:5.1f} "
        f"chunk={res['single_chunk_ms']:6.1f}ms amort={res['amortized_step_ms']:5.2f}ms "
        f"(wall={res['wall_s']:.1f}s)",
        flush=True,
    )
    return res


def record_videos(
    policy,
    pre,
    post,
    video_dir: Path,
    seeds: list[int],
    scheduler_type: str = "DDIM",
    num_inference_steps: int = 10,
    n_action_steps: int = 8,
) -> list[dict]:
    """用原生 gym_pusht 渲染 384×384 对比回放 MP4（纯关键点模式亦可录屏）。"""
    video_dir.mkdir(parents=True, exist_ok=True)
    policy.diffusion.noise_scheduler = build_scheduler(policy, scheduler_type)
    policy.diffusion.num_inference_steps = num_inference_steps
    policy.config.n_action_steps = n_action_steps

    records: list[dict] = []
    for seed in seeds:
        torch.manual_seed(1000)
        env = gym.make(
            "gym_pusht/PushT-v0",
            obs_type="environment_state_agent_pos",
            render_mode="rgb_array",
            max_episode_steps=300,
        )
        obs, _ = env.reset(seed=seed)
        policy.reset()
        policy._queues[ACTION] = deque(maxlen=n_action_steps)
        pre.reset()
        post.reset()

        frames = [env.render()]
        sum_r, max_r, succ = 0.0, 0.0, False
        steps_taken = 0
        for step in range(300):
            batch = pre(
                {
                    "observation.state": torch.from_numpy(obs["agent_pos"]).float().unsqueeze(0),
                    "observation.environment_state": (
                        torch.from_numpy(obs["environment_state"]).float().unsqueeze(0)
                    ),
                }
            )
            with torch.inference_mode():
                act = post(policy.select_action(batch)).cpu().numpy()[0]
            obs, reward, term, trunc, info = env.step(act)
            frames.append(env.render())
            sum_r += float(reward)
            max_r = max(max_r, float(reward))
            steps_taken = step + 1
            if info.get("is_success", False):
                succ = True
            if term or trunc:
                break
        env.close()

        tag = "PASS" if succ else "NEAR"
        vpath = video_dir / f"eval_seed_{seed}_{tag}.mp4"
        write_video(str(vpath), np.stack(frames), fps=10)
        rec = {
            "seed": seed,
            "steps": steps_taken,
            "max_reward": round(max_r, 4),
            "sum_reward": round(sum_r, 2),
            "success": succ,
            "video": str(vpath),
        }
        records.append(rec)
        print(rec, flush=True)
    return records


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run PushT DiffusionPolicy denoising/chunk ablations"
    )
    parser.add_argument(
        "--ckpt",
        type=Path,
        default=Path(".local/topic01/checkpoints/pretrained_model"),
        help="Path to pretrained_model directory",
    )
    parser.add_argument("--episodes", type=int, default=20, help="Fixed PushT seeds for ablation")
    parser.add_argument(
        "--device", type=str, default="auto", choices=["auto", "mps", "cuda", "cpu"]
    )
    parser.add_argument("--out", type=Path, default=Path(".local/topic01/ablation.json"))
    parser.add_argument(
        "--record-videos", action="store_true", help="Only render MP4 replay videos"
    )
    parser.add_argument("--video-episodes", type=int, default=6)
    parser.add_argument("--video-dir", type=Path, default=Path(".local/topic01/videos"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.ckpt.is_dir():
        raise FileNotFoundError(
            f"Checkpoint not found: {args.ckpt} (run 'make lerobot-train' first)"
        )

    device = resolve_device(args.device)
    policy_cfg = PreTrainedConfig.from_pretrained(args.ckpt)
    policy_cfg.pretrained_path = args.ckpt
    policy_cfg.device = device.type

    env_cfg = PushtEnvConfig(obs_type="environment_state_agent_pos", episode_length=300)
    policy = make_policy(cfg=policy_cfg, env_cfg=env_cfg)
    policy.eval()
    pre, post = make_pre_post_processors(
        policy_cfg=policy_cfg,
        pretrained_path=args.ckpt,
        preprocessor_overrides={"device_processor": {"device": device.type}},
    )

    if args.record_videos:
        seeds = list(range(1000, 1000 + args.video_episodes))
        recs = record_videos(policy, pre, post, args.video_dir, seeds)
        summary_path = args.video_dir.parent / "video_eval_info.json"
        summary_path.write_text(json.dumps(recs, indent=2) + "\n", encoding="utf-8")
        print(f"Saved video summary -> {summary_path}")
        return

    seeds = list(range(1000, 1000 + args.episodes))
    envs = make_env(env_cfg, n_envs=args.episodes, use_async_envs=False)
    env = next(e for tasks in envs.values() for e in tasks.values())
    env_pre, env_post = make_env_pre_post_processors(env_cfg=env_cfg, policy_cfg=policy_cfg)

    total_params = sum(p.numel() for p in policy.parameters())
    meta = {
        "ckpt_dir": str(args.ckpt),
        "obs_type": "environment_state_agent_pos",
        "device": device.type,
        "horizon": policy.config.horizon,
        "n_obs_steps": policy.config.n_obs_steps,
        "default_n_action_steps": policy.config.n_action_steps,
        "default_scheduler": policy.config.noise_scheduler_type,
        "num_train_timesteps": policy.config.num_train_timesteps,
        "down_dims": list(policy.config.down_dims),
        "total_params": total_params,
        "n_episodes": args.episodes,
        "seeds": seeds,
    }

    prep_obs = (
        prepare_canonical_observation
        if env.metadata.get("canonical_observations", False)
        else preprocess_observation
    )
    obs_raw, _ = env.reset(seed=seeds)
    obs_b1 = {k: v[:1] if isinstance(v, np.ndarray) else v for k, v in obs_raw.items()}
    sample_obs_b1 = pre(env_pre(prep_obs(obs_b1)))

    default_chunk = meta["default_n_action_steps"]
    max_chunk = meta["horizon"] - meta["n_obs_steps"] + 1

    print("\n=== GROUP 1: Scheduler & Denoising Steps Ablation ===", flush=True)
    group1 = [
        eval_arm(
            env,
            policy,
            env_pre,
            env_post,
            pre,
            post,
            seeds,
            sched,
            steps,
            default_chunk,
            sample_obs_b1,
            device,
        )
        for sched, steps in [
            ("DDPM", 100),
            ("DDPM", 50),
            ("DDPM", 20),
            ("DDPM", 10),
            ("DDPM", 5),
            ("DDIM", 50),
            ("DDIM", 20),
            ("DDIM", 10),
            ("DDIM", 5),
            ("DDIM", 2),
        ]
    ]

    print("\n=== GROUP 2: Action Chunk Execution Horizon (n_action_steps) Ablation ===", flush=True)
    group2 = [
        eval_arm(
            env,
            policy,
            env_pre,
            env_post,
            pre,
            post,
            seeds,
            "DDIM",
            10,
            chunk,
            sample_obs_b1,
            device,
        )
        for chunk in [1, 2, 4, 8, 12, 15]
        if chunk <= max_chunk
    ]

    close_envs(envs)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": meta,
        "group1_denoising": group1,
        "group2_chunk_horizon": group2,
    }
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved ablation results -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
