# bridge — 推理引擎与真实 Qwen3 RLVR 训练的融合桥接层

本目录把 [engine/](../engine/README.md)（Serving 推理引擎）直接接到 [training/](../training/README.md)（真实 Qwen3-0.6B + LoRA 后训练）的 GRPO Rollout 路径上，形成迷你版 **vLLM + veRL 一体化闭环**。

## 核心组件

| 文件 | 职责 |
| --- | --- |
| [qwen3_adapter.py](src/llm_system_bridge/qwen3_adapter.py) | `Qwen3PagedAdapter`：零权重拷贝包装活体 `reasoning_lab.model.Qwen3`（含 `q_norm / k_norm`、真实 RoPE、tied embeddings 与实时 LoRA `A/B` 权重），直接写入 `PagedKVCache` 并调用原生 **Metal MSL / Triton PagedAttention Decode Kernel**；利用 `last_token_indices` 跳过整段 Prefill 的 `151,936` 词表投影 |
| [grpo_rollout.py](src/llm_system_bridge/grpo_rollout.py) | `PagedRolloutEngine`：对外输出与 `reasoning_lab.generation.Sample` 完全兼容的轨迹与 `log_probs`（满足 GRPO 重要性比值 $\exp(\log\pi_\theta - \log\pi_{\text{old}}) \equiv 1$），内部启用跨题 **RadixPrefixCache (LFU)**、同题 **共享 Prefill + 真尾块 COW Fork**、EOS 早停与可选**生成期低置信度早停** |
| [test_bridge.py](tests/test_bridge.py) | 端到端对拍单测：非零 LoRA + 非对齐 Prompt 逐 Token / Logprob / GRPO 重要性比值对拍、原地更新 LoRA 无拷贝生效、跨题 Prefix Cache + COW Fork + 早停 KV 零泄漏 |
| [bench_qwen3_rollout.py](bench_qwen3_rollout.py) | 使用本地真实 **Qwen3-0.6B** 权重（`training/.local/models/qwen3-0.6b`）与真实 Countdown 题目，对比 `reasoning_lab.generation.generate_batch` 与 `PagedRolloutEngine` 的端到端吞吐、Prefill 压缩与 Prefix Cache 命中率 |

## 快速运行

在 `labs/llm-system/` 根目录执行：

```bash
# 运行桥接层对拍与集成测试（自动选择 MPS / CUDA / CPU）
make test-bridge

# 使用本地真实 Qwen3-0.6B 权重跑 8 题 × n=8（64 条轨迹）GRPO Rollout 对比基准
make bench-bridge
```
