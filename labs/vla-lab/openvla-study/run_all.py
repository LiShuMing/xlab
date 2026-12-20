#!/usr/bin/env python3
"""一键顺序运行 OpenVLA 全部 6 个专题离线实验脚本并汇总结果。"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

SCRIPTS: list[tuple[str, str]] = [
    ("专题 1：动作表征与词表映射", "t1_action_tokenizer.py"),
    ("专题 2：双视觉融合与多模态前向", "t2_vision_and_forward.py"),
    ("专题 3：RLDS / OXE 数据管线", "t3_rlds_oxe_pipeline.py"),
    ("专题 4：预训练配置与 FSDP 策略", "t4_fsdp_training_strategy.py"),
    ("专题 5：LoRA 微调、部署与评测陷阱", "t5_lora_deploy_eval.py"),
    ("专题 6：架构演进（OpenVLA vs FAST vs OFT）", "t6_architecture_evolution.py"),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run all 6 OpenVLA study topic scripts")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional Markdown summary output path (e.g. .local/openvla-study-summary.md)",
    )
    args = parser.parse_args()

    base = Path(__file__).resolve().parent
    total_t0 = time.perf_counter()
    results: list[tuple[str, str, bool, float]] = []

    for title, fname in SCRIPTS:
        t0 = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, str(base / fname)],
            capture_output=True,
            text=True,
            check=False,
        )
        dt = time.perf_counter() - t0
        ok = proc.returncode == 0
        results.append((title, fname, ok, dt))
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {title:<38} ({fname}, {dt:.2f}s)")
        if not ok:
            print(proc.stdout[-800:])
            print(proc.stderr[-1200:])

    total_dt = time.perf_counter() - total_t0
    passed = sum(r[2] for r in results)
    print(f"\n总计: {passed}/{len(results)} 通过，总耗时 {total_dt:.2f}s")

    if args.out is not None:
        lines = [
            "# OpenVLA 6 专题离线实验回归汇总",
            "",
            f"- 通过率：`{passed}/{len(results)}`",
            f"- 总耗时：`{total_dt:.2f}s`",
            "",
            "| 专题 | 脚本 | 状态 | 耗时 |",
            "| :--- | :--- | :---: | ---: |",
        ]
        for title, fname, ok, dt in results:
            lines.append(f"| {title} | `{fname}` | {'PASS' if ok else 'FAIL'} | {dt:.2f}s |")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Saved summary -> {args.out}")

    if passed != len(results):
        sys.exit(1)


if __name__ == "__main__":
    main()
