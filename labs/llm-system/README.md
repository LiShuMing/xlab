# llm-system — 一体化 LLM 推理引擎与 RLVR 后训练实验室

将原来的推理引擎实验（`infer-engine`）与后训练实验（`reasoning-lab`）统一收敛为三层递进的 **LLM Systems 全栈实验台**，用一套环境、一个 `Makefile` 打通「**Serving 推理引擎 → RLVR 后训练 → 真实 Qwen3 融合 Rollout**」完整闭环：

```text
labs/llm-system/
├── Makefile            # 统一入口：setup / test / bench-engine / bench-bridge / report / doctor
├── engine/             # 第 1 层（原 infer-engine）：零外部模型依赖的 mini-vLLM 推理引擎（M2.1–M3.5）
│   ├── src/infer_engine/   # Paged KV + COW、Continuous Batching、Radix Cache、动态投机解码、
│   │                       # Metal MSL / Triton PagedAttention、CUDA Graph、Sparse MoE
│   ├── tests/              # 19 项单测（CPU / MPS / CUDA）
│   └── RESULTS.md          # Apple M4 Pro MPS vs RTX 5070 Ti WSL2 跨硬件实测
├── training/           # 第 2 层（原 reasoning-lab）：真实 Qwen3 + LoRA 后训练与评测闭环
│   ├── src/reasoning_lab/  # 手写 HF 兼容 Qwen3、FP32 LoRA、SFT / GRPO、Countdown/Maze/SQL 判题
│   └── tests/              # 50+ 项 pytest + ruff 门禁
└── bridge/             # 第 3 层（融合桥接）：用 engine 直接驱动真实 Qwen3-0.6B (+ LoRA) GRPO Rollout
    ├── src/llm_system_bridge/
    │   ├── qwen3_adapter.py    # 零权重拷贝适配器（原生支持 LoRA 实时更新 + Metal MSL / Triton 内核）
    │   └── grpo_rollout.py     # PagedRolloutEngine（多题 Continuous Batching + COW Fork + RadixCache）
    ├── tests/test_bridge.py    # 逐 Token / Logprob / GRPO 重要性比值 (exp(new-old)==1) 对拍
    └── bench_qwen3_rollout.py  # 真实本地 Qwen3-0.6B 权重实测对比脚本
```

前置条件：
- **Apple Silicon macOS（MPS + 原生 Metal MSL）** 或 **Linux / WSL2 + NVIDIA CUDA（CUDA Graph + Triton）**；纯 CPU 亦可跑完整单元测试。
- Python `3.11+`、`uv`（运行 `make setup` 在 `training/.venv` 构建统一虚拟环境，`engine/` 与 `bridge/` 自动复用，无需重复建多份环境）。

---

## 推荐学习路线

1. **先学推理引擎底座（[engine/README.md](engine/README.md)）**：零下载秒跑，逐模块拆解 Static/Paged KV、Continuous Batching、Chunked Prefill、Radix Prefix Cache (LRU/LFU)、熵感知动态投机解码、Metal MSL / Triton PagedAttention 与 Sparse MoE 带宽墙；详见 [engine/PHASE3_ROADMAP.md](engine/PHASE3_ROADMAP.md) 与 [engine/RESULTS.md](engine/RESULTS.md)。
2. **再学真实模型后训练（[training/README.md](training/README.md)）**：拉取本地 `Qwen3-0.6B`，在 Countdown / Maze / SQL 三个程序可验证任务上跑通手写 Qwen3 + LoRA + SFT + GRPO 与实验归档。
3. **最后打通 Serving × RLVR 闭环（[bridge/README.md](bridge/README.md)）**：观察 `Qwen3PagedAdapter` 如何零权重拷贝接管活体 Qwen3 + LoRA，用跨题 Continuous Batching + 真尾块 COW Fork + 原生 Metal MSL PagedAttention 直接加速真实 GRPO 组采样。

---

## 快速开始

```bash
cd labs/llm-system

# 1. 构建统一虚拟环境（由 training/uv.lock 锁定）
make setup

# 2. 一键运行全部测试（engine 19 项 + training 50 项 + ruff + bridge 3 项对拍）
make test

# 也可分模块/分设备运行
make test-engine-cpu
make test-engine-mps      # Apple Silicon（含 Metal MSL PagedAttention 数值对拍）
make test-engine-cuda     # NVIDIA GPU（含 CUDA Graph 与 Triton PagedAttention 对拍）
make test-training
make test-bridge

# 3. 运行基准与报告
make bench-engine && make report   # 推理引擎 M2.1–M3.5 全套基准 + .local/report.html
make bench-bridge                  # 真实本地 Qwen3-0.6B GRPO Rollout 实测（需先在 training 执行 ./lab.sh fetch）
```

---

## 融合桥接层实测结果（真实 Qwen3-0.6B，Apple M4 Pro GPU）

负载：真实本地 `Qwen3-0.6B`（28 层，`H=16, KVH=8, head_dim=128, vocab=151,936`，`BF16`），8 道真实 Countdown 题 × `group_size=8` = **64 条轨迹**（`max_new_tokens=32`, `temperature=0.7`）：

| 实现路径 | 总耗时 | 生成吞吐 | 生成总 Token（EOS） | Prefill 压缩（相对 64 独立） | 峰值 KV 槽位（并发 64 路） |
| --- | --- | --- | --- | --- | --- |
| `training` 原生 `generate_batch`（逐题 `expand` + `torch.cat`） | `7,933.8 ms` | `184.9 tok/s` | `1,467`（34） | `8.0×` | 逐题串行（若并发需 `5,824` 槽） |
| **`bridge` `PagedRolloutEngine`（Continuous Batching + COW Fork + Metal MSL）** | **`2,439.1 ms`** | **`601.0 tok/s`** | `1,466`（34） | **`8.0×`** | **`134` 块（`2,144` 槽，省 `63.2%`）** |
| **提升对比** | **`3.25×` 加速** | **`3.25×` 吞吐** | 分布一致 | 56 次尾块真 COW | 零 `torch.cat` 拷贝 |

> **实测工程观察**：
> - **FP32 精确对拍与 GRPO 重要性比值**：在 `test_bridge.py` 中已验证非零 LoRA + 非对齐 Prompt 下 `PagedRolloutEngine` 与 `reasoning_lab.generation` 逐 token 与 `log_probs` 误差 `< 1e-4`，且相对 `response_log_probs` 的重要性比值 $\exp(\log\pi_\theta - \log\pi_{\text{old}}) \equiv 1.0000$；BF16 实机下第 14 token 出现 1-ULP 舍入分叉属低精度 Online-Softmax 与 MPS SDPA 的正常数值差异。
> - **Prefix Cache 粒度观察**：Countdown 题目的变动数字出现在第 ~12 个 token 处，早于第一个 `block_size=16` 边界，因此该模板下跨题前缀命中为 `0%`；若将公共指令前置超过 16 tokens（如系统提示词或 Maze/SQL 长指令）或减小 `block_size`，`PagedRolloutEngine` 内置的 Prefix-Aware Priming 会自动触发跨题 RadixPrefixCache 命中（见 `test_bridge.py` 实测）。
