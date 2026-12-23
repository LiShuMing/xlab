#!/usr/bin/env python3
"""PushT Keypoints Diffusion Policy 快速显存缓存训练脚本（专题 #1）。

消除单线程 Parquet ``__getitem__`` 瓶颈，复用官方 ``DiffusionPolicy`` 与
``PolicyProcessorPipeline``，产出标准 LeRobot ``pretrained_model`` 目录，
并支持通过 ``--no-env-norm`` 复现 ``FeatureType.ENV`` 漏归一化对照组。
"""

from __future__ import annotations

import argparse
import copy
import json
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
from diffusers.schedulers.scheduling_ddim import DDIMScheduler
from lerobot.configs import FeatureType, NormalizationMode, PreTrainedConfig
from lerobot.datasets import LeRobotDatasetMetadata
from lerobot.envs import (
    PushtEnvConfig,
    close_envs,
    make_env,
    make_env_pre_post_processors,
    prepare_canonical_observation,
    preprocess_observation,
)
from lerobot.policies import make_policy, make_pre_post_processors
from lerobot.policies.diffusion import DiffusionConfig, DiffusionPolicy
from lerobot.utils.constants import ACTION, HF_LEROBOT_HUB_CACHE, OBS_ENV_STATE, OBS_STATE
from lerobot.utils.feature_utils import dataset_to_policy_features


def resolve_device(requested: str) -> torch.device:
    """按优先级解析训练设备（auto -> cuda > mps > cpu）。"""
    if requested != "auto":
        return torch.device(requested)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def sync_device(device: torch.device) -> None:
    """在计时点同步异步加速器队列。"""
    if device.type == "cuda":
        torch.cuda.synchronize()
    elif device.type == "mps":
        torch.mps.synchronize()


def resolve_cached_dataset_root(repo_id: str) -> Path | None:
    """优先复用本地 ``HF_LEROBOT_HUB_CACHE`` 快照，避免离线/弱网环境卡死在 Hub 元数据探测。"""
    snapshots_dir = HF_LEROBOT_HUB_CACHE / f"datasets--{repo_id.replace('/', '--')}" / "snapshots"
    if not snapshots_dir.is_dir():
        return None
    candidates = [
        p
        for p in snapshots_dir.iterdir()
        if p.is_dir() and (p / "meta" / "info.json").is_file() and (p / "data").is_dir()
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def load_keypoint_windows(
    meta: LeRobotDatasetMetadata,
    n_obs_steps: int,
    horizon: int,
    drop_n_last_frames: int = 7,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """从本地缓存 Parquet 一次性构建全部有效滑动窗口张量。"""
    data_files = sorted((meta.root / "data").glob("**/*.parquet"))
    table = pa.concat_tables([pq.read_table(path) for path in data_files])
    ep_idx = table["episode_index"].to_numpy()
    state = np.stack(table["observation.state"].to_pylist()).astype(np.float32)
    env_state = np.stack(table["observation.environment_state"].to_pylist()).astype(np.float32)
    action = np.stack(table["action"].to_pylist()).astype(np.float32)

    obs_s_list: list[np.ndarray] = []
    obs_e_list: list[np.ndarray] = []
    act_list: list[np.ndarray] = []
    pad_list: list[list[bool]] = []

    for ep in np.unique(ep_idx):
        idx = np.where(ep_idx == ep)[0]
        ep_len = len(idx)
        s_ep, e_ep, a_ep = state[idx], env_state[idx], action[idx]
        end_t = max(1, ep_len - drop_n_last_frames)
        for t in range(end_t):
            obs_idx = [max(0, t + d) for d in range(-(n_obs_steps - 1), 1)]
            act_raw = [t + d for d in range(-(n_obs_steps - 1), horizon - (n_obs_steps - 1))]
            act_idx = [min(ep_len - 1, max(0, i)) for i in act_raw]
            act_pad = [i < 0 or i >= ep_len for i in act_raw]
            obs_s_list.append(s_ep[obs_idx])
            obs_e_list.append(e_ep[obs_idx])
            act_list.append(a_ep[act_idx])
            pad_list.append(act_pad)

    return (
        torch.from_numpy(np.stack(obs_s_list)),
        torch.from_numpy(np.stack(obs_e_list)),
        torch.from_numpy(np.stack(act_list)),
        torch.tensor(pad_list, dtype=torch.bool),
    )


def extract_step_success(info: dict, n_envs: int) -> np.ndarray:
    """兼容 Gymnasium VectorEnv 不同版本的 ``is_success`` 提取逻辑。"""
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


@torch.no_grad()
def quick_eval(
    policy: DiffusionPolicy,
    pre,
    post,
    env,
    env_pre,
    env_post,
    seeds: list[int],
    ddim_steps: int = 15,
) -> dict[str, float | int]:
    """使用确定性 DDIM 快速评估中间 Checkpoint 在固定种子上的表现。"""
    was_train = policy.training
    orig_sched = policy.diffusion.noise_scheduler
    orig_steps = policy.diffusion.num_inference_steps

    cfg = policy.config
    policy.diffusion.noise_scheduler = DDIMScheduler(
        num_train_timesteps=cfg.num_train_timesteps,
        beta_start=cfg.beta_start,
        beta_end=cfg.beta_end,
        beta_schedule=cfg.beta_schedule,
        clip_sample=cfg.clip_sample,
        clip_sample_range=cfg.clip_sample_range,
        prediction_type=cfg.prediction_type,
    )
    policy.diffusion.num_inference_steps = ddim_steps
    policy.eval()
    policy.reset()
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
        action = env_post({ACTION: post(policy.select_action(obs_t))})[ACTION]
        obs, reward, terminated, truncated, info = env.step(action.to("cpu").numpy())
        s_step = extract_step_success(info, n_envs)
        active = ~done
        max_r[active] = np.maximum(max_r[active], np.asarray(reward, dtype=np.float64)[active])
        succ[active] |= s_step[active]
        ep_steps[active] += 1
        done |= np.asarray(terminated, dtype=bool) | np.asarray(truncated, dtype=bool)
        step += 1

    policy.diffusion.noise_scheduler = orig_sched
    policy.diffusion.num_inference_steps = orig_steps
    policy.train(was_train)
    return {
        "pc_success": float(succ.mean() * 100.0),
        "n_success": int(succ.sum()),
        "avg_max_reward": float(max_r.mean()),
        "avg_steps": float(ep_steps.mean()),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Train PushT keypoints DiffusionPolicy on MPS/CUDA/CPU"
    )
    parser.add_argument("--steps", type=int, default=7000, help="Total training steps")
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--down-dims", type=str, default="64,128,256")
    parser.add_argument(
        "--device", type=str, default="auto", choices=["auto", "mps", "cuda", "cpu"]
    )
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--eval-episodes", type=int, default=10)
    parser.add_argument(
        "--no-env-norm",
        action="store_true",
        help="Omit ENV from normalization_mapping to reproduce the FiLM unnormalized-input bug",
    )
    parser.add_argument(
        "--resume-from", type=Path, default=None, help="Optional pretrained_model dir"
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(".local/topic01/checkpoints/pretrained_model"),
    )
    parser.add_argument(
        "--curve-out",
        type=Path,
        default=Path(".local/topic01/train_curve.json"),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = resolve_device(args.device)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.curve_out.parent.mkdir(parents=True, exist_ok=True)

    t_load0 = time.perf_counter()
    meta = LeRobotDatasetMetadata(
        "lerobot/pusht_keypoints",
        root=resolve_cached_dataset_root("lerobot/pusht_keypoints"),
    )
    env_cfg = PushtEnvConfig(obs_type="environment_state_agent_pos", episode_length=300)

    if args.resume_from is not None:
        cfg = PreTrainedConfig.from_pretrained(args.resume_from)
        cfg.pretrained_path = args.resume_from
        cfg.device = device.type
        policy = make_policy(cfg=cfg, env_cfg=env_cfg).to(device)
        pre, post = make_pre_post_processors(
            policy_cfg=cfg,
            pretrained_path=args.resume_from,
            preprocessor_overrides={"device_processor": {"device": device.type}},
        )
    else:
        features = dataset_to_policy_features(meta.features)
        output_features = {k: v for k, v in features.items() if v.type is FeatureType.ACTION}
        input_features = {k: v for k, v in features.items() if k not in output_features}
        norm_map = {
            "VISUAL": NormalizationMode.MEAN_STD,
            "STATE": NormalizationMode.MIN_MAX,
            "ACTION": NormalizationMode.MIN_MAX,
        }
        if not args.no_env_norm:
            norm_map["ENV"] = NormalizationMode.MIN_MAX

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
    obs_s, obs_e, acts, pads = load_keypoint_windows(meta, cfg.n_obs_steps, cfg.horizon)
    n_samples = len(obs_s)
    print(
        f"Loaded {n_samples} windows in {time.perf_counter() - t_load0:.2f}s (device={device.type})"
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
        loss, _ = policy.forward(batch)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(policy.parameters(), 10.0)
        optimizer.step()
        scheduler.step()

        decay = min(0.995, (1 + step) / (10 + step)) if args.resume_from is None else 0.995
        with torch.no_grad():
            for p_ema, param in zip(ema_policy.parameters(), policy.parameters(), strict=True):
                p_ema.lerp_(param, 1.0 - decay)

        if step in eval_points:
            sync_device(device)
            elapsed = time.perf_counter() - t_train0
            ev = quick_eval(ema_policy, pre, post, env, env_pre, env_post, eval_seeds)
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
                f"step={step:4d} (epch={rec['epochs']:4.1f}) loss={rec['loss']:.4f} "
                f"speed={rec['steps_per_s']:5.1f} step/s | "
                f"eval({args.eval_episodes}ep DDIM-15): succ={ev['pc_success']:5.1f}% "
                f"({ev['n_success']:2d}/{args.eval_episodes}) "
                f"maxR={ev['avg_max_reward']:.3f} avgSteps={ev['avg_steps']:5.1f}",
                flush=True,
            )

    close_envs(envs)
    ema_policy.save_pretrained(args.out_dir)
    pre.save_pretrained(args.out_dir)
    post.save_pretrained(args.out_dir)
    args.curve_out.write_text(json.dumps(curve, indent=2) + "\n", encoding="utf-8")
    print(f"Saved EMA checkpoint -> {args.out_dir} (curve -> {args.curve_out})")


if __name__ == "__main__":
    main()
