#!/usr/bin/env python3
"""专题 5 实验：PEFT LoRA 微调与合并、REST 部署编解码、LIBERO 评测关键陷阱。"""

from __future__ import annotations

import json
import math

import json_numpy
import numpy as np
import torch
from _common import (
    build_offline_llama_like_tokenizer,
    build_tiny_openvla_model,
    ensure_openvla_importable,
    get_device,
    section,
)
from peft import LoraConfig, get_peft_model
from PIL import Image


def exp1_lora_finetune_and_merge() -> None:
    section("5.1 真实 PEFT LoRA 微调（target_modules='all-linear'）+ merge_and_unload 验证")

    device = get_device()
    torch.manual_seed(7)
    tokenizer = build_offline_llama_like_tokenizer(32000)
    base_model = build_tiny_openvla_model(tokenizer.vocab_size, real_vit=False).to(device)

    lora_config = LoraConfig(
        r=32,
        lora_alpha=min(32, 16),
        lora_dropout=0.0,
        target_modules="all-linear",
        init_lora_weights="gaussian",
    )
    peft_model = get_peft_model(base_model, lora_config)
    peft_model.print_trainable_parameters()

    injected = {"vision_backbone": 0, "projector": 0, "language_model": 0}
    for name, _ in peft_model.named_modules():
        if name.endswith(".lora_A"):
            for comp in injected:
                if comp in name:
                    injected[comp] += 1
                    break
    print(f"LoRA 注入线性层分布（覆盖视觉/投影/LLM）: {injected}")

    optimizer = torch.optim.AdamW(
        [p for p in peft_model.parameters() if p.requires_grad], lr=5e-4
    )
    pixel_values = torch.randn(1, 6, 224, 224, device=device)
    input_ids = torch.tensor(
        [[1, 3, 4, 5, 25, 31818, 31971, 31866, 31857, 31914, 31756, 31744, 2]],
        device=device,
    )
    labels = input_ids.clone()
    labels[:, :-8] = -100
    attention_mask = torch.ones_like(input_ids, dtype=torch.bool)

    peft_model.train()
    for step in range(1, 4):
        optimizer.zero_grad()
        out = peft_model(
            input_ids=input_ids,
            attention_mask=attention_mask,
            pixel_values=pixel_values,
            labels=labels,
        )
        out.loss.backward()
        optimizer.step()
        print(f"  LoRA step {step} | loss = {out.loss.item():.4f}")

    peft_model.eval()
    with torch.no_grad():
        logits_before = peft_model(
            input_ids=input_ids, attention_mask=attention_mask, pixel_values=pixel_values
        ).logits

    merged_model = peft_model.merge_and_unload()
    merged_model.eval()
    with torch.no_grad():
        logits_after = merged_model(
            input_ids=input_ids, attention_mask=attention_mask, pixel_values=pixel_values
        ).logits

    max_diff = (logits_before - logits_after).abs().max().item()
    print(f"merge_and_unload() 合并前后 logits 最大数值差异: {max_diff:.2e}")


def exp2_deploy_serialization() -> None:
    section("5.2 REST 部署（deploy.py）：json_numpy 编解码 & Prompt 版本差异")

    json_numpy.patch()
    fake_img = np.random.randint(0, 255, size=(256, 256, 3), dtype=np.uint8)
    payload = {
        "image": fake_img,
        "instruction": "Pick up the red bowl",
        "unnorm_key": "bridge_orig",
    }

    wire_text = json.dumps(payload)
    decoded = json.loads(wire_text)
    assert isinstance(decoded["image"], np.ndarray) and np.array_equal(decoded["image"], fake_img)

    print(f"原始 RGB 图像 shape={fake_img.shape}, dtype={fake_img.dtype}")
    print(f"json_numpy 序列化后 JSON 大小: {len(wire_text) / 1024:.1f} KiB，无损还原: True")

    inst = "pick up the red bowl"
    prompt_v01 = (
        "A chat between a curious user and an artificial intelligence assistant. "
        "The assistant gives helpful, detailed, and polite answers to the user's questions. "
        f"USER: What action should the robot take to {inst}? ASSISTANT:"
    )
    prompt_v1 = f"In: What action should the robot take to {inst}?\nOut:"
    print(f"\nPrompt 对比：\n  v01 (Vicuna): {prompt_v01}\n  正式版 (Llama2): {prompt_v1}")


def exp3_libero_eval_gotchas() -> None:
    section("5.3 LIBERO 仿真评测两大高频踩坑复现（center_crop 与夹爪翻转）")

    orig_h, orig_w = 256, 256
    side_ratio = math.sqrt(0.9)
    crop_h, crop_w = int(round(orig_h * side_ratio)), int(round(orig_w * side_ratio))
    top, left = (orig_h - crop_h) // 2, (orig_w - crop_w) // 2

    img = Image.fromarray(np.random.randint(0, 255, size=(orig_h, orig_w, 3), dtype=np.uint8))
    cropped = img.crop((left, top, left + crop_w, top + crop_h)).resize((224, 224), Image.BILINEAR)
    print(
        f"[踩坑 1: center_crop] 面积比=0.9 -> 边长比=sqrt(0.9)={side_ratio:.4f} -> "
        f"{orig_h}x{orig_w} 裁剪中心 {crop_h}x{crop_w} 再 resize 到 {cropped.size}"
    )

    for raw_gripper, desc in [(0.05, "RLDS: 闭合 (≈0)"), (0.95, "RLDS: 张开 (≈1)")]:
        act = np.array([0.01, -0.02, 0.03, 0.0, 0.0, 0.0, raw_gripper], dtype=np.float32)
        act_norm = act.copy()
        act_norm[-1] = np.sign(2.0 * act_norm[-1] - 1.0)
        act_libero = act_norm.copy()
        act_libero[-1] *= -1.0
        state_str = "闭合" if act_libero[-1] > 0 else "张开"
        print(
            f"[踩坑 2: 夹爪映射] {desc} -> normalize={act_norm[-1]:+.0f} -> "
            f"invert(送LIBERO)={act_libero[-1]:+.0f} ({state_str})"
        )


def main() -> None:
    ensure_openvla_importable()
    exp1_lora_finetune_and_merge()
    exp2_deploy_serialization()
    exp3_libero_eval_gotchas()


if __name__ == "__main__":
    main()
