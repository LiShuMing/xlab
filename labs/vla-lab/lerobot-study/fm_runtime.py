#!/usr/bin/env python3
"""同底座 Flow Matching 适配层（专题 #2）。

复用官方 ``DiffusionPolicy``（1D-UNet + FiLM + 观测/动作队列）与
``lerobot.policies.common.flow_matching`` 原语，将 DDPM 噪声预测与多步调度器
单一变量替换为 Rectified Flow 线性插值速度场与前向欧拉积分（``euler_integrate``）。
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

import torch
import torch.nn.functional as F  # noqa: N812
from lerobot.policies.common.flow_matching import (
    FlowConvention,
    euler_integrate,
    make_flow_matching_inputs,
    sample_noise,
    sample_time_beta,
)
from lerobot.policies.diffusion import DiffusionPolicy
from lerobot.policies.utils import (
    get_device_from_parameters,
    get_dtype_from_parameters,
    populate_queues,
)
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_STATE

FM_META_FILENAME = "flow_matching_meta.json"


def sample_flow_time(
    batch_size: int,
    device: torch.device,
    *,
    time_dist: str = "beta",
    beta_alpha: float = 1.5,
    beta_beta: float = 1.0,
    time_scale_range: float = 0.999,
    time_offset: float = 0.001,
) -> torch.Tensor:
    """按指定分布采样 Flow Matching 连续时间步 ``t in (0, 1]``。

    - ``beta``：复用 LeRobot ``SmolVLA / pi0 / pi0.5`` 配方 ``Beta(1.5, 1.0) * 0.999 + 0.001``，
      PDF 正比于 ``sqrt(t)``，强化高噪区 ``t -> 1`` 速度场拟合；通过 ``sample_time_beta``
      在 CPU 上完成采样再迁移至设备（规避 MPS 缺失 ``_sample_dirichlet``）。
    - ``uniform``：均匀分布 ``U(0.001, 1.0)``，用于时间分布消融对照。
    """
    if time_dist == "beta":
        return sample_time_beta(
            batch_size,
            device,
            alpha=beta_alpha,
            beta=beta_beta,
            scale=time_scale_range,
            offset=time_offset,
        )
    if time_dist == "uniform":
        raw = torch.rand((batch_size,), dtype=torch.float32, device=device)
        return raw * time_scale_range + time_offset
    raise ValueError(f"Unsupported time_dist={time_dist!r}, expected 'beta' or 'uniform'")


def compute_flow_matching_loss(
    policy: DiffusionPolicy,
    batch: dict[str, torch.Tensor],
    *,
    convention: FlowConvention = FlowConvention.NOISE_AT_ONE,
    time_scale: float = 100.0,
    time_dist: str = "beta",
) -> torch.Tensor:
    """在同一 ``DiffusionConditionalUnet1d`` 底座上计算 Flow Matching 速度场 MSE 损失。

    关键对齐细节：
    ``DiffusionSinusoidalPosEmb`` 原生设计面向 ``[0, 100]`` 离散步频带；将连续时间
    ``t in [0, 1]`` 乘以 ``time_scale=100.0`` 后输入 UNet，保证正弦时间编码频率分辨率
    与专题 #1（``num_train_timesteps=100``）严格一致。
    """
    actions = batch[ACTION]
    device = actions.device
    dtype = actions.dtype
    batch_size = actions.shape[0]

    global_cond = policy.diffusion._prepare_global_conditioning(batch)
    noise = sample_noise(actions.shape, device, dtype=dtype)
    time = sample_flow_time(batch_size, device, time_dist=time_dist)

    x_t, v_target, model_time = make_flow_matching_inputs(
        actions,
        noise,
        time,
        convention=convention,
    )
    v_pred = policy.diffusion.unet(
        x_t,
        model_time * time_scale,
        global_cond=global_cond,
    )
    loss = F.mse_loss(v_pred, v_target, reduction="none")

    if policy.config.do_mask_loss_for_padding and "action_is_pad" in batch:
        mask = (~batch["action_is_pad"]).unsqueeze(-1)
        num_valid = mask.sum() * loss.shape[-1]
        return (loss * mask).sum() / num_valid.clamp_min(1)
    return loss.mean()


class FlowMatchingPolicyAdapter:
    """将已按 Flow Matching 训练的 ``DiffusionPolicy`` 包装为标准推理接口。

    保留与 ``DiffusionPolicy`` 完全一致的 ``_queues``、``reset()`` 与 ``select_action()``
    契约，仅把底层采样替换为 ``lerobot.policies.common.flow_matching.euler_integrate``。
    """

    def __init__(
        self,
        policy: DiffusionPolicy,
        *,
        num_inference_steps: int = 10,
        time_scale: float = 100.0,
        convention: FlowConvention = FlowConvention.NOISE_AT_ONE,
        clip_final_sample: bool = True,
    ) -> None:
        self.policy = policy
        self.config = policy.config
        self.num_inference_steps = num_inference_steps
        self.time_scale = time_scale
        self.convention = convention
        self.clip_final_sample = clip_final_sample
        self._queues: dict[str, deque[torch.Tensor]] = {}
        self.reset()

    def reset(self) -> None:
        """清空观测与动作队列，与 ``DiffusionPolicy.reset`` 行为一致。"""
        self._queues = {
            OBS_STATE: deque(maxlen=self.config.n_obs_steps),
            ACTION: deque(maxlen=self.config.n_action_steps),
        }
        if self.config.env_state_feature:
            self._queues[OBS_ENV_STATE] = deque(maxlen=self.config.n_obs_steps)

    @torch.no_grad()
    def predict_action_chunk(
        self,
        batch: dict[str, torch.Tensor],
        *,
        noise: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """从高斯噪声出发运行 ``N`` 步前向欧拉积分，生成当前动作块。"""
        queues_populated = any(len(q) > 0 for q in self._queues.values())
        if queues_populated:
            batch = {
                k: torch.stack(list(self._queues[k]), dim=1) for k in batch if k in self._queues
            }

        batch_size, n_obs_steps = batch[OBS_STATE].shape[:2]
        device = get_device_from_parameters(self.policy)
        dtype = get_dtype_from_parameters(self.policy)
        action_dim = self.config.action_feature.shape[0]

        global_cond = self.policy.diffusion._prepare_global_conditioning(batch)
        init_noise = (
            noise.to(device=device, dtype=dtype)
            if noise is not None
            else sample_noise(
                (batch_size, self.config.horizon, action_dim),
                device,
                dtype=dtype,
            )
        )

        def denoise_fn(x_t: torch.Tensor, time_tensor: torch.Tensor) -> torch.Tensor:
            return self.policy.diffusion.unet(
                x_t,
                time_tensor * self.time_scale,
                global_cond=global_cond,
            )

        trajectory = euler_integrate(
            denoise_fn,
            init_noise,
            num_steps=self.num_inference_steps,
            convention=self.convention,
            precompute_times=True,
        )
        start = n_obs_steps - 1
        end = start + self.config.n_action_steps
        actions = trajectory[:, start:end]
        if self.clip_final_sample:
            bound = float(self.config.clip_sample_range)
            actions = actions.clamp(-bound, bound)
        return actions

    @torch.no_grad()
    def select_action(
        self,
        batch: dict[str, torch.Tensor],
        *,
        noise: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """按 Action Chunk 队列返回单步动作，仅在队列为空时触发一次欧拉积分。"""
        if ACTION in batch:
            batch = {k: v for k, v in batch.items() if k != ACTION}
        self._queues = populate_queues(self._queues, batch)
        if len(self._queues[ACTION]) == 0:
            actions = self.predict_action_chunk(batch, noise=noise)
            self._queues[ACTION].extend(actions.transpose(0, 1))
        return self._queues[ACTION].popleft()


def save_flow_matching_meta(out_dir: Path, meta: dict) -> Path:
    """将 Flow Matching 训练约定写入 checkpoint 目录，防止推理侧配置错配。"""
    path = out_dir / FM_META_FILENAME
    path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return path


def load_flow_matching_meta(ckpt_dir: Path) -> dict:
    """读取 Flow Matching 元数据；若缺失则回落到默认 ``NOISE_AT_ONE`` 约定。"""
    path = ckpt_dir / FM_META_FILENAME
    if not path.is_file():
        return {
            "convention": FlowConvention.NOISE_AT_ONE.value,
            "time_scale": 100.0,
            "time_dist": "beta",
        }
    return json.loads(path.read_text(encoding="utf-8"))
