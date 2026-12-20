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
│   ├── src/llm_system_bridge/  # Qwen3PagedAdapter（零拷贝 + 分桶 CUDA Graph）+ PagedRolloutEngine（COW + RadixCache）
│   ├── tests/test_bridge.py    # 5 项端到端对拍（含分桶 CUDA Graph 热更新 LoRA + 2-step GRPO 闭环，FP32 gap == 0.0）
│   ├── bench_qwen3_rollout.py  # 真实 Qwen3-0.6B 64 路 Rollout 三方对比（Naive / Paged Eager / Paged+CUDA Graph）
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

# 2. 一键运行全量测试（engine 19 + training 52 + ruff + bridge 5 + mechanisms 3）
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

---

## 实测汇总（NVIDIA RTX 5070 Ti `sm_120`，15.92 GiB，WSL2 + CUDA 13 + Triton 3.6）

测试日期：`2026-12-20`，软件环境：Python `3.12.3`、PyTorch `2.11.0+cu130`、Triton `3.6.0`、Transformers `5.13.1`。全四层在 RTX 5070 Ti 上均通过测试（`engine CUDA 19/19`、`engine CPU 18/19 + 1 skipped`、`training 52/52 + ruff`、`bridge CUDA 5/5`、`mechanisms CUDA 3/3`）。

### 1. 真实 `Qwen3-0.6B` 64 路 GRPO Rollout 三方对照（`make bench-bridge`，BF16）

负载同上（8 道 Countdown 题 × `group_size=8` = 64 条轨迹，CUDA Graph 预捕获耗时 `3,546.2 ms` 单独计量，不混入稳态 Rollout 计时）：

| 实现路径 | 稳态耗时 | 生成吞吐 | 相对 `naive` | 生成 Token（EOS） | 峰值 KV 槽位 / COW |
| --- | ---: | ---: | ---: | ---: | :--- |
| `training` 原生 `generate_batch` | `19,301.3 ms` | `66.2 tok/s` | `1.00×` | `1,278`（45） | 逐题串行（单题峰值 `728` 槽） |
| `bridge` `PagedRolloutEngine`（Eager + Triton） | `4,642.9 ms` | `284.3 tok/s` | `4.29×` | `1,320`（42） | `138` 块（`2,208` 槽，56 COW） |
| **`bridge` `PagedRolloutEngine`（+ 分桶 CUDA Graph）** | **`1,238.4 ms`** | **`1,065.9 tok/s`** | **`16.10×`** | **`1,320`（42）** | **`138` 块（`2,208` 槽，31 replays）** |

- **关键结论**：分桶 CUDA Graph（使用独立隔离 scratch 物理块避免 padding 污染真实 KV，并跨桶共享 `graph_pool_handle`）在 WSL2 上直接消除每步 ~1,500 个 LoRA + Transformer 微核发射税，相对 Paged Eager 再提速 **`3.75×`**，稳态吞吐 **`1,065.9 tok/s`** 反超 Apple M4 Pro Metal MSL（`601.0 tok/s`）达 **`1.77×`**，且与 Eager 产出完全一致的 token 数与 EOS 分布。

### 2. Phase A3：真实 `Qwen3-0.6B` 等时间预算（90s）GRPO 三臂对照（`exp_phase_a_grpo.py`）

从本机 200 步 BF16 LoRA SFT adapter（`dev-full Pass@1 = 25.1% / Pass@4 = 46.5%`；`dev-40 Pass@1 = 58.1% / Pass@4 = 72.5%`）出发，在 RTX 5070 Ti 上各训练 90 秒（`paged` 臂默认开启分桶 CUDA Graph，LoRA 权重原位更新无需重捕获）：

| 实验臂 | Rollout 吞吐 | Rollout 占比 | 90s 完成步数 | 生成总 Token | 零方差跳过率 | Train-Infer `gap_mean` / `max` | 训后 `Pass@1` / `Pass@4` |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: |
| SFT 基线 | — | — | `0` | — | — | — | `58.1%` / `72.5%` |
| `naive_g4` (`G=4, B_p=1`) | `42.3 tok/s` | `79.4%` | `8` | `3,025` | `63.2%` | `0.01090 / 0.652` | `59.4%` / `72.5%` |
| `paged_g4_b4` (`G=4, B_p=4`, CG) | `201.8 tok/s` (`4.77×`) | `41.8%` | **`21` (`2.63×`)** | `7,593` | `60.6%` | `0.01053 / 0.704` | `59.4%` / `65.0%` |
| **`paged_g12_b4` (`G=12, B_p=4`, CG)** | **`486.8 tok/s` (`11.51×`)** | **`38.3%`** | **`21`（单步 3× 候选）** | **`16,772` (`5.54×`)** | **`46.5%`（`-16.7pp`）** | **`0.00909 / 0.775`** | **`59.4%` / `70.0%`** |

- **关键结论**：① WSL2 下 `naive_g4` 把 `79.4%` 预算耗在 Rollout 仅完成 8 步，而 `paged_g12_b4`（+ 分桶 CUDA Graph）把 Rollout 吞吐推高 **`11.51×`** 至 `486.8 tok/s`（反超 M4 Pro 的 `372.3 tok/s`）、90s 完成 **21 步**（超 M4 Pro 的 16 步）且将零方差死组率压低 **`16.7pp`**；② `paged_g12_b4` 的 BF16 `logprob_gap_mean = 0.00909` 不高于 `naive_g4`（`0.01090`），证实 Triton PagedAttention + 分桶 CUDA Graph 未引入额外 Train-Infer 分布漂移；③ 90s 短预算内 `dev-40 Pass@1` 小幅提升 `+1.3pp`，`Pass@4` 存在小样本波动，此对照用于验证系统吞吐与数值一致性，不代表长期收敛上限。

### 3. Phase A4 早停与 Phase B/C 跨硬件要点

- **Phase A4 早停（40 题 × `n=8`）**：首轮 `baseline_no_abort`（`6,133.0 ms`）含 ~3s 首次 CUDA Graph 懒捕获开销；复图后的稳态档位（`prune_p25 → prune_p50 → prune_p75`）耗时由 `3,360.9 ms` 降至 `2,876.7 ms`（`-14.4%`），峰值 KV 块降至 `181`（`-7.7%`），但在短答案 Countdown 上同步导致 `Pass@8` `77.5% → 70.0%`、`Maj@8` `60.0% → 47.5%`。
- **Phase 3 引擎与底层算子（详情见 [engine/RESULTS.md](engine/RESULTS.md) 与 [mechanisms/README.md](mechanisms/README.md)）**：
  - `M3.3` CUDA Graph 将 0.6B 单步延迟从 `30.268 ms` 压至 **`2.888 ms`（`293.4 tok/s`，`10.48×` 加速，超 M4 Pro `2.35×`）**；
  - `M3.5a` Triton PagedAttention（`B=16, ctx=256`）单层仅 **`0.049 ms`（相对 Gather+SDPA `123.25×`、相对 M4 Pro Metal MSL `10.4×`）**，24 层整步提速 **`7.01×`**；
  - `B1` 60 行手写 Triton FlashAttention-2 在 `N=8192` 耗时 **`1.83 ms`**（对比 M4 Pro 标量 Metal `599.6 ms` 快 **`327×`**），原生 CUDA SDPA 仅 **`0.99 ms`**（超 M4 Pro `11.5×`）。
