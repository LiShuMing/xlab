# RTX 5070 Ti 单卡训练对照

## 环境与功能验收

NVIDIA GeForce RTX 5070 Ti（`sm_120`，`nvidia-smi` 报告 16,303 MiB），WSL2，
NVIDIA 驱动 610.88。实验使用 Python 3.12.3 和本机 PyTorch `2.10.0+cu128`。
项目锁定环境的依赖下载超时，本次所有数据均取自同一个已安装环境。
代码基线为 `8e5f6a4` 加本次 CUDA 训练改动。原始报告记录了工作区的 dirty 状态。

P0 使用原有 136,192 参数 Tiny 配置。从第 150 步保存的检查点恢复到第 300 步，
CUDA 重新加载验证 loss 为 `0.187129`。输入 `Ada likes ` 生成
`art. Ada reads every day.\n`，由 EOS 结束。另用小模型对拍了 CUDA FP32
连续训练与分段恢复，最终参数逐项相同。CPU/CUDA FP32 logits 对拍和
CPU 显式 Attention/SDPA 的 logits、梯度对拍均通过。测试共 11 项。

## 对照设置

使用 [cuda-bench.toml](../configs/cuda-bench.toml) 的 11,022,336 参数模型。
6 层、宽度 384、6 heads、head dim 64，batch 16，context 512。
256 篇原创合成文档先按文档划分为训练 205 篇和验证 51 篇。
每篇原始文本为 511 个 ASCII 字符。加载器会删除尾空格，少量预测位置因此填充 PAD。
三种配置固定 seed 42、初始权重、数据顺序、AdamW、学习率 0.001 和 120 次更新。
每次共处理 982,800 个有效 token。前 20 步更新参数，后 100 步计量，
窗口内共有 819,012 个非 PAD 目标。九份报告的数据指纹一致。

- FP32 显式 Attention 的 `float32_matmul_precision` 为 `highest`。
- BF16 使用 CUDA autocast，模型参数和优化器状态保持 FP32。
- BF16 + SDPA 强制 FlashAttention。三组均用 FP32 显式 Attention 计算验证 loss。
- 三种配置各启动三个独立进程，串行运行，轮换先后顺序。计时边界同步 CUDA，
  墙钟时间包含采样、H2D、计算、每步有限值检查、日志和优化器更新。
  验证、写检查点和 profiler 不计入。CUDA allocator 峰值在同一测量窗口统计。

## 实测结果

吞吐和最终验证 loss 取三次运行的中位数，括号内为最小值至最大值。
显存取三次中的最高值，单位 MiB，使用 PyTorch allocator 口径。
三组初始验证 loss 均为 5.722844。

| 训练路径 | 有效 tokens/s | 相对 FP32 | 峰值已分配显存 | 峰值保留显存 | 最终验证 loss |
| --- | ---: | ---: | ---: | ---: | ---: |
| FP32 显式 Attention | 141,698（141,076–142,705） | 1.00× | 2,059.5 | 2,276 | 1.218803 |
| BF16 显式 Attention | 170,846（170,474–173,817） | 1.21× | 1,943.2 | 2,230 | 1.155480 |
| BF16 + FlashAttention SDPA | 262,619（248,526–279,283） | 1.85× | 946.1 | 1,038 | 1.138424（1.129726–1.174270） |

在这组形状下，单独启用 BF16 将吞吐提高约 21%，已分配显存只下降约 6%。
显式路径仍会物化 Attention 分数和权重。保持 BF16、切换到 FlashAttention 后，
吞吐再提高约 54%，已分配显存再下降约 51%。这也说明只看 dtype 无法预测训练显存，
Attention 的中间张量和反向工作区同样需要纳入预算。

三组 loss 均下降，FlashAttention 组在 seed 固定时仍有重复间波动。
这份短训练只用于对照数值健康和训练成本，未检验通用语料上的质量差异。

### 短 trace

同形状另跑 8 个更新步，用 PyTorch profiler 采集其中连续 3 步。
下表是 trace 中对应事件的时长总和，不用于吞吐统计。

| 训练路径 | Host 发核调用次数 / 时间 | GPU kernel 累计时间 | H2D 次数 / 设备时间 |
| --- | ---: | ---: | ---: |
| FP32 显式 Attention | 1,188 / 35.0 ms | 155.3 ms | 6 / 25.0 µs |
| BF16 显式 Attention | 1,749 / 35.0 ms | 101.3 ms | 6 / 24.5 µs |
| BF16 + FlashAttention SDPA | 1,335 / 24.2 ms | 40.2 ms | 6 / 24.8 µs |

两组显式路径各有 108 次 `aten::bmm`，融合组为 0。
融合组记录了 18 次 FlashAttention 前向和 18 次反向，名称含 `flash` 的 GPU kernel
共 72 个，累计约 4.0 ms。相同的 H2D 设备拷贝量级不足以解释组间差异。
Host 发核和 GPU kernel 可能重叠，事件时间也受 profiler 影响，不能相加还原单步延迟。

## 复现

在训练目录执行。使用已安装并验证可用的 CUDA PyTorch，设置 `runner` 指向训练 CLI。
本机实测使用第二种入口。

```bash
runner=(.venv/bin/llm-lab)
# runner=(env PYENV_VERSION=general-3.12 PYTHONPATH=src python3 -m llm_lab.cli)
mkdir -p runs
run_dir=$(mktemp -d runs/cuda-bench-XXXXXX)
python3 - "$run_dir/synthetic-512.txt" <<'PY'
import random
import sys
from pathlib import Path

rng = random.Random(42)
terms = (
    "table index page row column query scan join sort group count key value "
    "plan buffer cache tuple filter lookup"
).split()
documents = []
for number in range(256):
    prefix = f"Document {number:03d}. "
    text = " ".join(rng.choices(terms, k=140))
    documents.append((prefix + text)[:511])
assert len(set(documents)) == 256 and all(len(doc) == 511 for doc in documents)
Path(sys.argv[1]).write_text("\n".join(documents) + "\n", encoding="ascii")
PY

orders=(
  "fp32-explicit bf16-explicit bf16-sdpa"
  "bf16-sdpa fp32-explicit bf16-explicit"
  "bf16-explicit bf16-sdpa fp32-explicit"
)
for round in 1 2 3; do
  read -r -a modes <<< "${orders[round-1]}"
  for mode in "${modes[@]}"; do
    "${runner[@]}" train --config configs/cuda-bench.toml --device cuda \
      --data "$run_dir/synthetic-512.txt" --precision "${mode%-*}" --attention "${mode#*-}" \
      --out "$run_dir/r$round-$mode" || exit
  done
done
```

本机原始 `report.json`、权重、日志和 `profile-*.json` 位于已忽略的
`runs/cuda-20261128-qGGYGY/`。
功能验收命令见 [训练 README](../README.md)。
