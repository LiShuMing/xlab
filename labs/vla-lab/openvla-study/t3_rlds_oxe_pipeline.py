#!/usr/bin/env python3
"""专题 3 实验：RLDS / OXE 多数据集混合权重、多本体配置与合成 Batch 流水线。"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import numpy as np
import torch
from _common import build_offline_llama_like_tokenizer, ensure_openvla_importable, section
from PIL import Image
from torchvision import transforms


def load_pure_python_module(repo_root: Path, rel_path: str, module_name: str):
    """直接按路径加载纯 Python 模块（绕开 rlds/__init__.py 对 tensorflow/dlimp 的导入）。"""
    spec = importlib.util.spec_from_file_location(module_name, repo_root / rel_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def exp1_inspect_oxe_mixtures(repo_root: Path) -> None:
    section("3.1 真实源码解析：OXE_NAMED_MIXTURES（Open-X Magic Soup++ 采样配比）")

    mixtures_mod = load_pure_python_module(
        repo_root, "prismatic/vla/datasets/rlds/oxe/mixtures.py", "_oxe_mixtures"
    )
    mixtures = mixtures_mod.OXE_NAMED_MIXTURES

    print(f"已注册的命名数据集混合方案共 {len(mixtures)} 种:")
    for name, spec in mixtures.items():
        print(f"  - {name:<28}: {len(spec):2d} 个子数据集")

    magic_plus = mixtures["oxe_magic_soup_plus"]
    total_w = sum(w for _, w in magic_plus)
    print(
        f"\n旗舰模型 `oxe_magic_soup_plus`（共 {len(magic_plus)} 个数据集，权重和={total_w:.2f}）："
    )
    print(f"  {'数据集名称':<58} {'原始权重':>8} {'归一化占比':>10}")
    for ds_name, w in sorted(magic_plus, key=lambda x: -x[1])[:12]:
        print(f"  {ds_name:<58} {w:>8.3f} {w / total_w * 100:>9.2f}%")


def exp2_inspect_oxe_configs(repo_root: Path) -> None:
    section("3.2 不同机器人的多视角与状态/动作编码对比（来自 oxe/configs.py）")

    droid_stub = types.ModuleType("prismatic.vla.datasets.rlds.oxe.utils.droid_utils")
    droid_stub.zero_action_filter = lambda traj: True  # type: ignore[attr-defined]
    sys.modules["prismatic.vla.datasets.rlds.oxe.utils"] = types.ModuleType(
        "prismatic.vla.datasets.rlds.oxe.utils"
    )
    sys.modules["prismatic.vla.datasets.rlds.oxe.utils.droid_utils"] = droid_stub

    cfg_mod = load_pure_python_module(
        repo_root, "prismatic/vla/datasets/rlds/oxe/configs.py", "_oxe_configs"
    )
    cfgs = cfg_mod.OXE_DATASET_CONFIGS

    sample_keys = [
        "bridge_orig",
        "fractal20220817_data",
        "taco_play",
        "droid",
        "libero_spatial_no_noops",
    ]
    print(f"configs.py 共定义了 {len(cfgs)} 个机器人数据集契约；抽样对比如下：\n")
    print(f"{'Dataset':<26} {'Primary Cam':<20} {'Wrist Cam':<18} {'State':<12} {'Action'}")
    for k in sample_keys:
        if k not in cfgs:
            continue
        c = cfgs[k]
        print(
            f"{k:<26} {str(c['image_obs_keys']['primary']):<20} "
            f"{str(c['image_obs_keys'].get('wrist')):<18} "
            f"{c['state_encoding'].name:<12} {c['action_encoding'].name}"
        )


def exp3_synthetic_rlds_batch_transform() -> None:
    from prismatic.models.backbones.llm.prompting import PurePromptBuilder
    from prismatic.util.data_utils import IGNORE_INDEX, PaddedCollatorForActionPrediction
    from prismatic.vla.action_tokenizer import ActionTokenizer
    from prismatic.vla.datasets.datasets import RLDSBatchTransform

    section("3.3 合成 RLDS Batch -> 真实 RLDSBatchTransform -> PaddedCollatorForActionPrediction")
    tokenizer = build_offline_llama_like_tokenizer(32000)
    action_tokenizer = ActionTokenizer(tokenizer)

    to_tensor = transforms.Compose([transforms.Resize((224, 224)), transforms.ToTensor()])

    def dual_image_transform(img: Image.Image) -> torch.Tensor:
        t = to_tensor(img)
        return torch.cat([t, t], dim=0)

    batch_transform = RLDSBatchTransform(
        action_tokenizer=action_tokenizer,
        base_tokenizer=tokenizer,
        image_transform=dual_image_transform,
        prompt_builder_fn=PurePromptBuilder,
        predict_stop_token=True,
    )

    synthetic_rlds_samples = [
        {
            "dataset_name": b"bridge_orig",
            "action": np.array([[0.25, -0.40, 0.10, 0.0, 0.05, -0.20, 1.0]], dtype=np.float32),
            "observation": {
                "image_primary": np.random.randint(0, 255, size=(1, 256, 256, 3), dtype=np.uint8)
            },
            "task": {"language_instruction": b"Pick up the red bowl"},
        },
        {
            "dataset_name": b"fractal20220817_data",
            "action": np.array([[-0.10, 0.30, 0.50, -0.05, 0.0, 0.15, 0.0]], dtype=np.float32),
            "observation": {
                "image_primary": np.random.randint(0, 255, size=(1, 256, 256, 3), dtype=np.uint8)
            },
            "task": {"language_instruction": b"Open drawer"},
        },
    ]

    transformed = [batch_transform(s) for s in synthetic_rlds_samples]
    collator = PaddedCollatorForActionPrediction(
        model_max_length=tokenizer.model_max_length,
        pad_token_id=tokenizer.pad_token_id,
        padding_side="right",
    )
    batch: dict[str, torch.Tensor] = collator(transformed)

    print("真实 RLDSBatchTransform + Collator 输出：")
    for k, v in batch.items():
        if isinstance(v, torch.Tensor):
            print(f"  {k:<16}: shape={tuple(v.shape)}, dtype={v.dtype}")
        else:
            print(f"  {k:<16}: {v}")

    pad_positions = (~batch["attention_mask"][1]).nonzero(as_tuple=True)[0].tolist()
    valid_label_cnt = (batch["labels"][1] != IGNORE_INDEX).sum().item()
    print(f"\n较短样本（样本 1）右填充位置索引: {pad_positions}")
    print(f"较短样本参与 Loss 计算的标签数  : {valid_label_cnt} (7 个动作 token + 1 个 </s>)")


def main() -> None:
    repo_root = ensure_openvla_importable()
    exp1_inspect_oxe_mixtures(repo_root)
    exp2_inspect_oxe_configs(repo_root)
    exp3_synthetic_rlds_batch_transform()


if __name__ == "__main__":
    main()
