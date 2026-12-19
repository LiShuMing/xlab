#!/usr/bin/env python3
"""OpenVLA 源码结构解剖 + 256-bin 离散动作量化误差实测 + 与 LeRobot(pi0/smolvla) 对照。"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import pathlib
import subprocess
from dataclasses import dataclass

import numpy as np


class MinimalVocabTokenizer:
    """模拟 Llama2 32000 词表的最小桩对象，便于无需下载大权重即可直接驱动 OpenVLA ActionTokenizer。"""

    def __init__(self, vocab_size: int = 32000) -> None:
        self.vocab_size = vocab_size

    def __len__(self) -> int:
        return self.vocab_size

    def decode(self, token_ids, skip_special_tokens: bool = True) -> str:
        ids = token_ids.tolist() if hasattr(token_ids, "tolist") else list(token_ids)
        return " ".join(f"<act_{i}>" for i in ids)


@dataclass
class ModuleStats:
    rel_path: str
    lines: int
    classes: list[str]
    functions: list[str]


def inspect_python_file(base: pathlib.Path, rel: str) -> ModuleStats | None:
    path = base / rel
    if not path.is_file():
        return None
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
    funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
    return ModuleStats(rel_path=rel, lines=len(src.splitlines()), classes=classes, functions=funcs)


def git_rev(repo: pathlib.Path) -> str:
    if not (repo / ".git").exists():
        return "MISSING"
    out = subprocess.check_output(
        ["git", "-C", str(repo), "log", "-1", "--oneline"], text=True
    ).strip()
    return out


def run_openvla_tokenizer_check(openvla_dir: pathlib.Path) -> dict:
    """直接加载 OpenVLA 原仓 prismatic/vla/action_tokenizer.py 实测 256-bin 离散化误差。"""
    tok_path = openvla_dir / "prismatic/vla/action_tokenizer.py"
    if not tok_path.is_file():
        raise FileNotFoundError(f"Missing OpenVLA ActionTokenizer at {tok_path}")

    spec = importlib.util.spec_from_file_location("openvla_action_tokenizer", tok_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    dummy_tok = MinimalVocabTokenizer(vocab_size=32000)
    action_tok = mod.ActionTokenizer(dummy_tok, bins=256, min_action=-1, max_action=1)

    rng = np.random.default_rng(42)
    # 模拟 1000 步 7-DoF 归一化连续动作（Δx, Δy, Δz, Δrx, Δry, Δrz, gripper）
    continuous = rng.uniform(-1.0, 1.0, size=(1000, 7))
    discretized_bins = np.digitize(np.clip(continuous, -1.0, 1.0), action_tok.bins)
    token_ids = dummy_tok.vocab_size - discretized_bins
    reconstructed = action_tok.decode_token_ids_to_actions(token_ids)
    abs_err = np.abs(continuous - reconstructed)

    return {
        "vocab_size": dummy_tok.vocab_size,
        "action_token_id_range": (int(token_ids.min()), int(token_ids.max())),
        "action_token_begin_idx": int(action_tok.action_token_begin_idx),
        "theoretical_half_bin": 2.0 / 256.0 / 2.0,
        "empirical_mean_err": float(abs_err.mean()),
        "empirical_p99_err": float(np.percentile(abs_err, 99)),
        "empirical_max_err": float(abs_err.max()),
        "sample_in": np.round(continuous[0], 4).tolist(),
        "sample_ids": token_ids[0].tolist(),
        "sample_out": np.round(reconstructed[0], 4).tolist(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect OpenVLA vs LeRobot VLA architectures")
    parser.add_argument(
        "--openvla-dir", type=pathlib.Path, default=pathlib.Path.home() / "xwork/openvla"
    )
    parser.add_argument(
        "--lerobot-dir", type=pathlib.Path, default=pathlib.Path.home() / "xwork/lerobot"
    )
    parser.add_argument("--out", type=pathlib.Path, default=pathlib.Path(".local/vla-compare.md"))
    args = parser.parse_args()

    tok_res = run_openvla_tokenizer_check(args.openvla_dir)

    openvla_files = [
        "prismatic/vla/action_tokenizer.py",
        "prismatic/models/backbones/vision/dinosiglip_vit.py",
        "prismatic/models/vlms/prismatic.py",
        "prismatic/models/vlas/openvla.py",
        "vla-scripts/finetune.py",
        "vla-scripts/deploy.py",
    ]
    lerobot_files = [
        "src/lerobot/policies/pi0/modeling_pi0.py",
        "src/lerobot/policies/smolvla/modeling_smolvla.py",
        "src/lerobot/envs/factory.py",
        "src/lerobot/datasets/lerobot_dataset.py",
    ]

    ov_stats = [s for f in openvla_files if (s := inspect_python_file(args.openvla_dir, f))]
    lr_stats = [s for f in lerobot_files if (s := inspect_python_file(args.lerobot_dir, f))]

    lines = [
        "# 两代 VLA 源码静态解剖与离散动作量化实测",
        "",
        f"- **OpenVLA**：`{git_rev(args.openvla_dir)}`",
        f"- **LeRobot**：`{git_rev(args.lerobot_dir)}`",
        "",
        "## 1. OpenVLA `ActionTokenizer` 256-bin 离散化实测（真实导入原仓代码）",
        "",
        f"- 词表规模：`{tok_res['vocab_size']}`；动作占用末尾 Token ID 区间：`{tok_res['action_token_id_range']}`（`action_token_begin_idx={tok_res['action_token_begin_idx']}`）",
        f"- 归一化区间 `[-1, 1]` 下理论半格量化误差：`{tok_res['theoretical_half_bin']:.5f}`",
        f"- 1000 步 7-DoF 随机轨迹实测误差：Mean=`{tok_res['empirical_mean_err']:.5f}` · P99=`{tok_res['empirical_p99_err']:.5f}` · Max=`{tok_res['empirical_max_err']:.5f}`",
        "- 样本对比：",
        f"  - 输入连续动作：`{tok_res['sample_in']}`",
        f"  - 离散 Token ID：`{tok_res['sample_ids']}`",
        f"  - 解码还原动作：`{tok_res['sample_out']}`",
        "",
        "> 工程启示：若某关节行程为 ±100 mm，单步 256-bin 量化步长约 `0.78 mm`（半格误差 `0.39 mm`）；"
        "且逐维自回归解码 7 个 token 耗时随维数线性增长，难以满足双臂 14-DoF × 50 步 Action Chunk 的高频连续控制——"
        "这就是新一代 VLA（LeRobot `pi0` / `smolvla`）全面转向 Flow Matching 连续动作块的直接根因。",
        "",
        "## 2. 核心源码文件体量与符号速查",
        "",
        "### OpenVLA（第一代：自回归离散 Token VLA）",
        "",
        "| 文件 | 行数 | 关键类 | 顶层函数 |",
        "| :--- | ---: | :--- | :--- |",
    ]
    for s in ov_stats:
        lines.append(
            f"| `{s.rel_path}` | {s.lines} | {', '.join(f'`{c}`' for c in s.classes[:5]) or '—'} | "
            f"{', '.join(f'`{f}`' for f in s.functions[:5]) or '—'} |"
        )

    lines.extend(
        [
            "",
            "### LeRobot（新一代：Flow Matching / Action Chunking / 标准化数据集）",
            "",
            "| 文件 | 行数 | 关键类 | 顶层函数 |",
            "| :--- | ---: | :--- | :--- |",
        ]
    )
    for s in lr_stats:
        lines.append(
            f"| `{s.rel_path}` | {s.lines} | {', '.join(f'`{c}`' for c in s.classes[:5]) or '—'} | "
            f"{', '.join(f'`{f}`' for f in s.functions[:5]) or '—'} |"
        )

    report = "\n".join(lines) + "\n"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Saved report -> {args.out}")


if __name__ == "__main__":
    main()
