#!/usr/bin/env python3
"""PushT Keypoints Flow Matching 同底座对照训练脚本（专题 #2）。

严格控制变量对齐专题 #1（``t1_diffusion_train.py``）：
- 相同的 ``4.22M`` 1D-UNet 底座（``down_dims=(64,128,256)``、``n_obs_steps=2``、``horizon=16``、``n_action_steps=8``）
- 相同的数据集与归一化（``lerobot/pusht_keypoints`` 24,208 窗口，补齐 ``ENV: MIN_MAX``）
- 相同的优化器、学习率余弦退火、EMA 衰减与总步数（7,000 steps / ``batch_size=128``）
- **唯一变更变量**：以 LeRobot 官方 ``flow_matching`` 原语（``NOISE_AT_ONE`` + ``Beta(1.5, 1.0)`` +
  速度场回归 + ``euler_integrate``）替换 DDPM 噪声调度与 ``epsilon`` 预测。
"""

from __future__ import annotations

import argparse
import copy
import json
import time
from pathlib import Path

import numpy as np
import torch
from fm_runtime import (
    FlowMatchingPolicyAdapter,
    compute_flow_matching_loss,
    save_flow_matching_meta,
)
from lerobot.configs import FeatureType, NormalizationMode
from lerobot.datasets import LeRobotDatasetMetadata
from lerobot.envs import (
    PushtEnvConfig,
    close_envs,
    make_env,
    make_env_pre_post_processors,
    prepare_canonical_observation,
    preprocess_observation,
)
from lerobot.policies import make_pre_post_processors
from lerobot.policies.common.flow_matching import FlowConvention
from lerobot.policies.diffusion import DiffusionConfig, DiffusionPolicy
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STATE
from lerobot.utils.feature_utils import dataset_to_policy_features
from t1_diffusion_train import (
    extract_step_success,
    load_keypoint_windows,
    resolve_cached_dataset_root,
    resolve_device,
    sync_device,
)


@torch.no_grad()
def quick_eval_fm(
    policy: DiffusionPolicy,
    pre,
    post,
    env,
    env_pre,
    env_post,
    seeds: list[int],
    *,
    euler_steps: int = 10,
    time_scale: float = 100.0,
    convention: FlowConvention = FlowConvention.NOISE_AT_ONE,
) -> dict[str, float | int]:
    """用确定性前向欧拉积分评估中间 EMA Checkpoint 在固定种子上的表现。"""
    was_train = policy.training
    policy.eval()

    adapter = FlowMatchingPolicyAdapter(
        policy,
        num_inference_steps=euler_steps,
        time_scale=time_scale,
        convention=convention,
    )
    torch.manual_seed(1000)
    adapter.reset()
    pre.reset()
    post.reset()

    obs, _ = env.reset(seed=seeds)
    n_envs = env.num_envs
    done = np.zeros(n_envs, dtype=bool)
    succ = np.zeros(n_envs, dtype=bool)
    max_r = np.zeros(n_envs, dtype=np.float64)
    ep_steps = np.zeros(n_envs, dtype=np.int64)

    prep_obs = (
        prepare_canonical_observation
        if env.metadata.get("canonical_observations", False)
        else preprocess_observation
    )
    step = 0
    while not np.all(done) and step < 300:
        obs_t = pre(env_pre(prep_obs(obs)))
        action = env_post({ACTION: post(adapter.select_action(obs_t))})[ACTION]
        obs, reward, terminated, truncated, info = env.step(action.to("cpu").numpy())
        s_step = extract_step_success(info, n_envs)
        active = ~done
        max_r[active] = np.maximum(max_r[active], np.asarray(reward, dtype=np.float64)[active])
        succ[active] |= s_step[active]
        ep_steps[active] += 1
        done |= np.asarray(terminated, dtype=bool) | np.asarray(truncated, dtype=bool)
        step += 1

    policy.train(was_train)
    return {
        "pc_success": float(succ.mean() * 100.0),
        "n_success": int(succ.sum()),
        "avg_max_reward": float(max_r.mean()),
        "avg_steps": float(ep_steps.mean()),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Train same-backbone Flow Matching Policy on PushT keypoints"
    )
    parser.add_argument("--steps", type=int, default=7000, help="Total training steps")
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--down-dims", type=str, default="64,128,256")
    parser.add_argument(
        "--time-dist",
        type=str,
        default="beta",
        choices=["beta", "uniform"],
        help="Timestep sampling distribution (beta matches SmolVLA/pi0.5)",
    )
    parser.add_argument(
        "--time-scale",
        type=float,
        default=100.0,
        help="Scale factor mapping t in [0, 1] into DiffusionSinusoidalPosEmb range",
    )
    parser.add_argument(
        "--eval-euler-steps",
        type=int,
        default=10,
        help="Euler steps used for periodic quick_eval during training",
    )
    parser.add_argument(
        "--device", type=str, default="auto", choices=["auto", "mps", "cuda", "cpu"]
    )
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--eval-episodes", type=int, default=10)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(".local/topic02_fm/checkpoints/pretrained_model"),
    )
    parser.add_argument(
        "--curve-out",
        type=Path,
        default=Path(".local/topic02_fm/train_curve.json"),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = resolve_device(args.device)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.curve_out.parent.mkdir(parents=True, exist_ok=True)

    convention = FlowConvention.NOISE_AT_ONE
    t_load0 = time.perf_counter()
    meta = LeRobotDatasetMetadata(
        "lerobot/pusht_keypoints",
        root=resolve_cached_dataset_root("lerobot/pusht_keypoints"),
    )
    env_cfg = PushtEnvConfig(obs_type="environment_state_agent_pos", episode_length=300)

    features = dataset_to_policy_features(meta.features)
    output_features = {k: v for k, v in features.items() if v.type is FeatureType.ACTION}
    input_features = {k: v for k, v in features.items() if k not in output_features}
    norm_map = {
        "VISUAL": NormalizationMode.MEAN_STD,
        "STATE": NormalizationMode.MIN_MAX,
        "ENV": NormalizationMode.MIN_MAX,
        "ACTION": NormalizationMode.MIN_MAX,
    }

    down_dims = tuple(int(x.strip()) for x in args.down_dims.split(",") if x.strip())
    cfg = DiffusionConfig(
        input_features=input_features,
        output_features=output_features,
        normalization_mapping=norm_map,
        n_obs_steps=2,
        horizon=16,
        n_action_steps=8,
        down_dims=down_dims,
        diffusion_step_embed_dim=64,
        noise_scheduler_type="DDPM",
        num_train_timesteps=100,
        device=device.type,
    )
    policy = DiffusionPolicy(cfg).to(device)
    pre, post = make_pre_post_processors(cfg, dataset_stats=meta.stats)
    ema_policy = copy.deepcopy(policy).eval()

    total_params = sum(p.numel() for p in policy.parameters())
    obs_s, obs_e, acts, pads = load_keypoint_windows(meta, cfg.n_obs_steps, cfg.horizon)
    n_samples = len(obs_s)
    print(
        f"Loaded {n_samples} windows in {time.perf_counter() - t_load0:.2f}s "
        f"(device={device.type}, params={total_params:,}, "
        f"time_dist={args.time_dist}, time_scale={args.time_scale})"
    )

    norm_s, norm_e, norm_a = [], [], []
    for i in range(0, n_samples, 2048):
        chunk = pre(
            {
                OBS_STATE: obs_s[i : i + 2048],
                OBS_ENV_STATE: obs_e[i : i + 2048],
                ACTION: acts[i : i + 2048],
            }
        )
        norm_s.append(chunk[OBS_STATE].cpu())
        norm_e.append(chunk[OBS_ENV_STATE].cpu())
        norm_a.append(chunk[ACTION].cpu())

    all_s = torch.cat(norm_s).to(device)
    all_e = torch.cat(norm_e).to(device)
    all_a = torch.cat(norm_a).to(device)
    all_pad = pads.to(device)
    print(
        "Normalized ranges: "
        f"state=[{all_s.min().item():.2f}, {all_s.max().item():.2f}] "
        f"env=[{all_e.min().item():.2f}, {all_e.max().item():.2f}] "
        f"action=[{all_a.min().item():.2f}, {all_a.max().item():.2f}]",
        flush=True,
    )

    eval_seeds = list(range(1000, 1000 + args.eval_episodes))
    envs = make_env(env_cfg, n_envs=args.eval_episodes, use_async_envs=False)
    env = next(e for tasks in envs.values() for e in tasks.values())
    env_pre, env_post = make_env_pre_post_processors(env_cfg=env_cfg, policy_cfg=cfg)

    optimizer = torch.optim.AdamW(
        policy.parameters(), lr=args.lr, betas=(0.95, 0.999), weight_decay=1e-6
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=args.steps, eta_min=5e-6
    )
    eval_points = {p for p in (100, 500, 1000, 2000, 3000, 5000, args.steps) if p <= args.steps}

    curve: list[dict[str, float | int]] = []
    t_train0 = time.perf_counter()
    policy.train()

    for step in range(1, args.steps + 1):
        idx = torch.randint(0, n_samples, (args.batch_size,), device=device)
        batch = {
            OBS_STATE: all_s[idx],
            OBS_ENV_STATE: all_e[idx],
            ACTION: all_a[idx],
            "action_is_pad": all_pad[idx],
        }
        loss = compute_flow_matching_loss(
            policy,
            batch,
            convention=convention,
            time_scale=args.time_scale,
            time_dist=args.time_dist,
        )
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(policy.parameters(), 10.0)
        optimizer.step()
        scheduler.step()

        decay = min(0.995, (1 + step) / (10 + step))
        with torch.no_grad():
            for p_ema, param in zip(ema_policy.parameters(), policy.parameters(), strict=True):
                p_ema.lerp_(param, 1.0 - decay)

        if step in eval_points:
            sync_device(device)
            elapsed = time.perf_counter() - t_train0
            ev = quick_eval_fm(
                ema_policy,
                pre,
                post,
                env,
                env_pre,
                env_post,
                eval_seeds,
                euler_steps=args.eval_euler_steps,
                time_scale=args.time_scale,
                convention=convention,
            )
            rec = {
                "step": step,
                "epochs": round(step * args.batch_size / n_samples, 1),
                "loss": round(float(loss.item()), 4),
                "lr": round(float(scheduler.get_last_lr()[0]), 6),
                "elapsed_s": round(elapsed, 1),
                "steps_per_s": round(step / elapsed, 1),
                **ev,
            }
            curve.append(rec)
            print(
                f"step={step:4d} (epch={rec['epochs']:4.1f}) v_loss={rec['loss']:.4f} "
                f"speed={rec['steps_per_s']:5.1f} step/s | "
                f"eval({args.eval_episodes}ep FM-{args.eval_euler_steps}): "
                f"succ={ev['pc_success']:5.1f}% ({ev['n_success']:2d}/{args.eval_episodes}) "
                f"maxR={ev['avg_max_reward']:.3f} avgSteps={ev['avg_steps']:5.1f}",
                flush=True,
            )

    close_envs(envs)
    ema_policy.save_pretrained(args.out_dir)
    pre.save_pretrained(args.out_dir)
    post.save_pretrained(args.out_dir)
    save_flow_matching_meta(
        args.out_dir,
        {
            "algorithm": "flow_matching",
            "convention": convention.value,
            "time_dist": args.time_dist,
            "beta_alpha": 1.5 if args.time_dist == "beta" else None,
            "beta_beta": 1.0 if args.time_dist == "beta" else None,
            "time_scale": args.time_scale,
            "steps": args.steps,
            "batch_size": args.batch_size,
            "lr": args.lr,
            "total_params": total_params,
        },
    )
    args.curve_out.write_text(json.dumps(curve, indent=2) + "\n", encoding="utf-8")
    print(f"Saved Flow Matching EMA checkpoint -> {args.out_dir} (curve -> {args.curve_out})")


if __name__ == "__main__":
    main()
