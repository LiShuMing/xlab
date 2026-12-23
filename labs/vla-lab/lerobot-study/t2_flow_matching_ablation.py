#!/usr/bin/env python3
"""Flow Matching 同底座消融与录像脚本（专题 #2）。

在与专题 #1 完全一致的 20 组固定 PushT 种子（``seed 1000..1019``）上评估：
1. 欧拉积分步数消融（``N = 20, 10, 5, 3, 2, 1``），重点检验极低步数 ``N = 2 / 3 / 5``
   相对 ``DDIM-2 (0.0%, maxR=0.333)`` 的崩盘修复效果与 ``B=1`` 延迟；
2. Action Chunk 执行视野（``n_action_steps = 1, 2, 4, 8, 12, 15``）在 ``FM-10`` 下的倒 U 曲线；
3. 自动加载专题 #1 基线快照（``results/topic01_ablation.json``）打印同预算横向对比表；
4. 可选渲染 ``seed 1000..1005`` 384×384 对比回放 MP4（支持自定义 ``--euler-steps``）。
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
from fm_runtime import FlowMatchingPolicyAdapter, load_flow_matching_meta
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
from lerobot.policies.common.flow_matching import FlowConvention
from lerobot.policies.utils import populate_queues
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STATE
from lerobot.utils.io_utils import write_video
from t1_diffusion_ablation import bench_single_chunk_ms, build_scheduler
from t1_diffusion_train import extract_step_success, resolve_device


def eval_fm_arm(
    env,
    adapter: FlowMatchingPolicyAdapter,
    env_pre,
    env_post,
    pre,
    post,
    seeds: list[int],
    num_inference_steps: int,
    n_action_steps: int,
    sample_obs_b1: dict[str, torch.Tensor],
    device: torch.device,
) -> dict:
    """在固定种子组上运行单个 Flow Matching 消融臂并输出准确率与延迟指标。"""
    adapter.num_inference_steps = num_inference_steps
    adapter.config.n_action_steps = n_action_steps
    adapter.reset()
    adapter._queues[ACTION] = deque(maxlen=n_action_steps)

    chunk_ms = bench_single_chunk_ms(adapter, sample_obs_b1, device)

    torch.manual_seed(1000)
    adapter.reset()
    adapter._queues[ACTION] = deque(maxlen=n_action_steps)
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
        if len(adapter._queues[ACTION]) == 0:
            model_calls += 1
        with torch.inference_mode():
            action = adapter.select_action(obs_t)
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
        "scheduler": "EulerFM",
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
        f"[EulerFM steps={num_inference_steps:3d} chunk={n_action_steps:2d}] "
        f"succ={res['pc_success']:5.1f}% ({res['n_success']:2d}/{n_envs}) "
        f"maxR={res['avg_max_reward']:.3f} avgSteps={res['avg_steps']:5.1f} "
        f"calls/ep={res['avg_model_calls_per_ep']:5.1f} "
        f"chunk={res['single_chunk_ms']:6.1f}ms amort={res['amortized_step_ms']:5.2f}ms "
        f"(wall={res['wall_s']:.1f}s)",
        flush=True,
    )
    return res


def record_fm_videos(
    adapter: FlowMatchingPolicyAdapter,
    pre,
    post,
    video_dir: Path,
    seeds: list[int],
    *,
    num_inference_steps: int = 2,
    n_action_steps: int = 8,
) -> list[dict]:
    """用原生 gym_pusht 渲染 Flow Matching 策略在固定种子上的 384×384 回放 MP4。"""
    video_dir.mkdir(parents=True, exist_ok=True)
    adapter.num_inference_steps = num_inference_steps
    adapter.config.n_action_steps = n_action_steps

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
        adapter.reset()
        adapter._queues[ACTION] = deque(maxlen=n_action_steps)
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
                act = post(adapter.select_action(batch)).cpu().numpy()[0]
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
        vpath = video_dir / f"fm{num_inference_steps}_seed_{seed}_{tag}.mp4"
        write_video(str(vpath), np.stack(frames), fps=10)
        rec = {
            "seed": seed,
            "euler_steps": num_inference_steps,
            "steps": steps_taken,
            "max_reward": round(max_r, 4),
            "sum_reward": round(sum_r, 2),
            "success": succ,
            "video": str(vpath),
        }
        records.append(rec)
        print(rec, flush=True)
    return records


def print_baseline_comparison(fm_group1: list[dict], baseline_path: Path) -> None:
    """若存在专题 #1 基线 JSON，打印同推理步数下的 DDPM / DDIM / Flow Matching 对比表。"""
    if not baseline_path.is_file():
        return
    base = json.loads(baseline_path.read_text(encoding="utf-8"))
    base_map = {
        (row["scheduler"], row["num_inference_steps"]): row
        for row in base.get("group1_denoising", [])
    }
    fm_map = {row["num_inference_steps"]: row for row in fm_group1}

    print("\n=== SIDE-BY-SIDE COMPARISON (20 fixed PushT seeds, 4.22M 1D-UNet, chunk=8) ===")
    header = (
        f"{'Steps':>5s} | {'DDPM (succ / maxR / ms)':>24s} | "
        f"{'DDIM (succ / maxR / ms)':>24s} | {'EulerFM (succ / maxR / ms)':>26s}"
    )
    print(header)
    print("-" * len(header))

    def fmt(row: dict | None) -> str:
        if row is None:
            return "—"
        return f"{row['pc_success']:5.1f}% / {row['avg_max_reward']:.3f} / {row['single_chunk_ms']:5.1f}ms"

    for n in (100, 50, 20, 10, 5, 3, 2, 1):
        ddpm = base_map.get(("DDPM", n))
        ddim = base_map.get(("DDIM", n))
        fm = fm_map.get(n)
        if ddpm is None and ddim is None and fm is None:
            continue
        print(f"{n:5d} | {fmt(ddpm):>24s} | {fmt(ddim):>24s} | {fmt(fm):>26s}")


def run_fm_diagnostics(
    env,
    adapter: FlowMatchingPolicyAdapter,
    env_pre,
    env_post,
    pre,
    post,
    seeds: list[int],
    device: torch.device,
    *,
    baseline_ckpt: Path | None = None,
    rng_seeds: tuple[int, ...] = (1000, 2000, 3000),
) -> dict:
    """运行多随机种子稳定性（3x20=60 回合）、噪声发散度与零噪声 ODE 诊断。"""
    prep_obs = (
        prepare_canonical_observation
        if env.metadata.get("canonical_observations", False)
        else preprocess_observation
    )
    obs_raw, _ = env.reset(seed=seeds)
    obs_1 = pre(
        env_pre(
            prep_obs({k: v[:1] if isinstance(v, np.ndarray) else v for k, v in obs_raw.items()})
        )
    )
    obs_b16 = {
        OBS_STATE: obs_1[OBS_STATE].repeat(16, 1),
        OBS_ENV_STATE: obs_1[OBS_ENV_STATE].repeat(16, 1),
    }

    disp_rows: list[dict] = []
    for n in (1, 2, 3, 5, 10, 20):
        adapter.num_inference_steps = n
        adapter.clip_final_sample = False
        adapter.reset()
        torch.manual_seed(42)
        adapter._queues = populate_queues(adapter._queues, obs_b16)
        chunk = adapter.predict_action_chunk(obs_b16)
        disp_rows.append(
            {
                "n": n,
                "std_across_noise": round(float(chunk.std(dim=0).mean().item()), 4),
                "temporal_diff": round(
                    float((chunk[:, 1:] - chunk[:, :-1]).abs().mean().item()), 4
                ),
                "oob_pct": round(float((chunk.abs() > 1.0).float().mean().item() * 100.0), 2),
                "max_abs": round(float(chunk.abs().max().item()), 3),
            }
        )
    adapter.clip_final_sample = True

    n_envs = env.num_envs

    def rollout_fm(
        n_steps: int, rng_seed: int, zero_noise: bool = False
    ) -> tuple[float, int, float]:
        adapter.num_inference_steps = n_steps
        adapter.config.n_action_steps = 8
        torch.manual_seed(rng_seed)
        adapter.reset()
        adapter._queues[ACTION] = deque(maxlen=8)
        pre.reset()
        post.reset()
        obs, _ = env.reset(seed=seeds)
        done = np.zeros(n_envs, dtype=bool)
        succ = np.zeros(n_envs, dtype=bool)
        max_r = np.zeros(n_envs, dtype=np.float64)
        step = 0
        while not np.all(done) and step < 300:
            obs_t = pre(env_pre(prep_obs(obs)))
            noise = (
                torch.zeros((n_envs, adapter.config.horizon, 2), device=device)
                if zero_noise
                else None
            )
            with torch.inference_mode():
                act = env_post({ACTION: post(adapter.select_action(obs_t, noise=noise))})[ACTION]
            obs, reward, term, trunc, info = env.step(act.to("cpu").numpy())
            s_step = extract_step_success(info, n_envs)
            active = ~done
            max_r[active] = np.maximum(max_r[active], np.asarray(reward, dtype=np.float64)[active])
            succ[active] |= s_step[active]
            done |= np.asarray(term, dtype=bool) | np.asarray(trunc, dtype=bool)
            step += 1
        return float(succ.mean() * 100.0), int(succ.sum()), float(max_r.mean())

    fm_multi: list[dict] = []
    for n in (1, 2, 3, 5, 10, 20):
        runs = [rollout_fm(n, rs) for rs in rng_seeds]
        fm_multi.append(
            {
                "n": n,
                "avg_pc_success": round(float(np.mean([r[0] for r in runs])), 1),
                "avg_max_reward": round(float(np.mean([r[2] for r in runs])), 4),
                "per_rng": [
                    {
                        "rng": rs,
                        "pc_success": r[0],
                        "n_success": r[1],
                        "avg_max_reward": round(r[2], 4),
                    }
                    for rs, r in zip(rng_seeds, runs, strict=True)
                ],
            }
        )

    fm_zero: list[dict] = []
    for n in (1, 2, 3, 5, 10):
        s, ns, mr = rollout_fm(n, rng_seeds[0], zero_noise=True)
        fm_zero.append({"n": n, "pc_success": s, "n_success": ns, "avg_max_reward": round(mr, 4)})

    ddim_multi: list[dict] = []
    if baseline_ckpt is not None and baseline_ckpt.is_dir():
        env_cfg = PushtEnvConfig(obs_type="environment_state_agent_pos", episode_length=300)
        cfg1 = PreTrainedConfig.from_pretrained(baseline_ckpt)
        cfg1.pretrained_path = baseline_ckpt
        cfg1.device = device.type
        pol1 = make_policy(cfg=cfg1, env_cfg=env_cfg).eval()
        pre1, post1 = make_pre_post_processors(
            policy_cfg=cfg1,
            pretrained_path=baseline_ckpt,
            preprocessor_overrides={"device_processor": {"device": device.type}},
        )
        epre1, epost1 = make_env_pre_post_processors(env_cfg=env_cfg, policy_cfg=cfg1)
        for n in (1, 2, 3, 5, 10):
            pol1.diffusion.noise_scheduler = build_scheduler(pol1, "DDIM")
            pol1.diffusion.num_inference_steps = n
            pol1.config.n_action_steps = 8
            runs = []
            for rs in rng_seeds:
                torch.manual_seed(rs)
                pol1.reset()
                pol1._queues[ACTION] = deque(maxlen=8)
                pre1.reset()
                post1.reset()
                obs, _ = env.reset(seed=seeds)
                done = np.zeros(n_envs, dtype=bool)
                succ = np.zeros(n_envs, dtype=bool)
                max_r = np.zeros(n_envs, dtype=np.float64)
                step = 0
                while not np.all(done) and step < 300:
                    obs_t = pre1(epre1(prep_obs(obs)))
                    with torch.inference_mode():
                        act = epost1({ACTION: post1(pol1.select_action(obs_t))})[ACTION]
                    obs, reward, term, trunc, info = env.step(act.to("cpu").numpy())
                    s_step = extract_step_success(info, n_envs)
                    active = ~done
                    max_r[active] = np.maximum(
                        max_r[active], np.asarray(reward, dtype=np.float64)[active]
                    )
                    succ[active] |= s_step[active]
                    done |= np.asarray(term, dtype=bool) | np.asarray(trunc, dtype=bool)
                    step += 1
                runs.append((float(succ.mean() * 100.0), int(succ.sum()), float(max_r.mean())))
            ddim_multi.append(
                {
                    "n": n,
                    "avg_pc_success": round(float(np.mean([r[0] for r in runs])), 1),
                    "avg_max_reward": round(float(np.mean([r[2] for r in runs])), 4),
                    "per_rng": [
                        {
                            "rng": rs,
                            "pc_success": r[0],
                            "n_success": r[1],
                            "avg_max_reward": round(r[2], 4),
                        }
                        for rs, r in zip(rng_seeds, runs, strict=True)
                    ],
                }
            )

    return {
        "fm_dispersion": disp_rows,
        "fm_multi_rng": fm_multi,
        "fm_zero_noise": fm_zero,
        "ddim_multi_rng": ddim_multi,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run same-backbone PushT Flow Matching ablations and video replay"
    )
    parser.add_argument(
        "--ckpt",
        type=Path,
        default=Path(".local/topic02_fm/checkpoints/pretrained_model"),
        help="Path to Flow Matching pretrained_model directory",
    )
    parser.add_argument("--episodes", type=int, default=20, help="Fixed PushT seeds for ablation")
    parser.add_argument(
        "--device", type=str, default="auto", choices=["auto", "mps", "cuda", "cpu"]
    )
    parser.add_argument("--out", type=Path, default=Path(".local/topic02_fm/ablation.json"))
    parser.add_argument(
        "--baseline-json",
        type=Path,
        default=Path("lerobot-study/results/topic01_ablation.json"),
        help="Optional Topic #1 Diffusion baseline JSON for side-by-side table",
    )
    parser.add_argument(
        "--run-diagnostics",
        action="store_true",
        help="Run 3-RNG-seed stability, noise-dispersion, and zero-noise ODE diagnostics",
    )
    parser.add_argument(
        "--baseline-ckpt",
        type=Path,
        default=Path(".local/topic01/checkpoints/pretrained_model"),
        help="Optional Topic #1 Diffusion checkpoint for multi-RNG DDIM comparison",
    )
    parser.add_argument(
        "--diag-out",
        type=Path,
        default=Path(".local/topic02_fm/diagnostics.json"),
    )
    parser.add_argument(
        "--record-videos", action="store_true", help="Only render MP4 replay videos"
    )
    parser.add_argument(
        "--video-steps",
        type=str,
        default="2,10",
        help="Comma-separated Euler step counts to record videos for",
    )
    parser.add_argument("--video-episodes", type=int, default=6)
    parser.add_argument("--video-dir", type=Path, default=Path(".local/topic02_fm/videos"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.ckpt.is_dir():
        raise FileNotFoundError(
            f"Checkpoint not found: {args.ckpt} (run 'make lerobot-fm-train' first)"
        )

    device = resolve_device(args.device)
    fm_meta = load_flow_matching_meta(args.ckpt)
    convention = FlowConvention(fm_meta.get("convention", FlowConvention.NOISE_AT_ONE.value))
    time_scale = float(fm_meta.get("time_scale", 100.0))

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
    adapter = FlowMatchingPolicyAdapter(
        policy,
        num_inference_steps=10,
        time_scale=time_scale,
        convention=convention,
    )

    if args.record_videos:
        seeds = list(range(1000, 1000 + args.video_episodes))
        step_list = [int(s.strip()) for s in args.video_steps.split(",") if s.strip()]
        all_recs: dict[str, list[dict]] = {}
        for n_steps in step_list:
            print(f"\n=== Recording Flow Matching videos (FM-{n_steps}) ===", flush=True)
            sub_dir = args.video_dir / f"fm{n_steps}"
            all_recs[f"fm{n_steps}"] = record_fm_videos(
                adapter,
                pre,
                post,
                sub_dir,
                seeds,
                num_inference_steps=n_steps,
                n_action_steps=8,
            )
        summary_path = args.video_dir.parent / "video_eval_info.json"
        summary_path.write_text(json.dumps(all_recs, indent=2) + "\n", encoding="utf-8")
        print(f"Saved video summary -> {summary_path}")
        return

    seeds = list(range(1000, 1000 + args.episodes))
    envs = make_env(env_cfg, n_envs=args.episodes, use_async_envs=False)
    env = next(e for tasks in envs.values() for e in tasks.values())
    env_pre, env_post = make_env_pre_post_processors(env_cfg=env_cfg, policy_cfg=policy_cfg)

    if args.run_diagnostics:
        diag = run_fm_diagnostics(
            env,
            adapter,
            env_pre,
            env_post,
            pre,
            post,
            seeds,
            device,
            baseline_ckpt=args.baseline_ckpt,
        )
        close_envs(envs)
        args.diag_out.parent.mkdir(parents=True, exist_ok=True)
        args.diag_out.write_text(json.dumps(diag, indent=2) + "\n", encoding="utf-8")
        print(f"Saved diagnostics -> {args.diag_out}", flush=True)
        return

    total_params = sum(p.numel() for p in policy.parameters())
    meta = {
        "ckpt_dir": str(args.ckpt),
        "algorithm": "flow_matching",
        "convention": convention.value,
        "time_dist": fm_meta.get("time_dist", "beta"),
        "time_scale": time_scale,
        "obs_type": "environment_state_agent_pos",
        "device": device.type,
        "horizon": policy.config.horizon,
        "n_obs_steps": policy.config.n_obs_steps,
        "default_n_action_steps": policy.config.n_action_steps,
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

    print("\n=== GROUP 1: Flow Matching Euler Steps Ablation ===", flush=True)
    group1 = [
        eval_fm_arm(
            env,
            adapter,
            env_pre,
            env_post,
            pre,
            post,
            seeds,
            n_steps,
            default_chunk,
            sample_obs_b1,
            device,
        )
        for n_steps in [20, 10, 5, 3, 2, 1]
    ]

    print(
        "\n=== GROUP 2: Action Chunk Execution Horizon (n_action_steps, FM-10) Ablation ===",
        flush=True,
    )
    group2 = [
        eval_fm_arm(
            env,
            adapter,
            env_pre,
            env_post,
            pre,
            post,
            seeds,
            10,
            chunk,
            sample_obs_b1,
            device,
        )
        for chunk in [1, 2, 4, 8, 12, 15]
        if chunk <= max_chunk
    ]

    close_envs(envs)
    print_baseline_comparison(group1, args.baseline_json)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": meta,
        "group1_euler_steps": group1,
        "group2_chunk_horizon": group2,
    }
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved Flow Matching ablation results -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
