#!/usr/bin/env python3
"""LeRobot 0.7.2 多仿真环境（pusht / aloha / metaworld）冒烟与录像脚本。"""

from __future__ import annotations

import argparse
import pathlib
import time

import imageio
import lerobot
import mujoco
import numpy as np
import torch
from lerobot.envs.configs import EnvConfig
from lerobot.envs.factory import make_env, make_env_config
from lerobot.policies.pi0.modeling_pi0 import PI0Policy
from lerobot.policies.smolvla.modeling_smolvla import SmolVLAPolicy

DEFAULT_TASKS = {
    "pusht": None,
    "aloha": None,
    "metaworld": "pick-place-v3",
}


def extract_frame(obs: dict) -> np.ndarray | None:
    """从 LeRobot 归一化后的观测字典中提取主相机帧（H, W, 3）。"""
    for key in ("observation.images.top", "observation.image"):
        if key in obs:
            arr = obs[key]
            return arr[0] if arr.ndim == 4 else arr
    for key, val in obs.items():
        if key.startswith("observation.images.") and isinstance(val, np.ndarray):
            return val[0] if val.ndim == 4 else val
    return None


def run_suite(env_name: str, steps: int, out_dir: pathlib.Path, save_video: bool) -> dict:
    task = DEFAULT_TASKS.get(env_name)
    cfg = make_env_config(env_name, task=task) if task else make_env_config(env_name)
    envs = make_env(cfg, n_envs=1)
    suite_name, tasks = next(iter(envs.items()))
    task_id, env = next(iter(tasks.items()))

    obs, _ = env.reset(seed=42)
    step_ms: list[float] = []
    frames: list[np.ndarray] = []

    for _ in range(steps):
        action = env.action_space.sample()
        t0 = time.perf_counter()
        obs, reward, terminated, truncated, _ = env.step(action)
        step_ms.append((time.perf_counter() - t0) * 1000.0)
        if save_video:
            frame = extract_frame(obs)
            if frame is not None:
                frames.append(frame)
        if bool(np.any(terminated)) or bool(np.any(truncated)):
            obs, _ = env.reset(seed=42)

    obs_shapes = {
        k: (tuple(v.shape) if hasattr(v, "shape") else type(v).__name__) for k, v in obs.items()
    }
    video_path = None
    if save_video and frames:
        out_dir.mkdir(parents=True, exist_ok=True)
        video_path = out_dir / f"{env_name}_smoke.mp4"
        imageio.mimsave(video_path, np.stack(frames), fps=15)

    env.close()
    lat = np.array(step_ms, dtype=np.float64)
    return {
        "env": env_name,
        "suite": suite_name,
        "task_id": task_id,
        "obs_shapes": obs_shapes,
        "action_shape": tuple(env.action_space.shape),
        "p50_ms": float(np.percentile(lat, 50)),
        "p99_ms": float(np.percentile(lat, 99)),
        "video": str(video_path) if video_path else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="LeRobot simulation smoke & benchmark helper")
    parser.add_argument("--env", default="all", choices=["all", "pusht", "aloha", "metaworld"])
    parser.add_argument("--steps", type=int, default=30)
    parser.add_argument("--out-dir", type=pathlib.Path, default=pathlib.Path(".local/smoke"))
    parser.add_argument("--no-video", action="store_true")
    args = parser.parse_args()

    device = (
        "cuda"
        if torch.cuda.is_available()
        else ("mps" if torch.backends.mps.is_available() else "cpu")
    )
    print(
        f"lerobot={lerobot.__version__} torch={torch.__version__} "
        f"device={device} mujoco={mujoco.__version__}"
    )
    print("registered_envs:", list(EnvConfig.get_known_choices().keys()))
    print("policies_ready:", SmolVLAPolicy.__name__, PI0Policy.__name__)

    targets = ["pusht", "aloha", "metaworld"] if args.env == "all" else [args.env]
    for name in targets:
        res = run_suite(name, args.steps, args.out_dir, save_video=not args.no_video)
        print(
            f"[{res['env']}] suite={res['suite']} action={res['action_shape']} "
            f"step_p50={res['p50_ms']:.2f}ms step_p99={res['p99_ms']:.2f}ms "
            f"obs={res['obs_shapes']}" + (f" video={res['video']}" if res["video"] else "")
        )


if __name__ == "__main__":
    main()
