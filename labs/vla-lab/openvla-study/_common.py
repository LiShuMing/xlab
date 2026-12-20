#!/usr/bin/env python3
"""openvla-study 共享辅助工具（零硬编码宿主路径，离线零大模型下载）。

职责：
  - 根据 OPENVLA_DIR 环境变量（或显式参数）将外部 OpenVLA 源码加入 sys.path
  - 在未安装 dlimp / tensorflow 的轻量 .venv 下，无侵入 stub 掉 RLDS 顶层级联导入
  - 构造离线 Llama-2 兼容词表与微型随机权重 OpenVLAForActionPrediction
"""

from __future__ import annotations

import importlib.util
import os
import sys
import types
from pathlib import Path
from typing import Any

import torch
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import WhitespaceSplit
from transformers import PreTrainedTokenizerFast


def resolve_openvla_dir(explicit: Path | None = None) -> Path:
    """解析 OpenVLA 仓库目录（优先级：显式参数 > OPENVLA_DIR > $HOME/xwork/openvla）。"""
    if explicit is not None:
        return explicit.expanduser().resolve()
    env_val = os.environ.get("OPENVLA_DIR")
    if env_val:
        return Path(env_val).expanduser().resolve()
    return (Path.home() / "xwork" / "openvla").resolve()


def ensure_openvla_importable(openvla_dir: Path | None = None) -> Path:
    """将 OpenVLA 源码目录加入 sys.path，并在缺少 dlimp 时注入轻量 stub。"""
    repo_dir = resolve_openvla_dir(openvla_dir)
    if not (repo_dir / "prismatic").is_dir():
        raise FileNotFoundError(
            f"OpenVLA repo not found at {repo_dir}; set OPENVLA_DIR or run 'make clone'."
        )
    repo_str = str(repo_dir)
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)
    stub_rlds_if_missing()
    return repo_dir


def stub_rlds_if_missing() -> None:
    """在未安装 dlimp / tensorflow 的轻量 .venv 下，绕开 prismatic/__init__.py 级联导入。"""
    if importlib.util.find_spec("dlimp") is not None:
        return
    rlds_mod = types.ModuleType("prismatic.vla.datasets.rlds")
    rlds_mod.make_interleaved_dataset = None  # type: ignore[attr-defined]
    rlds_mod.make_single_dataset = None  # type: ignore[attr-defined]
    oxe_mod = types.ModuleType("prismatic.vla.datasets.rlds.oxe")
    oxe_mod.OXE_NAMED_MIXTURES = {}  # type: ignore[attr-defined]
    oxe_mod.get_oxe_dataset_kwargs_and_weights = None  # type: ignore[attr-defined]
    du_mod = types.ModuleType("prismatic.vla.datasets.rlds.utils.data_utils")
    du_mod.NormalizationType = None  # type: ignore[attr-defined]
    sys.modules.setdefault("prismatic.vla.datasets.rlds", rlds_mod)
    sys.modules.setdefault("prismatic.vla.datasets.rlds.oxe", oxe_mod)
    sys.modules.setdefault(
        "prismatic.vla.datasets.rlds.utils",
        types.ModuleType("prismatic.vla.datasets.rlds.utils"),
    )
    sys.modules.setdefault("prismatic.vla.datasets.rlds.utils.data_utils", du_mod)


def section(title: str) -> None:
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def get_device(force_cpu: bool = False) -> torch.device:
    if not force_cpu and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def build_offline_llama_like_tokenizer(vocab_size: int = 32000) -> PreTrainedTokenizerFast:
    """构造离线 Llama-2 兼容词表：0=<unk>, 1=<s>, 2=</s>, 29871=▁, 31744..31999=256 动作桶。"""
    vocab: dict[str, int] = {"<unk>": 0, "<s>": 1, "</s>": 2}
    words = [
        "In:",
        "What",
        "action",
        "should",
        "the",
        "robot",
        "take",
        "to",
        "pick",
        "up",
        "red",
        "bowl",
        "bowl?",
        "place",
        "it",
        "on",
        "table",
        "open",
        "drawer",
        "drawer?",
        "move",
        "cup",
        "cup?",
        "?",
        "Out:",
    ]
    next_id = 3
    for w in words:
        if w not in vocab:
            vocab[w] = next_id
            next_id += 1

    for idx in range(next_id, vocab_size):
        if idx == 29871:
            vocab["▁"] = idx
        elif idx >= vocab_size - 256:
            bin_idx = vocab_size - idx  # 1..256
            vocab[f"<act_bin_{bin_idx:03d}>"] = idx
        else:
            vocab[f"<tok_{idx}>"] = idx

    backend = Tokenizer(WordLevel(vocab=vocab, unk_token="<unk>"))
    backend.pre_tokenizer = WhitespaceSplit()
    tok = PreTrainedTokenizerFast(
        tokenizer_object=backend,
        bos_token="<s>",
        eos_token="</s>",
        unk_token="<unk>",
        model_max_length=2048,
    )
    tok.add_special_tokens({"pad_token": "<PAD>"})
    return tok


def build_tiny_openvla_model(
    vocab_size: int = 32000,
    real_vit: bool = False,
    openvla_dir: Path | None = None,
) -> Any:
    """实例化真实 OpenVLAForActionPrediction（离线随机权重，零下载）。"""
    ensure_openvla_importable(openvla_dir)
    from prismatic.extern.hf.configuration_prismatic import OpenVLAConfig
    from prismatic.extern.hf.modeling_prismatic import OpenVLAForActionPrediction

    norm_stats = {
        "bridge_orig": {
            "action": {
                "q01": [-0.03, -0.04, -0.03, -0.08, -0.08, -0.15, 0.0],
                "q99": [0.03, 0.04, 0.03, 0.08, 0.08, 0.15, 1.0],
                "mask": [True, True, True, True, True, True, False],
            }
        }
    }
    pad_to_multiple_of = 64
    config = OpenVLAConfig(
        vision_backbone_id="dinosiglip-vit-so-224px",
        llm_backbone_id="llama2-7b-pure",
        arch_specifier="no-align+fused-gelu-mlp",
        use_fused_vision_backbone=True,
        pad_token_id=vocab_size,
        pad_to_multiple_of=pad_to_multiple_of,
        norm_stats=norm_stats,
        n_action_bins=256,
        text_config={
            "vocab_size": vocab_size + pad_to_multiple_of,
            "hidden_size": 256,
            "intermediate_size": 512,
            "num_hidden_layers": 2,
            "num_attention_heads": 4,
            "num_key_value_heads": 4,
            "max_position_embeddings": 1024,
        },
        attn_implementation="sdpa",
    )
    if not real_vit:
        config.timm_model_ids = ["vit_tiny_patch16_224", "vit_tiny_patch16_224"]
        config.timm_override_act_layers = [None, None]
        config.image_sizes = [224, 224]

    return OpenVLAForActionPrediction(config)
