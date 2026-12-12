# Phase 3 Roadmap（M3.1–M3.5）：面向 Reasoning & RLVR 负载的推理引擎演进方案

> 本文档面向后续执行研发的 Agent：基于 Phase 2（M2.1–M2.4）在 RTX 5070 Ti 上的实测结论（见 [RESULTS.md](RESULTS.md)），结合当前大推理模型（Long-CoT / Pass@k / GRPO Rollout / Step-level Confidence 过滤 / Sparse MoE）对推理引擎的核心诉求，给出可直接拆解落地的 **5 个里程碑（M3.1–M3.5）**、源码改造锚点、不变量测试与验收基准。

---

## 0. 背景与总目标

在 Phase 2 中，`infer-engine` 已完成单卡 mini-vLLM 核心机制（Static KV、Paged KV、Continuous Batching + Chunked Prefill + Preemption、Radix Prefix Cache、Speculative Decoding）并验证了 7 条路径 100% FP32 Token Parity 与物理块守恒。

但 [RESULTS.md](RESULTS.md) 暴露出两类关键约束，同时 Reasoning / RLVR（Reinforcement Learning with Verifiable Rewards）工作负载提出了三类新需求：

1. **现有系统瓶颈（来自 Phase 2 实测）**：
   - 24 层 Python Eager 每步约 `35–45 ms` 宿主发核税，掩盖了 Static KV、Chunked Prefill 与 Speculative Decoding 的真机加速；
   - `DecoderLayer.forward_paged` 逐序列循环调用 `PagedKVCache.gather_sequence_kv` 复制整条序列 KV，随并发与上下文增长成为带宽与延迟热点。
2. **Reasoning & RLVR 新负载特征**：
   - **80/20 Token 熵分布**（*Beyond the 80/20 Rule*, arXiv:2506.01939）：推理 CoT 中约 80% 为低熵确定性填充 token（$H_t < 10^{-2}$），仅 ~20% 为决定路径分叉的高熵 token（$H_t > 0.672$）；
   - **置信度筛选与 Rollout 遥测**：RLVR（High-Entropy Mask / CISPO / Pass@k）需要推理端直接产出每 token 的 `logprob` 与 `entropy`；数据合成阶段用 `token -> step -> response` 三级 top-k 平均 log-prob 筛选可替代高开销 MCTS（成本降 70%+）；
   - **同 Prompt 多路径并行采样**：Pass@k / GRPO（同 prompt 并发 $N = 8\sim 64$ 条 rollout）与 MCTS 树搜索要求前缀在 Prefill 完成瞬间即共享，且允许在非 block 对齐的分叉点做真正 Copy-on-Write（COW）；
   - **长短 CoT 混合重尾与 MoE 带宽墙**：线上长短 CoT 混跑易产生 straggler 拖尾；Sparse MoE 在小 batch Decode 下会因路由分散退化为读取全量专家权重。

**Phase 3 核心目标**：在不破坏 Phase 2 自包含特性与全部既有不变量的前提下，将 `infer-engine` 升级为 **Reasoning & RLVR-Ready 单卡推理引擎**。

---

## 1. 硬性约束与全局验收门禁

任何里程碑提交前，必须同时满足以下约束：

1. **自包含与离线**：所有改动严格限定在 `labs/infer-engine/` 内，不引入外部模型下载或跨 lab 强依赖；运行产物全部落盘 `.local/`。
2. **100% 既有对拍不回退**：`make test-cpu` 与 `make test-cuda` 全绿；原有 7 条路径 FP32 贪心 token-level parity 不得退化。
3. **物理块严格守恒**：每步调度及全部请求结束后，`BlockManager.check_invariants()` 必须通过（`used + free == num_blocks`，`refcount >= 0`，无泄漏、无双释放）。
4. **投机解码无损保证**：任意动态 $\gamma$ 或 Draft 优化后，拒绝采样分布与 Target 分布最大全变差距离（TVD）仍须 `< 0.02`。
5. **报告同步**：新增基准接入 `tools/bench_suite.py` 与 `tools/build_report.py`，并把实测结果更新到 `RESULTS.md`。

---

## 2. 优先级总览

| 优先级 | 里程碑 | 主题 | 主要改动文件 | 核心收益 |
| :---: | :--- | :--- | :--- | :--- |
| **P0** | **M3.1** | 熵感知动态 $\gamma$ 投机解码 + 消除全接受冗余 Draft Launch | `src/infer_engine/speculative.py` | 利用 80/20 熵律在高熵分叉点早停 Draft、低熵段拉长 $\gamma$；消除全接受分支额外 1 次模型发核 |
| **P0** | **M3.2** | 调度器原生采样与 GPU 融合遥测（`logprob` / `entropy` / `topk_conf`）+ 生成期置信度早停 | `src/infer_engine/scheduler.py` | 直接对接 RLVR Rollout 数据流；把离线低置信度过滤前置为生成期早停剪枝与 KV 立即回收 |
| **P0** | **M3.3** | Decode CUDA Graph 捕获 + 浅 Draft 对照基准 | `src/infer_engine/model.py`, `src/infer_engine/speculative.py`, `tools/bench_suite.py` | 破除 ~40ms Python Eager 发核税，使 Static KV / Chunked Prefill / Speculative 在真机呈现清晰正加速 |
| **P1** | **M3.4** | 真 COW 尾块 + `fork_sequence` + Prefill 完成即插 RadixCache / `SequenceGroup` | `src/infer_engine/paged_kv.py`, `src/infer_engine/scheduler.py`, `src/infer_engine/prefix_cache.py` | 原生支持 Pass@k / GRPO 组采样（$N$ 条共享 1 次 Prefill）与 MCTS 任意位置分叉零冗余共享 KV |
| **P2** | **M3.5** | Triton PagedAttention Decode Kernel + Mixed CoT 调度 + Sparse MoE FFN 带宽相变实验 | `src/infer_engine/model.py`, `src/infer_engine/paged_kv.py`, `src/infer_engine/scheduler.py`, `tools/bench_suite.py` | 消除 `gather_sequence_kv` 整表拷贝；量化长短 CoT 调度与 MoE batch 带宽墙相变 |

---

## 3. 分里程碑详细设计（Agent 执行规范）

### M3.1（P0）：熵感知动态 $\gamma$ 投机解码与冗余发核消除

**源码锚点**：
- `src/infer_engine/speculative.py`：`speculative_generate`（Draft 内循环 `L106–L130`、全接受补 KV 分支 `L168–L184`）、`SpeculativeResult`（`L21–L29`）

**问题分析**：
1. 当前 `gamma` 为常量（默认 4）：遇到高熵分叉 token 时，后续 Draft token 接受概率极低却仍强行跑完剩余步数；遇到连续低熵确定性段时又无法扩大批量验证红利。
2. 当 `accepted == k_steps`（全接受）时，`L181–L183` 单独发了一次 `draft_model.forward_dense(last_draft_in, ...)` 仅用于让 `draft_kv` 追平 `target_pos`，在 Eager 模式下多付一整次完整模型发核税。

**改造设计**：
1. **消除全接受冗余 Draft Launch**：
   - 维护状态变量 `draft_pending_tokens: list[int]`（正常拒绝后为 `[bonus_token]`；全接受后为 `[draft_tokens[-1], bonus_token]`）。
   - 下一轮 Draft 第 1 步直接以 2-token batch 调 `draft_model.forward_dense` 一次同步写入 `draft_kv` 并取末尾 logit，彻底省去 `L181–L183` 的额外调用。
2. **熵门控动态 $\gamma$（Entropy-Adaptive Speculation）**：
   - 在 `speculative_generate` 中增加可选参数：`dynamic_gamma: bool = False`、`min_gamma: int = 1`、`max_gamma: int = 8`、`entropy_stop_threshold: float | None = None`、`entropy_extend_threshold: float | None = None`。
   - Draft 每生成一个候选 token 时，基于 `d_prob = F.softmax(d_logits / max(temperature, 1.0), dim=-1)` 计算熵 $H_t = -\sum p \log(p + 10^{-12})$（greedy 模式同样用温度 1.0 的 softmax 分布算熵，不改变 greedy 选词）：
     - 若已生成步数 $\ge \text{min\_gamma}$ 且 $H_t > \text{entropy\_stop\_threshold}$：提前跳出 Draft 循环，立刻交由 Target 验证；
     - 若持续满足 $H_t < \text{entropy\_extend\_threshold}$：允许继续草拟至 `min(max_gamma, remaining)`。
   - 在 `SpeculativeResult` 中补充 `mean_draft_len` 与 `draft_forward_calls` 统计字段。

**必补测试（`tests/test_infer_engine.py`）**：
- `test_m31_speculative_pending_token_merge_parity`：验证消除全接受冗余 launch 后，greedy 与 Target-only 100% 逐 token 一致，且 `draft_forward_calls` 严格减少。
- `test_m31_entropy_adaptive_speculative_lossless`：开启 `dynamic_gamma=True` 后，greedy 100% parity；sampling 模式 12,000 次统计验证 TVD `< 0.02`。

**验收指标**：
- 在构造的“高/低熵交替”与“低接受率”合成场景下，记录动态 $\gamma$ 相比固定 $\gamma=4$ 的 `draft_forward_calls` 降幅、`accept_rate` 提升与 `wall_ms` 改善。

---

### M3.2（P0）：原生采样、GPU 融合熵/置信度遥测与生成期早停剪枝

**源码锚点**：
- `src/infer_engine/scheduler.py`：`SequenceRequest`（`L25–L60`）、`ContinuousBatchingEngine.step`（采样与写回 `L286–L329`）

**改造设计**：
1. **扩展 `SequenceRequest`**：
   - 采样配置：`temperature: float = 0.0`（`0.0` 保持确定性 greedy）、`top_p: float = 1.0`、`seed: int | None = None`；
   - 遥测开关与缓存：`record_token_metrics: bool = False`、`conf_top_k: int = 5`、`token_logprobs: list[float]`、`token_entropies: list[float]`、`token_topk_logprobs: list[float]`；
   - 早停配置：`min_step_conf_threshold: float | None = None`、`conf_window_size: int = 16`、`aborted_reason: str | None = None`。
2. **GPU 端融合指标计算（零额外同步点）**：
   - 在 `step()` 提取每个完成本步序列的 `last_logits`（形状 `[num_emit, vocab_size]`）后，在同一 CUDA kernel 序列中完成：
     - `log_probs = F.log_softmax(last_logits.float() / max(temp, 1.0), dim=-1)`
     - 采样或 `argmax` 得到 `next_tokens`；
     - 若开启遥测：一次性算出 `selected_lp`、`entropy = -(log_probs.exp() * log_probs).sum(-1)`、`topk_mean_lp = log_probs.topk(k, dim=-1).values.mean(-1)`，仅做一次批量 `.tolist()` 拷回 CPU。
3. **生成期 Confidence 早停剪枝**：
   - 每满 `conf_window_size` 个新生成 token，计算当前窗口平均 `token_topk_logprobs`；若低于 `min_step_conf_threshold`，将请求标记 `aborted_reason = "low_confidence"`，立即调用 `self.manager.free_sequence(req.seq_id)` 回收全部物理 KV 块并移入 `finished`（不插入 prefix cache）。

**必补测试（`tests/test_infer_engine.py`）**：
- `test_m32_telemetry_logprob_and_entropy_accuracy`：对比引擎返回的 `token_logprobs` / `token_entropies` 与独立 `forward_dense` 参考值误差 `< 1e-5`。
- `test_m32_low_confidence_early_abort_releases_kv`：触发低置信度早停后，验证 `aborted_reason == "low_confidence"`、提前终止长度 `< max_new_tokens`，且 `BlockManager.check_invariants()` 零泄漏。

**验收指标**：
- 在 `bench_suite.py` 新增 `bench_m32_confidence_pruning`：模拟 32 条 rollout 中 50% 为低置信度分支，统计早停相比全量跑完后过滤在 **总生成 token 数、峰值 KV 块占用、总 wall-clock 耗时** 上的节省比例。

---

### M3.3（P0）：Decode CUDA Graph 捕获与浅 Draft 投机真机加速验证

**源码锚点**：
- `src/infer_engine/model.py`：`MiniLLM.forward_dense`、`StaticKVCache`（`L124–L172`）
- `src/infer_engine/speculative.py`：`speculative_generate`
- `tools/bench_suite.py`：`bench_m21_concat_vs_static`、`bench_m23_chunked_prefill`、`bench_m24_speculative`

**问题分析**：
- `RESULTS.md` 明确指出：WSL2 + Python Eager 下每步 24 层发核税约 `35–45 ms`，导致 Static KV 反慢于 Concat KV、0.6B（24 层）Draft 投机解码反慢于 4B（24 层）Target（`0.49x`）。

**改造设计**：
1. **Static Decode CUDA Graph Runner**：
   - 新增 `CUDAGraphDecodeRunner`（可在 `model.py` 或新文件 `src/infer_engine/cuda_graph.py`）：
     - 预分配固定地址的 `static_input_ids [B, 1]`、`static_pos_cos/sin`（通过 GPU 标量/索引张量 `static_pos` 索引预计算 RoPE 表，避免把 Python `int` 烘死进 Graph）、`static_kv`（注意 `StaticKVCache.update` 需改为按固定 `max_seq_len` 配合 causal/valid mask 写入并读取，保证 Graph 内张量 shape 恒定）；
     - Warmup 3 次后用 `torch.cuda.CUDAGraph()` 捕获单步 Decode；回放时仅 `copy_()` 新 token 与位置索引并 `graph.replay()`。
   - CPU 环境下自动降级回 eager 路径，保证 `make test-cpu` 无痛通过。
2. **浅层 Draft 对照配置（模拟 EAGLE / 4 层草稿模型）**：
   - 在 `model.py` 新增预设 `QWEN_SHALLOW_DRAFT_CONFIG`（`num_layers=4`, `hidden_size=1024`, `intermediate_size=3072`），与 `QWEN_4B_CONFIG` 构成真机投机对照实验，验证 $\gamma T_{\text{draft}} + T_{\text{verify}} < (1 + \mathbb{E}[\text{accept}]) T_{\text{target}}$ 成立后的**真机正加速**。

**必补测试（`tests/test_infer_engine.py`）**：
- `test_m33_cuda_graph_decode_parity`（CUDA 上运行，CPU 上 `skipTest`）：验证 CUDA Graph Decode 与 `forward_dense` Eager 100% 逐 token 一致（BF16/FP32）。

**验收指标（CUDA 真机）**：
- 0.6B BF16 Decode Median ITL 从 Eager 的 `~45 ms` 显著下降（目标 `< 5–10 ms`）；
- Static KV + CUDA Graph 显著优于 Concat KV；
- 4 层浅 Draft（配合 75% 对齐模拟 + CUDA Graph）在 4B Target 上跑出 `> 1.5x` 真机加速（彻底翻转 Phase 2 的 `0.49x`）。

---

### M3.4（P1）：真 COW 尾块、`fork_sequence` 与 Prefill 即插 RadixCache（面向 Pass@k / GRPO / MCTS）

**源码锚点**：
- `src/infer_engine/paged_kv.py`：`BlockManager.allocate_slots`（`L106–L135`）、`PagedKVCache`
- `src/infer_engine/prefix_cache.py`：`RadixPrefixCache`
- `src/infer_engine/scheduler.py`：`ContinuousBatchingEngine.step`（`L215–L247`, `L300–L324`）

**改造设计**：
1. **实现真正的尾块 Copy-on-Write**：
   - 将 `allocate_slots` 改造（或在 `PagedKVCache` 暴露 `allocate_slots_with_cow(seq_id, num_new_tokens)`）：当待写入的 `logical_blk` 已有物理块 `old_bid` 且 `refcounts[old_bid] > 1` 时：
     1. 申请新物理块 `new_bid = alloc_block()`；
     2. 对所有层执行物理块拷贝：`k_pools[l][new_bid].copy_(k_pools[l][old_bid])`、`v_pools[l][new_bid].copy_(v_pools[l][old_bid])`；
     3. 替换 `page_tables[seq_id][logical_blk] = new_bid`，并 `dec_ref(old_bid)`。
   - 同步更新 `blocks_needed_for_append(seq_id, num_new_tokens)`：若尾块当前 `refcount > 1` 且仍有空槽位将被写入，需额外计入 `+1` 个 COW 块预算，防止调度器低估块需求导致 OOM。
2. **新增 `fork_sequence(src_seq_id, dst_seq_id)` 原语**：
   - `dst_seq_id` 直接复制 `src_seq_id` 的逻辑页表（含未满尾块！），并对页表中每个物理块调用 `inc_ref(bid)`，复制 `seq_lens[src_seq_id]`。后续两条分支各自 append token 时自动触发尾块 COW，前面所有满块永久零拷贝共享。
3. **Prefill 完成即插 RadixCache & `SequenceGroup(n=k)` 组采样**：
   - 在 `scheduler.py` 中，当请求首次满足 `req.is_prefill_done`（而非等到 `is_finished`）且 `prefix_cache is not None` 时，立即把所有已计算完成的完整 prompt blocks 插入 `RadixPrefixCache`；
   - 增加 `add_group_request(prompt_ids, n, max_new_tokens, ...)` 入口（或 `SequenceRequest.num_samples`）：同 prompt 的 $N$ 条 rollout 只执行 1 次 Prefill，完成瞬间通过 `fork_sequence` 派生出 $N$ 条 Decode 序列共享全部 Prompt KV。

**必补测试（`tests/test_infer_engine.py`）**：
- `test_m34_cow_fork_non_aligned_boundary_parity`：在非 `block_size` 对齐长度（如 `prompt_len = 23`, `block_size = 16`）上执行 `fork_sequence`，两条分支 append 不同 token，验证各自生成与独立运行 100% parity，且父块内容未被污染、块守恒严格成立。
- `test_m34_group_rollout_shared_prefill_and_invariants`：对 `n=8` 组采样，验证 Prefill 仅算 1 次、共享块 `refcount` 正确递增并在全部结束后归零。
- `test_m34_prefill_done_immediate_prefix_cache_hit`：同 prompt 两条并发请求错开 1 步到达，验证第 2 条无需等第 1 条 Decode 结束即可命中全部完整 prompt 块。

**验收指标**：
- 在 `bench_suite.py` 新增 `bench_m34_grpo_group_rollout`（8 prompts × `n=16` rollouts，prompt=256，gen=64）：对比「独立请求 vs `SequenceGroup` + COW」的 **峰值物理 KV 块数、总 Prefill 计算 token 数、端到端总耗时**。

---

### M3.5（P2）：Triton PagedAttention Decode Kernel + Mixed CoT 调度 + Sparse MoE 带宽相变实验

**源码锚点**：
- `src/infer_engine/model.py`：`DecoderLayer.forward_paged`（`L266–L313`）、新增可选 `MoEFFN`
- `src/infer_engine/scheduler.py`：`ContinuousBatchingEngine` 调度策略
- `tools/bench_suite.py`

**改造设计**：
1. **Triton PagedAttention Decode Kernel（消除 `gather_sequence_kv` 拷贝）**：
   - 对 `forward_paged` 中的纯 Decode 序列（`num_new_tokens == 1`），构建扁平 `block_tables [num_decode_seqs, max_num_blocks]` 与 `context_lens [num_decode_seqs]`，调用一个单文件 Triton kernel 直接按页表索引 `k_pools[l]` / `v_pools[l]` 计算 GQA attention（Prefill/Chunked Prefill 序列仍走现有 SDPA 路径；无 Triton 或 CPU 自动回退现有路径）。
2. **Mixed Short/Long CoT 重尾负载调度对比**：
   - 在 `ContinuousBatchingEngine` 增加可插拔策略 `scheduling_policy: str = "fifo"`（支持 `"fifo"` 与 `"sjf"` / `"decode_priority"`）。
   - 构造混合负载（80% 短回复 `max_new_tokens=32–64`，20% 长 CoT `max_new_tokens=512–1024`），在紧张 KV 池下对比 P50/P99 TTFT、P99 ITL 与抢占次数。
3. **Sparse MoE FFN 推理带宽相变对照（呼应 MoE 负载均衡）**：
   - 在 `ModelConfig` 增加可选字段 `num_experts: int = 0`、`num_experts_per_tok: int = 2`（默认 `0` 保持 Dense 不影响任何已有配置）。
   - 实现简易 `MoEFFN`（Router Linear + Top-k 路由 + 分组专家 SwiGLU），压测不同 batch size（`B = 1, 4, 16, 64`）以及均匀路由 vs 偏斜路由（模拟 Global LBL vs 无负载均衡）下的 Decode 吞吐与有效激活专家比例。

**必补测试（`tests/test_infer_engine.py`）**：
- `test_m35_triton_paged_attention_parity`（CUDA + Triton 可用时运行）：与 `gather_sequence_kv + _sdpa` 输出最大误差 `< 1e-3`（BF16）/ `< 1e-5`（FP32），greedy 100% parity。
- `test_m35_moe_forward_dense_and_paged_parity`：开启 MoE 后，No-Cache / Static / Paged 三路径 100% parity。

---

## 4. 建议执行顺序与验证命令

推荐由下游 Agent 按 **“先止血测出正加速 → 再打通 RLVR/Reasoning 核心能力 → 最后内核与 MoE 深化”** 的顺序增量交付，每个里程碑独立验证通过后再推进下一个：

```
M3.1 (动态 γ + 省冗余 launch)
  -> M3.2 (采样 + GPU 熵/置信度遥测 + 生成期早停)
  -> M3.3 (Decode CUDA Graph + 浅 Draft 真机正加速)
  -> M3.4 (真 COW + fork_sequence + SequenceGroup 组采样)
  -> M3.5 (Triton PagedAttention + Mixed CoT 调度 + Sparse MoE 实验)
```

每个里程碑完成后的标准验证命令：

```bash
cd labs/infer-engine

# 1. CPU 逻辑与不变量回归（任意开发机必跑）
make test-cpu

# 2. CUDA 真机正确性回归（含 CUDA Graph / Triton parity）
make test-cuda

# 3. 跑全量基准并刷新离线可视化报告
make bench
make report
```
