#!/usr/bin/env python3
"""专题 6 实验：架构演进量化对照（OpenVLA 原生自回归 vs FAST 频域压缩 vs OFT 并行解码）。"""

from __future__ import annotations

import math
import time

import numpy as np
import torch
import torch.nn as nn
from _common import (
    build_offline_llama_like_tokenizer,
    build_tiny_openvla_model,
    ensure_openvla_importable,
    get_device,
    section,
)


def _sync(device: torch.device) -> None:
    if device.type == "mps":
        torch.mps.synchronize()


def exp1_autoregressive_vs_oft_parallel_decoding() -> None:
    section("6.1 延迟对比：原生 OpenVLA 自回归（逐 Token）vs OpenVLA-OFT 并行 Chunk 解码")

    device = get_device()
    torch.manual_seed(42)
    tokenizer = build_offline_llama_like_tokenizer(32000)
    model = build_tiny_openvla_model(tokenizer.vocab_size, real_vit=False).to(device).eval()

    prompt_ids = torch.tensor([[1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 22, 25, 29871]], device=device)
    pixel_values = torch.randn(1, 6, 224, 224, device=device)

    chunk_size = 8
    hidden_size = model.config.text_config.hidden_size
    oft_action_head = (
        nn.Sequential(
            nn.LayerNorm(hidden_size),
            nn.Linear(hidden_size, hidden_size),
            nn.GELU(),
            nn.Linear(hidden_size, 7),
        )
        .to(device)
        .eval()
    )
    oft_empty_queries = (
        torch.zeros(1, chunk_size, dtype=torch.long, device=device) + tokenizer.pad_token_id
    )

    with torch.no_grad():
        _ = model.predict_action(
            input_ids=prompt_ids,
            pixel_values=pixel_values,
            unnorm_key="bridge_orig",
            do_sample=False,
        )
        _ = model(
            input_ids=torch.cat([prompt_ids, oft_empty_queries], dim=1),
            pixel_values=pixel_values,
            output_hidden_states=True,
        )
    _sync(device)

    n_runs = 5
    t0 = time.perf_counter()
    with torch.no_grad():
        for _ in range(n_runs):
            _ = model.predict_action(
                input_ids=prompt_ids,
                pixel_values=pixel_values,
                unnorm_key="bridge_orig",
                do_sample=False,
            )
    _sync(device)
    ar_1step_ms = (time.perf_counter() - t0) / n_runs * 1000.0
    ar_8steps_ms = ar_1step_ms * chunk_size

    t1 = time.perf_counter()
    chunk_actions = torch.empty((1, chunk_size, 7), device=device)
    with torch.no_grad():
        for _ in range(n_runs):
            oft_ids = torch.cat([prompt_ids, oft_empty_queries], dim=1)
            out = model(input_ids=oft_ids, pixel_values=pixel_values, output_hidden_states=True)
            last_hidden = out.hidden_states[-1][:, -chunk_size:, :]
            chunk_actions = oft_action_head(last_hidden)
    _sync(device)
    oft_8steps_ms = (time.perf_counter() - t1) / n_runs * 1000.0

    print(f"设备: {device}（微型 2 层 Llama 演示；真实 7B 模型 OFT 加速比可达 25~50x）")
    print(
        f"  原生 OpenVLA 自回归 1 步 (7 tokens) : {ar_1step_ms:6.2f} ms -> "
        f"连续 {chunk_size} 步需 {ar_8steps_ms:6.2f} ms"
    )
    print(
        f"  OFT 并行解码 {chunk_size} 步 {tuple(chunk_actions.shape)}  : {oft_8steps_ms:6.2f} ms "
        f"(相对 {chunk_size} 步加速 {ar_8steps_ms / oft_8steps_ms:.1f}x)"
    )


def dct_1d_matrix(n: int) -> np.ndarray:
    """正交 DCT-II 变换矩阵（纯 NumPy 实现）。"""
    k = np.arange(n)[:, None]
    i = np.arange(n)[None, :]
    mat = np.cos(math.pi * (2 * i + 1) * k / (2 * n))
    mat[0, :] *= 1.0 / math.sqrt(n)
    mat[1:, :] *= math.sqrt(2.0 / n)
    return mat


def exp2_binning_vs_fast_dct_compression() -> None:
    section("6.2 动作表示对比：256-bin 逐维离散化 vs FAST 风格 DCT 频域压缩（50Hz 轨迹）")

    horizon, dim = 32, 7
    t = np.linspace(0, 1, horizon)
    traj = np.stack(
        [
            0.7 * np.sin(1.5 * math.pi * t),
            -0.6 * np.cos(1.2 * math.pi * t),
            0.4 * np.sin(2.0 * math.pi * t + 0.3),
            0.3 * np.sin(math.pi * t),
            -0.2 * np.cos(math.pi * t),
            0.5 * np.sin(0.8 * math.pi * t),
            np.where(t > 0.6, 1.0, -1.0),
        ],
        axis=1,
    )

    bins = np.linspace(-1, 1, 256)
    centers = (bins[:-1] + bins[1:]) / 2.0
    idx = np.clip(np.digitize(traj, bins) - 1, 0, len(centers) - 1)
    recon_bin = centers[idx]
    naive_tokens = horizon * dim
    bin_l1 = np.abs(traj - recon_bin).mean()

    dct_mat = dct_1d_matrix(horizon)
    dct_coeffs = dct_mat @ traj
    quant_scale = 10.0
    q_coeffs = np.round(dct_coeffs * quant_scale)
    nonzero_coeffs = int(np.count_nonzero(q_coeffs))
    recon_fast = dct_mat.T @ (q_coeffs / quant_scale)
    fast_l1 = np.abs(traj - recon_fast).mean()

    print(f"测试轨迹: H={horizon} 步 × D={dim} 维")
    print(
        f"  原生逐维 256-bin 离散化 : 需 {naive_tokens:3d} 个 Token | 平均 L1 误差 = {bin_l1:.5f}"
    )
    print(
        f"  FAST 风格 DCT+量化压缩 : 仅 {nonzero_coeffs:3d} 个非零频域系数 "
        f"(压缩 {naive_tokens / nonzero_coeffs:.1f}x) | 平均 L1 误差 = {fast_l1:.5f}"
    )


def main() -> None:
    ensure_openvla_importable()
    exp1_autoregressive_vs_oft_parallel_decoding()
    exp2_binning_vs_fast_dct_compression()


if __name__ == "__main__":
    main()
