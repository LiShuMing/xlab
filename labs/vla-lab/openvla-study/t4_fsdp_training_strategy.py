#!/usr/bin/env python3
"""专题 4 实验：VLARegistry 实验配置矩阵、FSDP 包裹切分模拟与梯度累积训练步。"""

from __future__ import annotations

import torch
from _common import (
    build_offline_llama_like_tokenizer,
    build_tiny_openvla_model,
    ensure_openvla_importable,
    get_device,
    section,
)
from timm.models.vision_transformer import Block, VisionTransformer
from transformers.models.llama.modeling_llama import LlamaDecoderLayer
from transformers.optimization import get_cosine_schedule_with_warmup


def exp1_vla_registry_matrix() -> None:
    from prismatic.conf.vla import VLAConfig, VLARegistry

    section("4.1 真实源码解析：VLARegistry 全部预训练 / 微调配置矩阵")
    print(
        f"{'VLA ID':<42} {'GPUs':>4} {'GBS':>5} {'PBS':>4} {'GradAcc':>7} "
        f"{'LR':>8} {'Strategy':<16} {'FreezeVis':>9}"
    )
    for member in VLARegistry:
        cfg_cls = VLAConfig.get_choice_class(member.vla_id)
        cfg = cfg_cls()
        grad_acc = cfg.global_batch_size // cfg.per_device_batch_size // cfg.expected_world_size
        print(
            f"{cfg.vla_id:<42} {cfg.expected_world_size:>4d} {cfg.global_batch_size:>5d} "
            f"{cfg.per_device_batch_size:>4d} {grad_acc:>7d} {cfg.learning_rate:>8.1e} "
            f"{cfg.train_strategy:<16} {str(cfg.freeze_vision_backbone):>9}"
        )


def exp2_fsdp_wrap_unit_analysis() -> None:
    from prismatic.extern.hf.modeling_prismatic import PrismaticProjector

    section("4.2 FSDP Auto-Wrap 切分粒度模拟（dinosiglip_vit + llama2 + prismatic）")
    model = build_tiny_openvla_model(real_vit=False)

    wrap_classes = (Block, VisionTransformer, LlamaDecoderLayer, PrismaticProjector)
    counts = {cls.__name__: 0 for cls in wrap_classes}
    for _, module in model.named_modules():
        for cls in wrap_classes:
            if type(module) is cls:
                counts[cls.__name__] += 1

    print("微型模型中被 FSDP auto_wrap_policy 命中的核心子模块类型与数量：")
    for cls_name, cnt in counts.items():
        total_under = sum(
            sum(p.numel() for p in m.parameters())
            for _, m in model.named_modules()
            if type(m).__name__ == cls_name
        )
        print(f"  - {cls_name:<22}: {cnt:3d} 个实例 | 覆盖参数量 ≈ {total_under / 1e6:6.2f} M")


def exp3_grad_accumulation_and_scheduler() -> None:
    section("4.3 梯度累积 + 梯度裁剪 + Cosine Warmup 调度实测（单步训练闭环）")

    device = get_device()
    torch.manual_seed(0)
    tokenizer = build_offline_llama_like_tokenizer(32000)
    model = build_tiny_openvla_model(tokenizer.vocab_size, real_vit=False).to(device)
    model.train()

    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-4, weight_decay=0.0)
    scheduler = get_cosine_schedule_with_warmup(optimizer, num_warmup_steps=2, num_training_steps=6)

    grad_accum_steps = 2
    pixel_values = torch.randn(1, 6, 224, 224, device=device)
    input_ids = torch.tensor(
        [[1, 3, 4, 5, 25, 31818, 31971, 31866, 31857, 31914, 31756, 31744, 2]],
        device=device,
    )
    labels = input_ids.clone()
    labels[:, :-8] = -100
    attention_mask = torch.ones_like(input_ids, dtype=torch.bool)

    print(f"设备: {device}, grad_accum_steps={grad_accum_steps}, max_grad_norm=1.0")
    for step in range(1, 5):
        optimizer.zero_grad()
        accum_loss = 0.0
        for _ in range(grad_accum_steps):
            out = model(
                input_ids=input_ids,
                attention_mask=attention_mask,
                pixel_values=pixel_values,
                labels=labels,
            )
            loss = out.loss / grad_accum_steps
            loss.backward()
            accum_loss += loss.item()

        grad_norm = torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0).item()
        lr_now = scheduler.get_last_lr()[0]
        optimizer.step()
        scheduler.step()
        print(
            f"  step={step} | lr={lr_now:.6f} | loss={accum_loss:.4f} | "
            f"pre_clip_grad_norm={grad_norm:.3f}"
        )


def main() -> None:
    ensure_openvla_importable()
    exp1_vla_registry_matrix()
    exp2_fsdp_wrap_unit_analysis()
    exp3_grad_accumulation_and_scheduler()


if __name__ == "__main__":
    main()
