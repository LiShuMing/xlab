#!/usr/bin/env python3
"""专题 1 实验：动作表征、词表映射与 q01/q99 归一化。"""

from __future__ import annotations

import numpy as np
import torch
from _common import build_offline_llama_like_tokenizer, ensure_openvla_importable, section


def exp1_boundary_and_mapping(action_tokenizer, tokenizer) -> None:
    section("1.1 倒序词表映射 & 极值边界验证（-1.0 / 0.0 / +1.0 / 越界值）")

    test_vals = np.array([-1.5, -1.0, -0.5, 0.0, 0.5, 0.995, 1.0, 1.5], dtype=np.float32)
    clipped = np.clip(test_vals, -1.0, 1.0)
    digitized = np.digitize(clipped, action_tokenizer.bins)
    token_ids = tokenizer.vocab_size - digitized
    decoded = action_tokenizer.decode_token_ids_to_actions(token_ids)

    print(
        f"bins 数量: {len(action_tokenizer.bins)}, "
        f"bin_centers 数量: {len(action_tokenizer.bin_centers)}"
    )
    print(f"action_token_begin_idx = {action_tokenizer.action_token_begin_idx} (32000 - 257)")
    print(
        f"\n{'输入值':>8} {'Clip后':>8} {'digitize':>10} {'TokenID':>10} {'解码中心值':>12} {'量化误差':>10}"
    )
    for v, c, d, tid, dec in zip(test_vals, clipped, digitized, token_ids, decoded, strict=True):
        print(f"{v:>8.3f} {c:>8.3f} {d:>10d} {tid:>10d} {dec:>12.5f} {abs(c - dec):>10.5f}")


def exp2_q01_q99_vs_minmax() -> None:
    section("1.2 为什么用 [q01, q99] 分位数归一化，而不是 [min, max]？")

    rng = np.random.default_rng(7)
    normal_actions = rng.normal(loc=0.0, scale=0.01, size=9900).clip(-0.03, 0.03)
    outliers = rng.choice([-0.50, 0.50], size=100)
    all_actions = np.concatenate([normal_actions, outliers])

    lo_mm, hi_mm = all_actions.min(), all_actions.max()
    norm_mm = 2.0 * (normal_actions - lo_mm) / (hi_mm - lo_mm) - 1.0
    bins_used_mm = len(np.unique(np.digitize(norm_mm.clip(-1, 1), np.linspace(-1, 1, 256))))

    q01, q99 = np.percentile(all_actions, 1), np.percentile(all_actions, 99)
    norm_q99 = np.clip(2.0 * (normal_actions - q01) / (q99 - q01) - 1.0, -1.0, 1.0)
    bins_used_q99 = len(np.unique(np.digitize(norm_q99, np.linspace(-1, 1, 256))))

    print("真实正常动作范围: [-0.030, +0.030] m，混入 1% 离群点 ±0.500 m")
    print(
        f"  [min, max] 边界 = [{lo_mm:+.4f}, {hi_mm:+.4f}] -> 正常动作仅占 {bins_used_mm:3d} / 256 桶"
    )
    print(
        f"  [q01, q99] 边界 = [{q01:+.4f}, {q99:+.4f}] -> 正常动作吃满 {bins_used_q99:3d} / 256 桶"
    )

    sample_norm = np.array([0.5, -0.5, 0.0, 0.1, -0.1, 0.2, 1.0], dtype=np.float32)
    q01_vec = np.array([-0.03, -0.04, -0.03, -0.08, -0.08, -0.15, 0.0])
    q99_vec = np.array([0.03, 0.04, 0.03, 0.08, 0.08, 0.15, 1.0])
    mask = np.array([True, True, True, True, True, True, False])
    unnorm = np.where(mask, 0.5 * (sample_norm + 1.0) * (q99_vec - q01_vec) + q01_vec, sample_norm)
    print(f"\n反归一化示例 (mask[-1]=False 保护夹爪维): {np.round(unnorm, 4).tolist()}")


def exp3_llama_empty_token_29871(tokenizer) -> None:
    section("1.3 LlamaTokenizer 推理时为何必须补特殊空 Token 29871？")

    prompt = "In: What action should the robot take to pick up the red bowl?\nOut:"
    ids = torch.tensor(
        [[tokenizer.bos_token_id] + tokenizer.encode(prompt, add_special_tokens=False)],
        dtype=torch.long,
    )
    last_raw = ids[0, -1].item()
    print(
        f"原始推理 input_ids 末尾 token: id={last_raw} ({tokenizer.convert_ids_to_tokens(last_raw)!r})"
    )

    if not torch.all(ids[:, -1] == 29871):
        ids_patched = torch.cat((ids, torch.tensor([[29871]], dtype=torch.long)), dim=1)
    else:
        ids_patched = ids

    last_new = ids_patched[0, -1].item()
    print(
        f"补齐后末尾 token             : id={last_new} ({tokenizer.convert_ids_to_tokens(last_new)!r})"
    )


def main() -> None:
    ensure_openvla_importable()
    from prismatic.vla.action_tokenizer import ActionTokenizer

    tokenizer = build_offline_llama_like_tokenizer(32000)
    action_tokenizer = ActionTokenizer(tokenizer, bins=256, min_action=-1, max_action=1)
    exp1_boundary_and_mapping(action_tokenizer, tokenizer)
    exp2_q01_q99_vs_minmax()
    exp3_llama_empty_token_29871(tokenizer)


if __name__ == "__main__":
    main()
