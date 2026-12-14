# llm-system — 一体化 LLM 推理引擎、RLVR 后训练与核心机制实验室

将推理引擎（`engine/`）、真实模型后训练（`training/`）、Serving×RLVR 融合桥接（`bridge/`）与底层机制微实验（`mechanisms/`）统一收敛为一个四层递进的 **LLM Systems 全栈实验台**，用一套环境、一个 `Makefile` 打通「**Serving 引擎 → RLVR 后训练 → 真实 Qwen3 GRPO 闭环 → Attention / Ring / SSM 机制边界**」：

```text
labs/llm-system/
├── Makefile            # 统一入口：setup / test / bench-engine / bench-bridge / bench-mechanisms / report
├── engine/             # 第 1 层（原 infer-engine）：零外部模型依赖的 mini-vLLM（M2.1–M3.5）
│   ├── src/infer_engine/   # Paged KV + COW、Continuous Batching、Radix Cache、动态投机解码、
│   │                       # Metal MSL / Triton PagedAttention、CUDA Graph、Sparse MoE
│   ├── tests/              # 19 项单测（CPU / MPS / CUDA）
│   └── RESULTS.md          # Apple M4 Pro MPS vs RTX 5070 Ti WSL2 跨硬件实测
├── training/           # 第 2 层（原 reasoning-lab）：真实 Qwen3 + LoRA 后训练与评测闭环
│   ├── src/reasoning_lab/  # HF 兼容 Qwen3、FP32 LoRA、SFT / GRPO（支持 rollout_backend=paged）、判题器
│   └── tests/              # 50 项 pytest + ruff 门禁
├── bridge/             # 第 3 层（融合桥接）：用 engine 直接驱动真实 Qwen3-0.6B (+ LoRA) GRPO Rollout
│   ├── src/llm_system_bridge/  # Qwen3PagedAdapter（零拷贝）+ PagedRolloutEngine（COW + RadixCache）
│   ├── tests/test_bridge.py    # 4 项端到端对拍（含 2-step GRPO 训练闭环，FP32 gap == 0.0）
│   ├── bench_qwen3_rollout.py  # 真实 Qwen3-0.6B 64 路 Rollout 吞吐对比
│   └── exp_phase_a_grpo.py     # Phase A3 等预算三臂 GRPO 对照 + Phase A4 置信度早停帕累托扫描
└── mechanisms/         # 第 4 层（核心机制微实验）：FlashAttention / Ring+Striped / Selective SSM
    ├── src/llm_mechanisms/     # 30 行 Online Softmax + Metal MSL/Triton FA2、Ring/Striped、Selective SSM
    ├── tests/test_mechanisms.py # 3 组数值对拍与容量边界单测（CPU / MPS / CUDA）
    └── bench_mechanisms.py     # N=512..8192 Roofline、Causal 负载均衡、SSM vs KV 交叉点与大海捞针
```

前置条件：
- **Apple Silicon macOS（MPS + 原生 Metal MSL）** 或 **Linux / WSL2 + NVIDIA CUDA（CUDA Graph + Triton）**；纯 CPU 亦可跑完整单元测试。
- Python `3.11+`、`uv`（运行 `make setup` 在 `training/.venv` 构建统一虚拟环境，其余模块自动复用）。

---

## 快速开始

```bash
cd labs/llm-system

# 1. 构建统一虚拟环境（由 training/uv.lock 锁定）
make setup

# 2. 一键运行全量测试（engine 19 + training 50 + ruff + bridge 4 + mechanisms 3）
make test

# 3. 运行各层实测基准
make bench-engine && make report   # 推理引擎 M2.1–M3.5 基准 + .local/report.html
make bench-bridge                  # 真实 Qwen3-0.6B 64 路 Rollout 对比
make bench-mechanisms              # FlashAttention / Ring+Striped / Selective SSM 基准
```

---

## 实测汇总（Apple M4 Pro GPU，24 GiB 统一内存）

### 1. 真实 Qwen3-0.6B 64 路 GRPO Rollout（`make bench-bridge`）

负载：本地真实 `Qwen3-0.6B`（28 层，`H=16, KVH=8, D=128, vocab=151,936`，BF16），8 道 Countdown 题 × `group_size=8` = 64 条轨迹：

| 实现路径 | 总耗时 | 生成吞吐 | 生成 Token（EOS） | 峰值 KV 槽位（并发 64 路） |
| --- | --- | --- | --- | --- |
| `training` 原生 `generate_batch` | `7,933.8 ms` | `184.9 tok/s` | `1,467`（34） | 逐题串行（若并发需 `5,824` 槽） |
| **`bridge` `PagedRolloutEngine`（COW Fork + Metal MSL）** | **`2,439.1 ms`（`3.25×`）** | **`601.0 tok/s`（`3.25×`）** | `1,466`（34） | **`134` 块（`2,144` 槽，省 `63.2%`）** |

### 2. Phase A3：真实 Qwen3-0.6B 等时间预算（90s）GRPO 三臂对照（`exp_phase_a_grpo.py`）

从同一份 Countdown SFT adapter（`dev-40 Pass@1 = 56.9%`, `Pass@4 = 65.0%`）出发，在 `bfloat16` 下各训练 90 秒（`accumulation=4, skip_zero_variance=True, loss_norm=max_tokens`）：

| 实验臂 | Rollout 吞吐 | Rollout 占比 | 90s 完成步数 | 零方差跳过率 | Train-Infer `gap_mean` / `max` | 训后 `Pass@1` | 训后 `Pass@4` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SFT 基线 | — | — | `0` | — | — | `56.9%` | `65.0%` |
| `naive_g4` (`G=4, B_p=1`) | `146.6 tok/s` | `63.3%` | `23` | `60.9%` | `0.0097 / 0.473` | `58.8%` | `70.0%` |
| `paged_g4_b4` (`G=4, B_p=4`) | `207.8 tok/s` (`1.42×`) | `53.9%` | **`29` (`+26.1%`)** | `59.0%` | `0.0103 / 0.675` | `56.9%` | `70.0%` |
| **`paged_g12_b4` (`G=12, B_p=4`)** | **`372.3 tok/s` (`2.54×`)** | **`32.5%`** | `16`（单步 3× 候选） | **`39.0%`（`-21.9pp`）** | **`0.0105 / 0.464`** | **`60.0%`（`+3.1pp`）** | **`70.0%`** |

- **关键结论**：① 引擎接入后 Rollout 占比从 `63.3%` 降至 `32.5%`，把系统瓶颈从 Rollout 推回反传；② 同等时间把 `group_size` 从 4 扩到 12，零方差死组率直降 **`21.9pp`** 并拿到最高 `Pass@1`（`60.0%`）；③ `naive` 与 `paged` 的 BF16 `logprob_gap_mean` 几乎一致（`0.0097` vs `0.0103–0.0105`），证明 Metal MSL Kernel 引入的额外均值漂移 `< 0.001`。

### 3. Phase A4：真实 Countdown 置信度早停帕累托扫描（40 题 × `n=8` = 320 轨迹，`window=8`）

| 策略 | 阈值 | 剪枝占比 | 总耗时 | 峰值 KV 块 | `Pass@1` | `Pass@8` | **`Maj@8`（多数投票）** |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `baseline_no_abort` | — | `0.0%` | `4,468.9 ms` | `191` | `53.4%` | `87.5%` | `50.0%` |
| `prune_p25` | `-10.478` | `9.1%` | `4,036.2 ms` (`-9.7%`) | `183` (`-4.2%`) | `52.2%` | `80.0%` | `50.0%` |
| `prune_p50` | `-10.021` | `22.2%` | `3,968.3 ms` (`-11.2%`) | `181` (`-5.2%`) | `51.9%` | `77.5%` | `50.0%` |
| **`prune_p75`** | `-9.623` | `33.1%` | **`3,884.0 ms` (`-13.1%`)** | **`176` (`-7.9%`)** | `51.9%` | `77.5%` | **`55.0%`（`+5.0pp`）** |

- **工程权衡**：剔除低置信度噪声轨迹在耗时 `-13.1%`、KV `-7.9%` 的同时将多数投票 **`Maj@8` 抬升 `+5.0pp`**，但也会误杀部分低初段置信度的罕见正解（`Pass@8` `87.5% → 77.5%`）。短输出任务上 Token 节省有限（`-5.8%`），长 CoT（`≥ 128 tokens`）收益更大。

### 4. Phase B & C：底层核心机制对拍（[mechanisms/README.md](mechanisms/README.md)）

- **B1 FlashAttention-2 Forward**：FP32 `< 1e-5` 对拍；`N=4096` HBM 流量降 **`129×`**（算术强度 `7.94 → 1,024 FLOPs/Byte`），`N=8192` 降 **`257×`**（`8,224 MB → 32 MB`，`2,048 FLOPs/Byte`）。
- **B2 RingAttention vs Striped Attention（$P=4$, Causal）**：输出误差 `5e-7`；Striped 交错切分将 Causal 负载不均衡比从 **`6.953×` 压平至 `1.012×`**。
- **C1 Selective SSM（Mamba）与大海捞针边界**：`L=16,384` 时 KV Cache 膨胀为 SSM 恒定状态的 **`512×`**，SSM 单步耗时（`0.096 ms`）反超 Attention（`0.360 ms`，**`3.75×` 更快**）；但在随机 6 位验证码回忆任务上，固定秩-$N$ 状态在 $K = 2N$ 时精确召回率从 **`100.0%` 断崖跌至 `0.0%`**（KV Cache 始终 `100.0%`），直观揭示 Hybrid（SSM + 周期性全注意力）的根本原因。
