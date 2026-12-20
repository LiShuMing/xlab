#!/usr/bin/env python3
"""专题 2 实验：双视觉融合、Projector、LayerScale 补丁与多阶段冻结策略。"""

from __future__ import annotations

import torch
from _common import build_tiny_openvla_model, ensure_openvla_importable, get_device, section
from timm.models.vision_transformer import LayerScale


def exp1_layerscale_patch() -> None:
    from prismatic.extern.hf.modeling_prismatic import ls_apply_patch

    section("2.1 HF 兼容性补丁验证：timm.LayerScale (gamma -> scale_factor)")
    ls = LayerScale(dim=64, init_values=1e-2)
    x = torch.randn(2, 16, 64)
    y_before = ls(x).clone()
    names_before = [n for n, _ in ls.named_parameters()]

    ls_apply_patch(ls)
    y_after = ls(x)
    names_after = [n for n, _ in ls.named_parameters()]
    max_diff = (y_before - y_after).abs().max().item()

    print(f"补丁前参数名: {names_before}")
    print(f"补丁后参数名: {names_after}")
    print(f"前向输出最大数值差异: {max_diff:.2e} (严格数学等价)")


def exp2_projector_comparison() -> None:
    from prismatic.util.nn_utils import FusedMLPProjector, LinearProjector, MLPProjector

    section("2.2 三种 Projector 结构与参数量对比（真实 DinoSigLIP -> Llama-2 7B 维度）")
    vision_dim, llm_dim = 1024 + 1152, 4096
    projectors = {
        "LinearProjector": LinearProjector(vision_dim, llm_dim),
        "MLPProjector (gelu-mlp)": MLPProjector(vision_dim, llm_dim),
        "FusedMLPProjector (OpenVLA采用)": FusedMLPProjector(vision_dim, llm_dim),
    }

    dummy_patches = torch.randn(1, 256, vision_dim)
    for name, proj in projectors.items():
        n_params = sum(p.numel() for p in proj.parameters()) / 1e6
        with torch.no_grad():
            out = proj(dummy_patches)
        print(f"  {name:<36} | params={n_params:6.2f} M | out={tuple(out.shape)}")


def exp3_dual_input_and_freeze_stages() -> None:
    section("2.3 HF 轨双路视觉融合 + 五种 Stage 冻结参数统计（镜像 freeze_backbones）")

    device = get_device()
    model = build_tiny_openvla_model(real_vit=False).to(device)

    pv = torch.randn(2, 6, 224, 224, device=device)
    with torch.no_grad():
        fused_patches = model.vision_backbone(pv)
        projected = model.projector(fused_patches)
    print(f"输入 pixel_values        : {tuple(pv.shape)}")
    print(f"vision_backbone 输出     : {tuple(fused_patches.shape)}")
    print(f"projector 输出           : {tuple(projected.shape)}")

    total_params = sum(p.numel() for p in model.parameters())
    stages = {
        "align": (False, True, False, False),
        "vla-train": (False, True, True, False),
        "vla-full-train (OpenVLA预训练默认)": (True, True, True, False),
        "vla-sandwich-train": (True, True, False, True),
        "vla-last-layer-train": (False, False, False, True),
    }
    print(f"\n微型模型总参数量: {total_params / 1e6:.2f} M")
    print(f"{'Stage':<36} {'Vision':<8} {'Proj':<8} {'LLM':<10} {'可训练参数':>12} {'占比':>8}")
    for stage_name, (vis_g, proj_g, llm_all_g, llm_last_g) in stages.items():
        model.vision_backbone.requires_grad_(vis_g)
        model.projector.requires_grad_(proj_g)
        model.language_model.requires_grad_(llm_all_g)
        if llm_last_g:
            model.language_model.model.layers[-1].requires_grad_(True)
            model.language_model.lm_head.requires_grad_(True)

        trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
        llm_desc = "ALL" if llm_all_g else ("LAST+HEAD" if llm_last_g else "FROZEN")
        print(
            f"{stage_name:<36} {('TRAIN' if vis_g else 'FROZEN'):<8} "
            f"{('TRAIN' if proj_g else 'FROZEN'):<8} {llm_desc:<10} "
            f"{trainable / 1e6:>10.2f} M {trainable / total_params * 100:>7.1f}%"
        )


def main() -> None:
    ensure_openvla_importable()
    exp1_layerscale_patch()
    exp2_projector_comparison()
    exp3_dual_input_and_freeze_stages()


if __name__ == "__main__":
    main()
