# Phase 4 设计文档：基于 `pretrain-index` 知识图谱与 Workbench 范式的 `llm-system` 演进方案

> **文档定位**：本文档结合公开预训练知识库与类型化轻量图谱 [`pretrain-index`](https://pretrain-index.pages.dev/#workbench)（`v0.5.1`，CC0-1.0，收录 354 项主源技术规格、1,450 条类型化边、39 套前沿模型配方、24 份实验室硬件档案、14 份排障 Playbook 与 17 个开放问题），系统盘点 [`labs/llm-system/`](README.md) 四层架构的**当前实现现状**，并逐项剖析可借鉴的**工程范式**与**16 项核心技术细节**，形成可分阶段落地的 Phase 4 设计蓝图。
>
> **接口与证据核验口径**：`pretrain-index` 声明的无状态 Streamable HTTP MCP 入口（`POST /mcp`，13 个只读工具 + 3 个资源，支持本地 `npm run mcp`）在静态托管镜像 `pretrain-index.pages.dev/mcp` 上返回 `HTTP 405`；本文档所有技术条目、图谱关系、超参默认值、100-Step 冒烟信号与主源观测均直接核验自同源在线静态接口（`/api/v1/manifest.json`、`/api/v1/index.jsonl`、`/api/v1/graph.json`、`/api/v1/recipes`、`/api/v1/playbooks`、`/api/v1/open-problems` 与 `/static/v1/techniques/<id>.json`）。文中尚未落地的路径、脚本与字段均以纯文本标示为“规划项”，不作为已实现声明。

---

## 1. `labs/llm-system` 当前实现现状全景盘点

[`labs/llm-system/`](README.md) 已完成 Phase 2–Phase 3 建设，收敛为四层单向依赖的 LLM Systems 全栈实验台（依赖约束见 [AGENTS.md](AGENTS.md)：`bridge/` 仅向下依赖 `engine/` 与 `training/`，底三层严禁反向导入 `bridge/`）。

### 1.1 四层现状与源码锚点总览

| 层级 | 目录与核心源码 | 已落地能力与实测基线 | 已对齐的 `pretrain-index` 最佳实践 | 当前瓶颈与主要缺口 |
| :--- | :--- | :--- | :--- | :--- |
| **第 1 层：Serving 引擎** | [engine/src/infer_engine/](engine/src/infer_engine/)：`model.py`、`paged_kv.py`、`scheduler.py`、`prefix_cache.py`、`speculative.py`、`cuda_graph.py`、`paged_attention.py` | Mini-vLLM 全链路（M2.1–M3.5）：Static/Paged KV + 真尾块 COW Fork、Continuous Batching + Chunked Prefill + `fifo/sjf/decode_priority`、Radix Prefix Cache (LRU/LFU)、熵感知动态 $\gamma$ 投机解码（`2.80×`）、Metal MSL / Triton 零拷贝 PagedAttention（单层 `123×`）、CUDA Graph（`10.48×`）、8E Top-2 Sparse `MoEFFN`；CPU/MPS/CUDA 19 项单测全绿（详见 [engine/RESULTS.md](engine/RESULTS.md)） | `grouped-query-attention`、`rope-and-context-extension`、`swiglu-and-gated-ffns`、`pre-ln-rmsnorm`、`cuda-graphs-and-expandable-segments`（推理侧） | ① Paged KV 为全层同构满上下文，尚不支持 SWA 滑动窗口滚动淘汰或跨层 KV 共享（CLA/YOCO）；<br>② `MoEFFN` 仅有合成 `learned/uniform/skewed` 路由，缺少真实动态偏置负载均衡、Shared Expert 与 LatentMoE；<br>③ 4L 浅草稿依赖合成对齐包装器，尚无原生 MTP 自投机头；<br>④ 16-bit 下 `T=1` GEMV 与 `T=k+1` Verify GEMM 存在归约误差导致的 argmax 翻转 |
| **第 2 层：RLVR 后训练** | [training/src/reasoning_lab/](training/src/reasoning_lab/)：`model.py`、`training.py`、`generation.py`、`config.py`、`runs.py`、`evaluation.py`、`runtime.py`、`report.py` | 真实 `Qwen3-0.6B`（28 层，`V=151,936`）+ FP32 LoRA + SFT/GRPO + 程序判题器（Countdown/Maze/SQL）；严格 `protocol` 哈希、不可变数据快照、optimizer 边界原子 resume、2000 次聚类 paired bootstrap 评测、Chrome Trace 与系统内存/swap 监控；52 项 pytest + ruff 门禁（详见 [training/README.md](training/README.md) 与 [training/docs/DESIGN.md](training/docs/DESIGN.md)） | `qk-norm`、`token-sum-gradient-accumulation-fix`（`sft_loss_sum` 按全局有效 token 求和归一化）、`fp32-precision-islands-and-wd-masks`（RMSNorm/LoRA/CE 强制 FP32） | ① `sft_loss_sum` 与 `response_log_probs_batch` 仍完整物化 `[B, max_resp, 151936]` FP32 logits，大词表显存峰值突出；<br>② 优化器仅固定 `AdamW` + 静态 `clip_grad_norm_` + 恒定 LR，无 WSD/Souping/CWD/ZClip/Muon 消融臂；<br>③ 遥测偏重 loss/grad_norm/系统内存，缺少 `||ΔW||/||W||`、`max_attn_logit`、`log-Z`、激活峰度等机制级前兆指标；<br>④ 激活检查点仅支持整层 `checkpoint(run, x)`，且样本未做 packing（默认 `microbatch=1`） |
| **第 3 层：Serving × RLVR 桥接** | [bridge/src/llm_system_bridge/](bridge/src/llm_system_bridge/)：`qwen3_adapter.py`、`grpo_rollout.py`；[bridge/bench_qwen3_rollout.py](bridge/bench_qwen3_rollout.py)、[bridge/exp_phase_a_grpo.py](bridge/exp_phase_a_grpo.py) | 零拷贝包装活体 `Qwen3 (+ LoRA)`，接入 Paged KV + COW Fork + RadixCache + 分桶 CUDA Graph（独立 scratch 物理块防 padding 污染），RTX 5070 Ti 64 路 Rollout 达 `1,065.9 tok/s`（`16.10×`），90s GRPO 将 Rollout 占比从 `79.4%` 压至 `38.3%`；5 项端到端对拍单测全绿 | 零拷贝权重共享、分桶 CUDA Graph、生成期低置信度早停剪枝 | ① BF16 下仍存在 `cached_full_logprob_gap_mean ≈ 0.009–0.010`、`max ≈ 0.46–0.77` 的 Train-Infer 分布漂移，尚未从算子归约序层面量化拆解；<br>② GPU 融合产出的每 token `entropy / topk_conf` 仅用于早停剪枝，尚未回流进 `grpo_loss` 做风险/高熵加权；<br>③ 评测停留在 `Pass@1 / Pass@4 / Pass@8`，未测 `Pass@k (k=1..64)` 上界曲线 |
| **第 4 层：底层机制微实验** | [mechanisms/src/llm_mechanisms/](mechanisms/src/llm_mechanisms/)：`flash_attention.py`、`ring_attention.py`、`selective_ssm.py`；[mechanisms/bench_mechanisms.py](mechanisms/bench_mechanisms.py) | B1 FlashAttention-2（30 行 PyTorch + 60 行 Metal MSL / Triton，`N=8192` HBM 降 `257×`、Triton `1.83 ms`）、B2 Ring vs Striped Attention（Causal 倾斜从 `6.953×` 压平至 `1.012×`）、C1 Selective SSM（`L=16384` 状态省 `512×`，但随机 6 位验证码回忆在 `K=2N` 从 `100%` 跌至 `0%`）；3 组对拍单测全绿 | `flash-attention-training-backward`（Forward 部分）、`context-parallelism-ring-ulysses`、`striped-attention-loongtrain-2d-cp`、`mamba-2-structured-state-space`（S6 递推核） | 缺少 2025–2026 最核心的三类架构机制对拍：① **MLA 权重吸收**；② **Gated DeltaNet 与 3:1 Hybrid 交错回忆**（紧接 C1 容量断崖）；③ **Post-SDPA Gated Attention 与 Quiet Softmax（`softmax1`）抑制 Attention Sink** |

### 1.2 基于 Lite-Graph 1-Hop 演化边的直接延伸地图

将 `labs/llm-system` 当前技术节点输入 `pretrain-index` 的 1,450 条类型化边（`evolved_from` / `synergizes_with` / `requires` / `conflicts_with`），自动推导出与现有基础衔接最紧密的演进脉络：

```text
grouped-query-attention        ──(evolved_from)──▶ multi-head-latent-attention (T1)
                               ──(evolved_from)──▶ cross-layer-kv-sharing-yoco-cla (T1)
mamba-2-structured-state-space ──(evolved_from)──▶ gated-deltanet-linear-attention (T1)
                               ──(synergizes)────▶ hybrid-ssm-transformer-interleaving (T1)
swiglu-and-gated-ffns          ──(evolved_from)──▶ gated-attention (T1)
adamw-decoupled                ──(evolved_from)──▶ cautious-weight-decay (T1)
                               ──(evolved_from)──▶ muon-optimizer (T1)
cosine-lr-schedule             ──(evolved_from)──▶ wsd-schedule (T1) ──(synergizes)──▶ checkpoint-averaging-wsm (T1)
moe-aux-load-balance-loss      ──(evolved_from)──▶ aux-loss-free-moe-balancing (T2)
                               ──(evolved_from)──▶ fine-grained-and-shared-experts-moe (T1) ──▶ latent-moe-projected-experts (T2)
token-sum-gradient-accum-fix   ──(synergizes)────▶ batch-invariant-deterministic-kernels (T1)
                               ──(synergizes)────▶ document-packing-intra-doc-masking (T1)
```

---

## 2. 工程范式与 Workbench/MCP 架构借鉴

`pretrain-index` 的核心竞争力不仅是知识覆盖面，更是其 **Markdown-first + 类型化图谱 + 渐进式披露 + 零框架离线工作台** 的工程治理体系。在 `labs/llm-system/` 引入这套范式，可显著提升人机协同研究与自主 Agent 迭代效率。

### 2.1 声明式机制依赖图与 `stack-check` 静态预检

- **现状**：[`training/src/reasoning_lab/config.py`](training/src/reasoning_lab/config.py) 的 `Config.validate()` 通过零散 `if` 判断校验少量互斥字段；而跨 4 层（例如 `engine/` 的 CUDA Graph 与 `paged_kv` scratch block、BF16 与 GRPO `max_logprob_gap`、MoE 路由模式与负载均衡策略）的组合约束仅停留在注释或文档中。
- **借鉴设计**：在 `labs/llm-system/` 建立轻量的静态规则清单（规划文件：`stack_graph.json` 或 Python 声明式表），复刻 `pretrain-index` 的 4 种边语义（`requires`、`conflicts_with`、`synergizes_with`、`evolved_from`），并暴露 `make stack-check` / CLI 校验入口。首批硬性规则包括：

| 组合关系类型 | 左侧机制 / 开关 | 右侧机制 / 开关 | 约束说明与拦截理由 |
| :--- | :--- | :--- | :--- |
| `conflicts_with` | `gradient_checkpointing=True` | `kv_cache`（推理缓存） | 重计算不保留中间激活，与推理缓存语义互斥 |
| `conflicts_with` | `bf16-cross-entropy` | `fp32-precision-islands` | 大词表 `V=151,936` 下 BF16 `log_softmax` 累加精度退化，破坏 GRPO 重要性比值门禁 |
| `conflicts_with` | `aux-loss-free-moe-balancing` | `moe-aux-load-balance-loss` | 动态偏置与辅助梯度惩罚同时开启会导致路由震荡 |
| `conflicts_with` | `cuda-graph`（全步捕获） | `zero_grad(set_to_none=True)` | `set_to_none=True` 会改变梯度缓冲区地址，破坏静态 CUDA Graph 内存绑定 |
| `requires` | `bridge` 分桶 CUDA Graph | `scratch_block_id` 隔离物理块 | Padding 槽位必须写入独立 scratch 块，否则污染真实序列 KV |
| `requires` | `dtype=bfloat16` + `stage=grpo` | `grad-enabled old/ref scoring` + `max_logprob_gap` | MPS/CUDA 下 `no_grad` 与可求导前向存在内核差异，必须统一前向路径并设漂移门禁 |
| `requires` | `gated-deltanet` | `L2 key normalization (||k_t||_2 = 1)` | 未归一化时 Householder 因子 $(I - \beta_t k_t k_t^\top)$ 特征值失稳发散 |
| `synergizes_with` | `wsd-schedule` | `checkpoint-averaging-wsm` + `--adapter` 分叉 | 稳态检查点无固定衰减视界，天然适配低成本分支消融与尾段 Souping |

### 2.2 证据分级、规模外推诚实性与负结果台账

- **现状**：[`README.md`](README.md) 与 [`engine/RESULTS.md`](engine/RESULTS.md) 已如实记录多项负结果（例如 Phase A4 在短 Countdown 上剪枝拉低 `Pass@8`、BF16 随机权重投机接受率跌至 `33.3%`），但缺少结构化 Schema，难以跨硬件与跨实验检索。
- **借鉴设计**：在每次基准 JSON 产物与 [`training/docs/LEARNING.md`](training/docs/LEARNING.md) 的实验卡（`decision.md`）中统一增加 4 个字段：
  1. `evidence_tier`：`L1_cross_hw_verified`（MPS + CUDA 双端实测通过）/ `L2_single_hw_verified`（单硬件实测）/ `L3_cpu_parity_only`（仅 CPU 数值对拍）/ `L4_hypothesis`（待验证假设）；
  2. `scale_validity`：`tiny-synthetic`（合成权重机制验证）/ `0.6b-real-lora`（真实 Qwen3-0.6B LoRA）/ `scale-inverted-warning`（如 MTP 在 `<1B` 可能中性或负收益，仅作机制/自投机验证）；
  3. `blast_radius`：`config-only` / `local-module` / `optimizer-loop` / `distributed-kernel` / `data-pipeline`；
  4. `observations[]`（强制区分 `outcome: positive | mixed | negative`，并附带硬件、精度、随机种子与实测指标定位）。

### 2.3 症状驱动排障 Playbook（`diagnose <symptom>`）与 100-Step 廉价信号

- **现状**：[`training/docs/LEARNING.md`](training/docs/LEARNING.md#L30-L38) 仅列有 7 条偏训练侧的排障提示。
- **借鉴设计**：建立覆盖四层的 **LLM-System 症状诊断表**（规划文件：`PLAYBOOKS.md` 及对应结构化索引），将高频故障映射为“**首查 3 信号 → 廉价验证检查 → 按 `blast_radius` 递增的干预动作**”：
  - `grpo-zero-variance-collapse`（全组同分死组率 > 60%）→ 查 `mixed_groups`、`reward_mean`、回答截断率 → 降课程难度 / 扩 `group_size`（借助 `bridge` Paged Rollout）/ 补 SFT；
  - `train-infer-logprob-drift`（`cached_full_logprob_gap_max > 0.05`）→ 查 `gap_mean/max`、`ratio_drift`、是否走 `no_grad` → 对齐 grad-enabled 前向 / 排查 BF16 归约序 / 切 FP32 或 Batch-Invariant 核；
  - `speculative-negative-speedup`（投机解码慢于 Target-Only）→ 查 `accept_rate`、`draft_forward_calls`、Eager 发核税 → 开启 CUDA Graph / 切 4L 浅草稿 / 开启熵感知动态 $\gamma$；
  - `kv-block-leak-or-oom` → 查 `BlockManager.check_invariants()`、COW 尾块预留预算、早停是否释放物理块 → 触发物理块守恒断言定位未 `dec_ref` 路径；
  - `vocab-logit-oom`（151K 词表训练显存突增）→ 查 `logits` 张量体积与 `reserved/allocated` 比值 → 启用 Chunked Cross-Entropy + `expandable_segments:True` + SAC；
  - `moe-load-skew`（MoE 热点倾斜 / 专家死亡）→ 查 `max_load / mean_load` 与死专家比例 → 启用 Aux-Loss-Free 动态偏置 + Router Z-Loss。

### 2.4 渐进式披露索引与四层统一离线 Workbench

- **现状**：[`engine/tools/build_report.py`](engine/tools/build_report.py) 只渲染 `engine/` 的 `.local/infer_engine.json`；[`training/src/reasoning_lab/report.py`](training/src/reasoning_lab/report.py) 只渲染单次训练 run；`bridge/` 与 `mechanisms/` 仅输出终端 JSON/日志。
- **借鉴设计**：
  1. **渐进式披露**：新增自动生成脚本（规划：`tools/build_catalog.py`），从四层 `.local/*.json` 产物汇总 `<3 KB` 的 `manifest.json` + 每实验一行的 `experiments.jsonl`，让 Agent 先读摘要再钻取单次运行，彻底避免上下文膨胀；
  2. **零框架离线 Workbench**：复用本仓 [`../libs/report_ui/`](../libs/report_ui/) 与 [`../lab-viewer/`](../lab-viewer/) 的 `bench-report-v1.1` 契约（呼应 [`../ROADMAP.md`](../ROADMAP.md#L129)），构建单页多 Tab 离线 HTML 工作台，包含：
     - **Tab 1 — Mechanisms & Engine Matrix**：按层、硬件、证据等级筛选全部实验；
     - **Tab 2 — Stack Check**：交互式勾选配置/机制并实时跑依赖与冲突检查；
     - **Tab 3 — Run / Hardware Diff**：并排对比 Apple M4 Pro (MPS/Metal MSL) 与 RTX 5070 Ti (CUDA 13/Triton/CG) 的同负载吞吐与精度；
     - **Tab 4 — Diagnostic Playbooks & Open Problems**：内嵌症状排障卡片与 Phase 4 研究议题进度。

---

## 3. 核心技术逐项深度剖析：原理细节 × 当前现状 × 改造设计

以下 16 项技术均经 `pretrain-index` 主源规格核验，按 `labs/llm-system` 的 4 个功能域分组，逐项讲清 **原理与隐藏细节、廉价冒烟门禁、当前实现现状与精确改造锚点**。

---

### A 组：训练显存、稳定性与优化器（主要对应 `training/`）

#### A1. Cut Cross-Entropy / Chunked Linear Cross-Entropy

- **`pretrain-index` 元数据**：`fused-chunked-cross-entropy` ｜ `T1_replicated_ablation` ｜ `scales-up` ｜ `blast_radius: local-module`
- **图谱关系**：`synergizes_with: [bpe-and-vocab-scaling, selective-activation-checkpointing, z-loss]`
- **技术原理与关键细节**：
  - 现代大模型词表扩大至 128K–256K（Qwen3 为 `V = 151,936`）。标准实现先计算完整 `logits = H @ W_lm^T`（`[N, V]`），再算 FP32 `log_softmax` 并保留用于反向传播，仅 logits 及其梯度就会消耗 $2 \times N \times V \times 4$ 字节，在长回答或大 batch 下甚至超过 0.6B 模型权重本身。
  - **Chunked Linear CE（Liger 风格）** 将有效 token 维 `N` 按固定块大小（如 `chunk_size = 64..512`）切块，逐块计算 `H_chunk @ W_lm^T`、FP32 `logsumexp` 与交叉熵损失并就地累加梯度（或借助自定义 `autograd.Function` / 局部 checkpoint 避免跨块保留整张 logits 图）；**Cut Cross-Entropy（Apple ICLR 2025）** 进一步在 Triton/SRAM 内核分块同时不落地 HBM，将 2B 模型交叉熵显存从 ~24 GB 压至 ~1 MB（降幅 `99.99%`）且**零数学近似**。
  - **关键工程细节**：① `logsumexp` 归约必须保持 **FP32**（即使 `H` 与 `W_lm` 为 BF16）；② 若叠加 `z-loss` 或温度缩放（GRPO 的 `logits / temperature`），必须融合在块内计算，避免二次物化。
- **廉价冒烟验证（Smoke Test）**：在 `V = 151,936` 微批上与参考 FP32 `F.cross_entropy` 对拍，要求 `|loss_chunked - loss_ref| < 1e-4`、`max |dH - dH_ref| < 1e-3`、`max |dW_lm - dW_lm_ref| < 1e-3`，且 `torch.cuda.max_memory_allocated()` / MPS driver bytes 出现明显下降。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`training/docs/DESIGN.md`](training/docs/DESIGN.md#L50) 已明确指出 151,936 词表的 logits 与 `log_softmax` 显存开销突出；[`training/src/reasoning_lab/generation.py`](training/src/reasoning_lab/generation.py#L265-L338) 的 `sft_loss_sum` 与 `response_log_probs_batch` 已通过 `logits_to_keep=len(response)` 跳过 prompt 段投影，但仍对整批回答一次性物化 `[B, max_resp, 151936]` FP32 `logits` 与 `log_softmax`。当 `group_size=12`、`max_resp=128..512` 时，仅此张量就占 `~3.7 GiB`（含反向梯度）。
  - **改造设计**：在 [`training/src/reasoning_lab/model.py`](training/src/reasoning_lab/model.py) 新增 `forward_hidden(..., hidden_to_keep=...)`（返回归一化后的末尾隐状态 `[N, D]` 而非 logits），并在 [`generation.py`](training/src/reasoning_lab/generation.py) 新增 `chunked_sft_loss_sum` 与 `chunked_response_log_probs`（按 token 块投影 `lm_head` + FP32 `logsumexp`），由 `Config` 开关控制，零外部依赖即可在 CPU/MPS/CUDA 三端同时生效。

#### A2. 7 信号机制级训练遥测与异常激活峰度诊断

- **`pretrain-index` 元数据**：`training-telemetry-rank-entropy-update-norm`（`T4`）+ `massive-activations-outlier-kurtosis`（`T1`）+ `small-scale-instability-proxies-and-spike-forensics`（`T1`）｜ `scales-up` ｜ `blast_radius: optimizer-loop`
- **技术原理与关键细节**：
  - 训练 `loss` 是滞后指标——等到 loss 飙升或 NaN 时，内部注意力 logits、输出 `log-Z` 或层更新比往往已指数漂移数百步。`pretrain-index` 总结了开销 `< 0.5%` 的 **7 类核心内部遥测信号**：
    1. **逐层更新权重比** $\|\Delta W_l\|_2 / \|W_l\|_2$（单步健康区间约 `1e-4 ~ 3e-3`；`> 1e-2` 表示学习率过猛，`< 1e-5` 表示层冻结或 BF16 舍入吞没更新）；
    2. **裁剪前全局与逐层梯度 L2 范数**（区分 embedding/head 尖峰与中间 attention 块尖峰）；
    3. **最大注意力 logit 幅度** $\max(|QK^\top|/\sqrt{d})$（持续攀升 > 30–50 预示注意力熵坍缩）；
    4. **输出层 softmax `log-Z` 漂移**（$\text{mean}(\text{logsumexp}(\text{logits}))$，判断输出层是否失稳并决定是否需加 `z-loss`）；
    5. **权重范数轨迹**（监测 LoRA `A`/`B` 范数是否无界漂移）；
    6. **激活异常峰度与 Max/Median 比**（监测是否出现 $10^4\times$ 的 Massive Activation，用于区分良性 Sink 与量化/BF16 崩塌）；
    7. **表示有效秩 / 策略熵**（检测 GRPO 过拟合导致的熵坍缩与模式退化）。
  - **关键工程细节**：切忌每步对 200 个张量调用 `.item()` 触发 CPU-GPU 强制同步！应每 `10–25` 步在 GPU 上拼成单个小向量一次拷回 CPU，确保额外开销 `< 1%`。
- **廉价冒烟验证**：对比开启/关闭遥测的 `ms/step` 确认增量 `< 1%`；按 Wortsman 小模型代理协议，在 2 层小模型上故意调高 `lr` 10×，验证 `max_attn_logit` 与 `log_z` 先于 loss 爆炸发出预警。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`training/src/reasoning_lab/training.py`](training/src/reasoning_lab/training.py#L570-L630) 目前记录 `loss`、`grad_norm`（总范数）、`kl`、`ratio_min/max`、`clip_fraction`、`cached_full_logprob_gap` 与系统内存/swap，但**缺少** LoRA `||ΔA||/||A||`、`||ΔB||/||B||`、逐层梯度分布、输出 `log_z` 与激活峰度。
  - **改造设计**：在 [`training.py`](training/src/reasoning_lab/training.py) 步尾与 [`generation.py`](training/src/reasoning_lab/generation.py) 损失计算处增加轻量可选遥测钩子（不改变 `Run.protocol` 哈希，延续日志隔离设计），写入 `metrics.jsonl` 并在 [`report.py`](training/src/reasoning_lab/report.py) 渲染趋势图。

#### A3. 自适应毛刺梯度裁剪（ZClip）

- **`pretrain-index` 元数据**：`adaptive-grad-clipping-zclip` ｜ `T2_single_ablation` ｜ `scales-up` ｜ `blast_radius: optimizer-loop`
- **技术原理与关键细节**：
  - 静态全局 L2 裁剪（`clip_grad_norm_(params, 1.0)`）存在尺度漂移缺陷：训练初期正常梯度范数往往为 `2.0–5.0`（会被过度压扁），中后期降到 `0.15–0.30`（此时发生 5 倍异常毛刺 `0.20 → 0.95` 却完全不会被裁剪）。
  - **ZClip（Kumar et al., 2025）** 仅需约 15 行代码：维护梯度范数的指数滑动均值 $\mu_t$ 与方差 $\sigma_t^2$（默认 $\alpha = 0.97$、$z_{\text{thresh}} = 2.5$、前 25–50 步用静态 `max_norm=1.0` 预热），当 $z_t = (g_t - \mu_t) / \sigma_t > z_{\text{thresh}}$ 时，将梯度动态裁剪至 $\mu_t + z_{\text{thresh}}\sigma_t$。
  - **极易踩坑的细节**：**绝不能用未裁剪的异常尖峰 `raw_norm` 去更新 EMA 的 $\mu_t, \sigma_t^2$**，否则单次尖峰会污染统计基线导致后续失效；必须用裁剪后的有效范数更新 EMA。
- **廉价冒烟验证**：记录 `raw_norm`、`clipped_norm` 与 `zclip_fraction`；健康运行应只裁剪 `< 1%–3%` 的步数，若持续 `> 10%` 则说明底层存在学习率/数据异常（裁剪只治标不治本）。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`training/src/reasoning_lab/training.py`](training/src/reasoning_lab/training.py#L605) 固定执行 `torch.nn.utils.clip_grad_norm_(params, cfg.max_grad_norm)`。在 GRPO 阶段，不同题组优势方差波动远大于 SFT，静态阈值难以同时兼顾冷启动与稳态期。
  - **改造设计**：在 [`config.py`](training/src/reasoning_lab/config.py) 新增 `grad_clip_mode: str = "fixed"`（可选 `"zclip"`）及 `zclip_alpha / zclip_z_thresh`，零额外显存、零额外通信，作为可直接 A/B 对照的实验臂。

#### A4. 谨慎权重衰减（CWD）与正交化优化器（Muon）

- **`pretrain-index` 元数据**：`cautious-weight-decay`（`T1`）+ `muon-optimizer`（`T1`）+ `muon-rms-matching-and-split-qkv`（`T2`）｜ `scales-up` ｜ `blast_radius: optimizer-loop`
- **技术原理与关键细节**：
  - **Cautious Weight Decay（ICLR 2026）**：标准解耦权重衰减 $w \leftarrow w - \eta \lambda w - \eta u$ 在梯度更新 $u$ 正试图放大 $|w|$ 的坐标上（$u \cdot w < 0$）会与梯度对抗。CWD 仅加一行符号对齐掩码：`mask = (update * weight >= 0)`，只在衰减方向与优化更新同向时施加权重衰减。零额外显存、零新超参（因约一半坐标被掩码，可将 `wd` 提高 `1.5×–2×` 保持等效衰减强度）。
  - **Muon（MomentUm Orthogonalized by Newton-Schulz）**：AdamW 的逐元素更新常产生低秩主导方向。Muon 对 2D 隐藏权重矩阵的 Nesterov 动量 $G$ 执行 5 步 BF16 五次 Newton-Schulz 迭代，近似其最近正交极因子 $UV^\top$，拉平所有奇异方向的更新幅度（额外 FLOP `< 1%`），并按 Moonlight 配方乘形状匹配系数 $0.2\sqrt{\max(A, B)}$ 使其 RMS 与 AdamW 对齐。
  - **关键约束**：Muon **只能**作用于 2D 隐藏权重矩阵（`ndim == 2`，严格排除 embedding、lm_head、1D norm 与 bias，后者保留 AdamW）；对于 LoRA 矩阵 `A [r, in]` 与 `B [out, r]`，本身均为极扁/极瘦 2D 矩阵，形状 RMS 匹配项尤其关键。
- **廉价冒烟验证**：① CWD 检查 `mean((update * param >= 0).float())` 落在 `0.48–0.55` 且参数 Frobenius 范数有界；② Muon 检查 Newton-Schulz 输出奇异值聚集在 `~1.0` 无 NaN，且更新后参数 RMS 与 AdamW 基线在 `2×` 以内。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`training/src/reasoning_lab/training.py`](training/src/reasoning_lab/training.py#L175-L181) 硬编码 `torch.optim.AdamW(params, ...)`，且默认 `weight_decay=0.0`。
  - **改造设计**：抽离 `_build_optimizer(model, cfg)`，默认保持 `adamw` 零行为变更，新增 `adamw_cwd` 与 `muon`（2D LoRA `A/B` 走 Newton-Schulz，其余走 AdamW）两条离线可测试优化器消融臂，在 Countdown/Maze SFT 与 GRPO 上做等时间预算对照。

#### A5. WSD 学习率调度与 Checkpoint Averaging / Model Souping（WSM）

- **`pretrain-index` 元数据**：`wsd-schedule`（`T1`）+ `checkpoint-averaging-wsm`（`T1`）+ `midrun-branching-annealing-ab-eval`（`T3`）｜ `scales-up` ｜ `blast_radius: config-only`
- **技术原理与关键细节**：
  - **WSD（Warmup-Stable-Decay）**：用“线性预热 + 无固定视界的恒定峰值 LR 稳态段 + 末尾 10%–20% 步数的线性或 $1 - \sqrt{t}$ 退火段”替代固定视界 Cosine。最大工程价值在于**稳态检查点可无限续训，并可从同一中间点分叉出多个廉价短 Cooldown 分支做数据/超参 A/B**。
  - **WSM / Model Souping（ICLR 2026 & OLMo 2）**：对稳态尾段 5%–15% 窗口内均匀采样的 $K=8\text{–}20$ 个检查点（或 3–5 条并行退火分支）在 FP32 下做权重平均，抵消随机梯度噪声、落入平坦损失盆地中心，在多项基准上追平甚至超越昂贵的 LR 衰减尾段。
  - **关键陷阱**：在 WSD 恒定高 LR 稳态期，实时验证 loss 会明显高于同进度正在衰减的 Cosine 曲线——**切勿据此提前误杀 WSD 实验**，必须比较退火后或 Souping 后的终态指标；此外不能对跨课程剧烈跳变的检查点盲目平均。
- **廉价冒烟验证**：在短程 SFT 末尾 20% 步数保存 5 个 LoRA adapter，对它们做 FP32 均匀平均并评测 `dev-quick`，应立即持平或优于最后一个单点 checkpoint。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`training/src/reasoning_lab/training.py`](training/src/reasoning_lab/training.py#L625) 全程使用恒定 `cfg.learning_rate`；[`runs.py`](training/src/reasoning_lab/runs.py) 已具备极佳的仅 10M 参数轻量 LoRA `best/latest/final.pt` 保存与 `--adapter` 分叉能力，天然契合 WSD + Adapter Souping！
  - **改造设计**：在 [`config.py`](training/src/reasoning_lab/config.py) 新增 `lr_schedule: "constant" | "cosine" | "wsd"`、`warmup_steps`、`decay_fraction`，并在 CLI 增加离线 `soup-adapters` 命令（验证所有待合并 adapter 共享同一基座模型与 LoRA 结构哈希，在 FP32 下求均值并输出新 adapter）。

#### A6. 选择性激活重计算（SAC）与 Kahan BF16 补偿更新

- **`pretrain-index` 元数据**：`selective-activation-checkpointing`（`T1`, `local-module`）+ `kahan-summation-bf16-training`（`T1`, `optimizer-loop`）｜ `scales-up`
- **技术原理与关键细节**：
  - **SAC**：整层激活检查点会在反向传播重算所有 GEMM，多付 `~33%` FLOPs；SAC 仅重算**显存大但算力极低**的算子（RMSNorm、SiLU/SwiGLU 门控激活、SDPA 注意力输出），保留昂贵的线性投影 GEMM 输入，以 `< 5%–10%` 的计算代价换取 `40%–65%` 峰值激活显存下降。
  - **Kahan Summation BF16**：纯 BF16 训练不用 FP32 master 权重时，小步长更新会被 BF16 仅 7-bit 尾数吞没（停滞不前）。Kahan 维护一个同形状 BF16 补偿缓冲区 `c`：每步在 FP32 中计算 `y = u + c.float()`、`t = w.float() + y`、`w_new = t.bfloat16()`、`c_new = (t - w_new.float()).bfloat16()`，确定性地将截断舍入误差攒进下一轮，等效拓展至 ~15-bit 尾数且无需随机舍入 PRNG。
- **廉价冒烟验证**：① SAC 在同一配置下对比 `no_ckpt / selective / full_ckpt` 三档的 `max_memory_allocated` 与 `tok/s`；② Kahan 必跑微单测：初始化全 `1.0` 的 BF16 张量连续执行 10,000 次 `-1e-4` 更新——朴素 BF16 卡死在 `1.0000`，Kahan BF16 须精确收敛至 `~0.0000`（1 ULP 内）。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`training/src/reasoning_lab/model.py`](training/src/reasoning_lab/model.py#L372) 仅支持布尔开关 `gradient_checkpointing` 执行整层 `checkpoint(run, x, use_reentrant=False)`；LoRA adapter 强制维持 FP32。
  - **改造设计**：① 在 `training/model.py` 将 `gradient_checkpointing` 扩展为支持 `"none" | "selective" | "full"`（`selective` 仅包裹注意力与 MLP 非线性区段）；② 在 `mechanisms/` 新增轻量 Kahan BF16 数值对拍实验（验证纯 BF16 吞没更新与 Kahan 恢复现象，与当前项目对 BF16 精度漂移的深度关注高度呼应）。

---

### B 组：新一代注意力与长上下文机制（主要对应 `mechanisms/`）

#### B1. Multi-Head Latent Attention（MLA）与推理态权重吸收

- **`pretrain-index` 元数据**：`multi-head-latent-attention` ｜ `T1_replicated_ablation` ｜ `scales-up` ｜ `blast_radius: local-module`
- **图谱关系**：`evolved_from: [grouped-query-attention]`；`synergizes_with: [rope-and-context-extension, pre-ln-rmsnorm, aux-loss-free-moe-balancing]`
- **技术原理与关键细节**：
  - 将每层的 $K, V$ 联合压缩进一个低秩潜在向量 $c_{KV} = W_{DKV} h \in \mathbb{R}^{d_c}$，上投影还原内容键/值 $k_C = W_{UK} c_{KV}$、$v_C = W_{UV} c_{KV}$。
  - **推理态矩阵吸收（Matrix Absorption）**：在 Decode 阶段利用结合律 $q_C^\top (W_{UK} c_{KV}) = (q_C^\top W_{UK}) c_{KV}$，将 $W_{UK}$ 吸收进 $W_Q$、$W_{UV}$ 吸收进 $W_O$，从而 KV Cache **只需缓存极小的 $c_{KV}$**（而非展开后的全部头 $K, V$），DeepSeek-V2/V3 实测相对 MHA 削减 KV 缓存 `> 93%`（等效仅 ~2.25 个 GQA KV 头）且质量反超 MHA。
  - **两个关键工程细节**：
    1. **必须使用 Decoupled RoPE**：旋转位置编码 $R_m$ 与位置相关，插在 $q_C$ 与 $W_{UK} c_{KV}$ 之间会破坏矩阵结合律导致无法吸收；因此必须把每个头拆成“无位置内容维 $d_{\text{nope}}$（如 128）”+“独立共享旋转维 $d_{\text{rope}}$（如 64）”，KV Cache 仅存 `[c_KV, k_rope]`；
    2. **潜在层 RMSNorm（常被简化复现遗漏）**：必须在 $c_{KV}$（及可选 $c_Q$）进入上投影前加 `RMSNorm`，否则低秩瓶颈梯度极易发散。
  - **训练 vs 推理权衡**：训练态因 $Q/K$ 头维为 $d_{\text{nope}} + d_{\text{rope}}$（192 vs 128）且需展开 $W_{UK}/W_{UV}$，计算量略高于 GQA；真正收益在推理 KV 显存与单位 KV 字节的表达力。
- **廉价冒烟验证**：实现同一份 MLA 权重的 **“训练展开路径（Unabsorbed）”** 与 **“推理吸收路径（Absorbed，KV 仅存 `[c_KV, k_rope]`）”**，验证 FP32 前向输出最大绝对误差 `< 1e-5`、BF16 `< 1e-3`，并实测 KV 缓存字节压缩比。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`mechanisms/`](mechanisms/README.md) 与 [`engine/`](engine/README.md) 目前均只有标准 GQA。
  - **改造设计**：在 `mechanisms/src/llm_mechanisms/` 新增 **C2 实验 `mla_attention.py`**（规划文件，约 60 行核心实现），完成“展开态 vs 吸收态”逐位数值对拍与 GQA vs MLA 的 KV 显存/Decode 带宽对照基准，并接入 `make test-mechanisms` 与 `make bench-mechanisms`。

#### B2. Gated DeltaNet 与 3:1 Hybrid 交错回忆（紧接 C1 容量断崖）

- **`pretrain-index` 元数据**：`gated-deltanet-linear-attention`（`T1`, `distributed-kernel`）+ `hybrid-ssm-transformer-interleaving`（`T1`, `local-module`）｜ `scales-up`
- **图谱关系**：`gated-deltanet` `evolved_from: [mamba-2-structured-state-space, gated-linear-attention-gla]`；`synergizes_with: [hybrid-ssm-transformer-interleaving, gated-attention, qk-norm]`
- **技术原理与关键细节**：
  - Mamba-2 / 传统线性注意力只有“全局衰减 + 累加写入”（$S_t = \alpha_t S_{t-1} + v_t k_t^\top$），新旧键冲突时只能叠加噪声；纯 DeltaNet 引入在线纠错写（$S_t = S_{t-1}(I - \beta_t k_t k_t^\top) + \beta_t v_t k_t^\top$），能擦除旧键值但无法快速清空整段过时上下文。
  - **Gated DeltaNet（ICLR 2025，Qwen3-Next / OLMo Hybrid / Kimi K3 核心原语）** 将两者合一：
    $$S_t = \alpha_t S_{t-1}\left(I - \beta_t k_t k_t^\top\right) + \beta_t v_t k_t^\top,\qquad o_t = S_t q_t$$
    兼具“快速遗忘门 $\alpha_t \in (0, 1)$”与“按 key 精准覆写门 $\beta_t \in (0, 1)$”。
  - **核心稳定性铁律**：写入前必须对 $k_t$ 做 **L2 归一化（$\|k_t\|_2 = 1$）**！若 $\|k_t\|_2 > 1$ 且 $\beta_t > 0$，Householder 因子 $(I - \beta_t k_t k_t^\top)$ 谱半径可能越过 1，导致递推状态爆炸。
  - **Hybrid 交错布局（3:1 或 7:1）**：在多跳精确回忆上，纯固定状态层仍受限于有限秩；实证表明全注意力层**不能**全堆在底层或顶层，必须沿深度**均匀分布**（至少在中段 1/3 与尾段 1/3 各放一层），即可用 `75%–92%` 的 KV 削减换回与纯 Transformer 相当的 MQAR / 大海捞针召回。
- **廉价冒烟验证**：① 验证 $\|k_t\|_2 \equiv 1$、$\alpha_t, \beta_t \in (0, 1)$，chunkwise 并行块形式与逐 token 递推在 `S=512` 误差 `< 1e-3`；② 在多键键值覆写（Key-Value Overwrite / MQAR）合成探针上，对比 **Mamba S6 vs Gated DeltaNet vs 3:1 Hybrid** 的召回曲线与 KV 内存。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`mechanisms/src/llm_mechanisms/selective_ssm.py`](mechanisms/src/llm_mechanisms/selective_ssm.py) 已完成 C1 实验并精妙复现了 $K = 2N$ 时随机 6 位验证码召回率从 `100.0%` 断崖跌至 `0.0%`，README 结尾也直接引出了“为什么走向 Hybrid”。
  - **改造设计**：在 `mechanisms/src/llm_mechanisms/` 新增 **C2/C3 续篇实验 `gated_deltanet_hybrid.py`**（规划文件），在同一套随机键值回忆与覆写基准上直接对比“纯 S6（已存在）→ Gated DeltaNet（精准覆写提升）→ 3:1 Hybrid（引入周期性全注意力彻底消除断崖）”，形成完整的长上下文机制闭环。

#### B3. Post-SDPA Gated Attention 与 Quiet Softmax（`softmax1` / Attention Sinks）

- **`pretrain-index` 元数据**：`gated-attention`（`T1`, `local-module`）+ `attention-sinks-and-quiet-softmax`（`T1`, `distributed-kernel`）｜ `scales-up`
- **图谱关系**：`gated-attention` `evolved_from: [swiglu-and-gated-ffns]`；两者互为 `synergizes_with`，并与 `massive-activations-outlier-kurtosis`、`sliding-window-and-hybrid-local-global-attention` 协同。
- **技术原理与关键细节**：
  - 标准 Softmax 强制注意力权重之和恒为 `1`，即使历史中没有相关 token，注意力头也被迫把多余概率倾倒在首 token 上（形成 Attention Sink）并催生 $10^4\times$ 异常大激活充当“泄压阀”，严重破坏滑动窗口流式推理与低比特量化。
  - **两条正交解法**：
    1. **Post-SDPA Head-Specific Gated Attention（Qwen / NeurIPS 2025 Best Paper）**：在 SDPA 之后、$W_O$ 之前（**位置极其关键，即 `G1` 位置**；放在 $W_O$ 后或 $K/V$ 上无法消除 Sink）乘一个查询相关的逐元素/逐头门控 $Y' = \text{SDPA}(Q, K, V) \odot \sigma(X W_g)$，引入非线性稀疏性与“静默输出”能力；
    2. **Quiet Softmax（`softmax1` / Learned Sink Logit）**：在 Softmax 分母加常数 $1 = e^0$ 或每头可学习标量 $e^{s_h}$：$w_j = \frac{e^{z_j}}{e^{s_h} + \sum_k e^{z_k}}$，允许注意力头将多余质量路由到隐式零值向量。
- **廉价冒烟验证**：记录首 token（BOS）平均注意力权重占比、残差流激活峰度与 `mean(sigmoid(gate))`（健康稀疏度常稳定在 `0.25–0.45`）；`softmax1` 需与显式拼接零值虚拟 token 的参考路径做到 FP32 `< 1e-5` 对拍。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`engine/src/infer_engine/model.py`](engine/src/infer_engine/model.py#L360) 与 [`training/src/reasoning_lab/model.py`](training/src/reasoning_lab/model.py) 均使用无门控标准 SDPA。
  - **改造设计**：在 `mechanisms/` 增加轻量 Sink & Gate 对拍实验（观测标准 Softmax vs `softmax1` vs `G1` Gated Attention 在流式截断窗口与异常激活抑制上的差异），并为 `engine/` 的 SWA 滑动窗口提供 `StreamingLLM` 首 $s_{\text{init}}$ 个 sink token 固定保留选项。

---

### C 组：Serving 引擎扩展：异构 KV、MoE 路由与自投机（主要对应 `engine/`）

#### C1. 3:1 / 5:1 滑动窗口（SWA）+ 跨层 KV 共享（CLA / YOCO）异构 Paged KV

- **`pretrain-index` 元数据**：`sliding-window-and-hybrid-local-global-attention`（`T1`, `local-module`）+ `cross-layer-kv-sharing-yoco-cla`（`T1`, `local-module`）+ `partial-rope-fractional-rotation`（`T1`, `local-module`）｜ `scales-up` / `regime-dependent`
- **技术原理与关键细节**：
  - 与 MLA 在**层内头维**压缩 KV 正交，现代 128K–1M 长上下文配方（Gemma 3/4、OLMo 3）在**序列维**与**深度维**同步压缩 KV：
    1. **Local-Global 交错 SWA（`3:1` 或 `5:1`，如 `W=1024/4096`）**：局部层仅保留最近 $W$ 个 token 的滑动窗口 KV（Paged KV 可按环形窗口淘汰超出 $W$ 的历史物理块，保持 $O(1)$ 块占用），周期性插入全注意力层保障长距精确召回，且配合**双 RoPE 基频**（局部层 `theta=10,000`、全局层 `theta=1,000,000`）；
    2. **Cross-Layer KV Sharing（CLA-2，NeurIPS 2024）**：相邻两层共享同一份 $K, V$ 缓存（偶数层为 Producer、奇数层为 Consumer，只算自己的 $Q$），在 GQA 基础上再无痛砍掉 `50%` KV 显存，且不影响偶数层切分的流水线并行；
    3. **Partial RoPE（`p-RoPE`，如 Gemma 4 `p=0.25`）**：仅对部分头维度施加旋转编码，降低位置计算开销并提升长上下文外推稳定性。
- **廉价冒烟验证**：① CLA-2 确认相邻层共用同一物理页表且 KV 块池实际消耗精确减半；② SWA+Global 混合引擎在 `S > 2W` 的长解码中验证局部层活跃物理块数封顶在 $\lceil W / \text{block\_size}\rceil + 1$ 且 `BlockManager.check_invariants()` 严格守恒。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`engine/src/infer_engine/paged_kv.py`](engine/src/infer_engine/paged_kv.py) 为所有 `num_layers` 分配等量物理块池 `k_pools[l], v_pools[l]`，所有层共享同一套 `page_tables[seq_id]`，不支持按层区分 Global / Sliding Window / Shared-Producer。
  - **改造设计**：在 `ModelConfig` 增加可选 `layer_types: tuple[str, ...] | None = None`（默认全 `"global"` 保持零回归），支持 `"sliding"`（窗口大小 `sliding_window`）与 `"shared_kv"`（指向前一层 `kv_source_layer`）；在 [`paged_kv.py`](engine/src/infer_engine/paged_kv.py) 支持按层组管理物理页表并自动回收滑出窗口的局部层旧块，量化“全 Global vs 3:1 SWA + CLA-2”在固定物理块池下的最大并发请求数增益。

#### C2. 无辅助损失动态偏置 MoE + 细粒度共享专家 + LatentMoE

- **`pretrain-index` 元数据**：`aux-loss-free-moe-balancing`（`T2`, `local-module`）+ `fine-grained-and-shared-experts-moe`（`T1`, `distributed-kernel`）+ `moe-router-z-loss`（`T1`, `local-module`）+ `latent-moe-projected-experts`（`T2`, `local-module`）｜ 全部 `scales-up`
- **图谱关系**：`aux-loss-free-moe-balancing` 与 `moe-aux-load-balance-loss` 为 **`conflicts_with`**；`latent-moe-projected-experts` `evolved_from: [fine-grained-and-shared-experts-moe, aux-loss-free-moe-balancing]`。
- **技术原理与关键细节**：
  - **Aux-Loss-Free 动态偏置（DeepSeek-V3）**：每个专家维护不可微标量偏置 $b_i$（`requires_grad=False`），**仅在 Top-k 路由选人时加偏置**（`topk(s_t + b)`），而**实际加权输出仍使用原始无偏分数 $s_{t,i}$**；每步结束后若专家过载则 $b_i \leftarrow b_i - \gamma$，欠载则 $b_i \leftarrow b_i + \gamma$（主训 $\gamma = 10^{-3}$，退火段冻结 $\gamma = 0$），路由器与偏置保持 FP32。避免传统辅助损失干扰主语言建模梯度。
  - **细粒度切分 + 常驻共享专家（DeepSeekMoE）**：把 $N$ 个粗专家拆成 $mN$ 个窄专家（激活 $mK$）以指数级扩展路由组合，同时抽出 $K_s$ 个共享专家吸收共性知识；**实现要点**：多共享专家应合并为**单个宽 SwiGLU GEMM**，避免发多次小核。
  - **LatentMoE（NVIDIA Nemotron 3 & Moonshot Kimi K3，2026）**：在路由分发与专家计算前先把 token 隐状态线性投影到低维潜空间 $d \to d / \alpha$（保守 $\alpha=2$，激进 $\alpha=4$），计算完再投影回 $d$。直接将专家权重访存带宽（以及多卡 EP 的 AllToAll 通信量）压缩约 $\alpha$ 倍，使小 Batch Decode 下的带宽墙显著下移！
- **廉价冒烟验证**：① 断言 `expert_bias.requires_grad is False`，验证门控权重来自原始 `scores` 而非 `scores + bias`，模拟连续路由批后 `max_load / mean_load` 压降至 `< 1.15`；② 校验 Shared Expert 与 Routed Expert 的输出 RMS 比值不超过 `10×`；③ 校验 LatentMoE 专家权重总字节数与小 Batch (`B=1, 4, 16, 64`) Decode 吞吐曲线对比。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`engine/src/infer_engine/model.py`](engine/src/infer_engine/model.py#L254-L320) 的 `MoEFFN` 已实现 `8 Experts Top-2`，但在 `M3.5c` 基准里只能靠硬编码 `routing_mode="uniform" / "skewed"` 人为构造均衡与热点场景，尚无共享专家、无动态偏置、无 LatentMoE。
  - **改造设计**：升级 [`engine/src/infer_engine/model.py`](engine/src/infer_engine/model.py#L254) 的 `MoEFFN`，可选支持 `num_shared_experts`、`use_aux_free_bias`、`latent_compression_alpha`（默认均为 0/False/1 保证现有 19 项测试零回归），在 `bench_suite.py` 增加“Coarse MoE vs Fine-Grained+Shared vs LatentMoE ($\alpha=2, 4$)”带宽相变实测，并记录动态偏置收敛曲线。

#### C3. Multi-Token Prediction（MTP）与原生自投机草稿头

- **`pretrain-index` 元数据**：`multi-token-prediction`（`T1`, **`large-scale-only`**, `local-module`）+ `soft-mtp-kl-gradient-recovery`（`T2`, `untested-at-scale`, `local-module`）
- **技术原理与关键细节**：
  - 标准自回归仅监督 $t+1$；DeepSeek-V3 的**顺序因果 MTP 模块**将主干输出 $h_t$ 与下一 token 嵌入 $\text{Emb}(x_{t+1})$ 拼接投影，经 1 层轻量 Transformer 块再复用共享 `lm_head` 预测 $x_{t+2}$（深度 $D=1$ 即可拿到绝大部分训练与推理收益）。
  - **Serving 红利**：训练结束后，MTP 模块天然成为**零外部模型依赖的 1 层自投机草稿头（Self-Speculative Draft Head）**，与 EAGLE 理念一脉相承。
  - **教科书级规模反转警示（`large-scale-only`）**：Meta（Gloeckle et al., 2024）实证表明，在 `300M–1.3B` 小模型上，4-token MTP 训练目标常为中性甚至略微负收益（小主干容量不足以同时编码多步未来）；训练质量正收益通常在 `≥ 7B` 才稳定显现。因此在 `labs/llm-system` 的 0.6B 规模上应**明确将其定位为“自投机草稿头训练与 Serving 协同验证”**，而非宣称 0.6B MTP 提升困惑度！
- **廉价冒烟验证**：严格校验目标偏移对齐（`h_prev[:, :-1]` + `Emb(x[:, 1:-1])` 预测 `x[:, 2:]`——任何 off-by-one 泄漏都会让 MTP loss 瞬间塌陷到 `< 0.1`）；接入 [`speculative.py`](engine/src/infer_engine/speculative.py) 验证贪婪 100% token parity 与采样 TVD `< 0.02`。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`engine/src/infer_engine/speculative.py`](engine/src/infer_engine/speculative.py) 与 `M3.3` 已用 `QWEN_SHALLOW_DRAFT_CONFIG`（4 层合成浅草稿）跑出 `2.41×`（MPS）/`2.80×`（动态 $\gamma$），但需要外挂独立草稿模型和人工对齐模拟。
  - **改造设计**：在 `engine/` 或 `bridge/` 探索单层因果 `MTPDraftHead`（共享基座 `embed_tokens` 与 `lm_head`），用短程 LoRA/头微调训练真实 `Qwen3-0.6B` 的 1-step MTP 草稿头，并直接接入 `speculative_generate` 测出真实权重的无损自投机接受率与加速比。

---

### D 组：Serving × RLVR 融合与系统确定性（主要对应 `bridge/` + `training/`）

#### D1. Batch-Invariant 确定性核与 Train-Infer KL 漂移根因拆解

- **`pretrain-index` 元数据**：`batch-invariant-deterministic-kernels` ｜ `T1_replicated_ablation` ｜ `scales-up` ｜ `blast_radius: distributed-kernel`
- **图谱关系**：`synergizes_with: [token-sum-gradient-accumulation-fix, silent-data-corruption-and-straggler-mitigation]`；`conflicts_with: [async-tp-gemm-comm-overlap]`
- **技术原理与关键细节**：
  - Thinking Machines Lab（2025）指出：现代 GPU 推理与 RLVR 的非确定性**根源不在硬件随机性，而在浮点加法不满足结合律 $(a+b)+c \neq a+(b+c)$ 与动态 Batch 尺寸触发的不同归约树**！当 `batch_size` 从 1 变成 8 或 64 时：
    1. **RMSNorm**：小 batch 可能跨多 CTA 拆行归约，大 batch 改为单 CTA 一行；
    2. **Matmul（cuBLAS/Triton）**：不同 `(M, N, K)` 触发不同 Split-K / Tile 累加顺序；
    3. **PagedAttention / FlashAttention**：不同序列长度与并发度切换 Split-KV 分块策略。
  - **批不变（Batch-Invariant）方案**：将 RMSNorm 固定为每 token 行单 CTA 固定步长循环、将 Matmul 固定为统一 tile 且禁用随 `M` 变化的 Split-K、将 Attention 固定 KV 分块归约序——可在推理侧实现**跨任意 Batch Size 逐位一致**（`torch.equal == True`），代价是约 `10%–25%` 吞吐开销，适合按开关在 On-Policy RLVR 与故障复现时启用。
  - **边界说明**：前向批不变不自动保证反向确定性（FlashAttention 反向 `dQ` 原子加、Embedding `scatter_add_` 仍存在非确定归约）。
- **廉价冒烟验证（零容差断言）**：将同一条 prompt 分别以 `[1, S]`（`bs=1`）和拼入 `[8, S]`（`bs=8`）前向，检查 `torch.equal(logits_bs1[0], logits_bs8[0])` 或定量打印 `max_abs_diff`（在标准核 vs 固定分块核之间对比）。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：这是 [`labs/llm-system`](README.md) **已经实测碰到且高度契合的核心系统问题**！① [`bridge/exp_phase_a_grpo.py`](bridge/exp_phase_a_grpo.py) 在 RTX 5070 Ti BF16 下测得 `logprob_gap_mean = 0.00909`、`max = 0.775`；② [`engine/RESULTS.md`](engine/RESULTS.md#L36) 记录了 `T=1` GEMV 与 `T=k+1` Verify GEMM 的 BF16 累加差导致 argmax 翻转；③ [`training/README.md`](training/README.md#L86-L90) 记录了 `no_grad` 与可求导前向差异。
  - **改造设计**：新增专项诊断基准（规划：`bridge/exp_batch_invariance.py`），在 `Qwen3-0.6B` 上逐层拆解 **Batch Size 变化 (`B=1 vs 8 vs 64`)、Prefill vs Decode (`T=1 vs T=k`)、Triton PagedAttention vs SDPA、BF16 vs FP32** 各自贡献的 `logprob_gap`，并在 [`engine/src/infer_engine/paged_attention.py`](engine/src/infer_engine/paged_attention.py) 对比固定分块归约序能否将 PagedAttention 侧引入的额外漂移压至严格 `0.0`。

#### D2. 在线熵/风险感知 Token 加权（ESLM / CVaR）

- **`pretrain-index` 元数据**：`eslm-entropy-risk-token-selection` ｜ `T2_single_ablation` ｜ `untested-at-scale` ｜ `blast_radius: optimizer-loop`
- **图谱关系**：`evolved_from: [rho1-selective-token-loss]`
- **技术原理与关键细节**：
  - 将 Token 级损失加权建模为分布鲁棒优化（DRO）中的条件风险价值（CVaR）：
    $$\mathcal{L}_{\text{CVaR}}(\theta, \eta; \alpha) = \eta + \frac{1}{1-\alpha}\frac{1}{N}\sum_{i=1}^N \max(\ell_i(\theta) - \eta, 0)$$
    在线跟踪每 token 损失或预测熵的 $\alpha$ 分位数（VaR 阈值 $\eta$，默认 $\alpha \in [0.2, 0.3]$ 从 0 渐进），只对高信息量/高熵的困难 token 回传主要梯度，无需 `Rho-1` 那样额外维护离线参考模型。
  - **关键风险（干净数据前置条件）**：在含乱码/随机哈希的脏网页上，纯高损失选择会锁死在不可学噪声上导致困惑度崩塌；但 `labs/llm-system` 的 Countdown/Maze/SQL 数据集为**100% 程序生成无噪声语料**，恰恰规避了该陷阱！
- **廉价冒烟验证**：训练中打印被保留 Top-10 token 与被丢弃 Top-10 token，确认丢弃的是固定模板/确定性符号，保留的是分支决策数字/运算符（与 Phase 3 80/20 熵律完全呼应）。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`engine/src/infer_engine/scheduler.py`](engine/src/infer_engine/scheduler.py#L48-L51) 与 [`bridge/src/llm_system_bridge/grpo_rollout.py`](bridge/src/llm_system_bridge/grpo_rollout.py) 已在 Rollout 时零额外同步地算出 `token_entropies`，但目前 [`grpo_rollout.py`](bridge/src/llm_system_bridge/grpo_rollout.py#L48-L64) 转换为 `Sample` 时只保留了 `log_probs`，丢弃了 `token_entropies`。
  - **改造设计**：扩展 `Sample` 增加可选 `entropies` 字段（向后兼容默认 `None`），在 [`training.py`](training/src/reasoning_lab/training.py#L81) 的 `grpo_loss` 中增加可选 `entropy_mask_quantile`（高熵 token 掩码 / CVaR 加权），直接测试“仅在 20% 高熵分叉 token 上回传 GRPO 梯度”在等时间预算下的收敛效率。

#### D3. Best-Fit Document Packing + 跨文档掩码与 RoPE 位置重置

- **`pretrain-index` 元数据**：`document-packing-intra-doc-masking` ｜ `T1_replicated_ablation` ｜ `scales-up` ｜ `blast_radius: data-pipeline`
- **技术原理与关键细节**：
  - 简单串行 `microbatch=1` 浪费 GPU 并行度；朴素拼接截断会导致跨文档注意力污染与 RoPE 位置偏移。
  - **Best-Fit Packing + Intra-Doc Masking**：将多条变长样本装箱至固定长度 `S`，构造块对角因果注意力掩码（配合 `flex_attention` 或 varlen 接口，不物化稠密 `[B, 1, S, S]` 掩码），并在每个 `<EOS>` 边界把 **RoPE `position_ids` 重置回 `0`**。
  - **混合 SSM 隐藏坑**：若未来扩展到 Mamba/Gated DeltaNet，仅掩码注意力不够，还必须在 `<EOS>` 处将递推状态重置（$\alpha_t = 0$）并清零 `conv1d` 缓冲。
- **廉价冒烟验证（零泄漏黄金测试）**：构造打包序列 `[Doc_A, <EOS>, Doc_B]`，将 `Doc_A` 中全部 token 随机破坏，断言 `Doc_B` 的前向 logits 与反向梯度变化量为 **严格 `0.0`**！
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`training/src/reasoning_lab/training.py`](training/src/reasoning_lab/training.py) 在 SFT 中逐条处理（`microbatch=1`，靠 `accumulation` 累积），在 RTX 5070 Ti 上短序列（`prompt+answer < 100`）GPU 利用率偏低。
  - **改造设计**：在 [`training/src/reasoning_lab/model.py`](training/src/reasoning_lab/model.py) 支持显式传入 `position_ids` 与块对角 `attn_mask`（仅在 SFT packing 路径开启，不改变单样本默认路径），配合零泄漏黄金单测，实测单步 SFT 吞吐提升。

#### D4. CUDA Graph 防碎片与 `expandable_segments:True`

- **`pretrain-index` 元数据**：`cuda-graphs-and-expandable-segments` ｜ `T3_production_adopted` ｜ `scales-up` ｜ `blast_radius: optimizer-loop`
- **技术原理与关键细节**：
  - CUDA Graph 在 `bridge/` 推理侧已带来 `3.75×` 实测增益；但在 GRPO 训练与动态长度 Rollout 混跑的显存分配场景中，PyTorch 默认缓存分配器易产生外部碎片，出现 `reserved` 逼近 15.92 GiB 上限而 `allocated` 仅一半的假 OOM。
  - `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` 基于 CUDA 虚拟内存管理 API 按需映射 2MB/20MB 物理页，消除变长张量碎片；若未来把 CUDA Graph 进一步扩展到 SFT/GRPO 训练微步，必须牢记两条红线：① `zero_grad(set_to_none=False)`；② `lr` / `step` 必须是 GPU 标量张量而非冻结进图的 Python `float`。
- **廉价冒烟验证**：在 50 步变长 GRPO 中监控 `memory_reserved / max_memory_allocated` 比值，确认稳态下两条曲线保持平坦不爬升。
- **`labs/llm-system` 当前现状与改造锚点**：
  - **现状**：[`bridge/src/llm_system_bridge/qwen3_adapter.py`](bridge/src/llm_system_bridge/qwen3_adapter.py) 已实现极佳的分桶推理 CUDA Graph（含 `graph_pool_handle` 共享与独立 scratch 物理块），但 [`training/src/reasoning_lab/runtime.py`](training/src/reasoning_lab/runtime.py) 与 `Makefile` 尚未默认验证或对比 `expandable_segments:True`，且 CUDA Graph 尚未在 `stack-check` 中与训练分配器策略联动检查。
  - **改造设计**：在 [`training/lab.sh`](training/lab.sh) / `doctor` 增加 CUDA 分配器模式探测与 `reserved/allocated` 碎片率指标输出，实测验证 `expandable_segments:True` 与现有分桶 CUDA Graph 的兼容性（部分驱动/PyTorch 版本下两者存在交互限制，需以 RTX 5070 Ti 实测为准，不盲目硬开）。

---

## 4. 3 个高契合度 Open Problems（单卡可验证研究卡）

`pretrain-index` 收录的 17 个前沿开放问题中，以下 3 项与 [`labs/llm-system/`](README.md) 的现有资产高度同频，可直接转化为长期研究议题：

1. **`exact-deterministic-batch-invariant-pretraining`（批不变确定性与零 KL 漂移 RLVR）**
   - **研究问题**：在 `Qwen3-0.6B` GRPO 闭环中，Rollout（`bridge/` 分桶 CUDA Graph + Triton PagedAttention）与 Policy Scoring（`training/` 变长 SDPA）之间的 `logprob_gap`（当前 BF16 `mean=0.0091, max=0.775`）究竟有多少来自批尺寸归约序、多少来自内核实现差异、多少来自 BF16 尾数？
   - **单卡验证方案**：依托 `bridge/exp_batch_invariance.py`（规划）做四因子控制变量拆解，量化“零 KL 漂移”所需的最小吞吐代价。
2. **`pretraining-reasoning-emergence-vs-rlvr`（RLVR 是扩展 `Pass@k` 上界还是仅锐化 `Pass@1`）**
   - **研究问题**：RLVR 在 `Pass@1` 上带来显著增益，但它究竟合成了新策略，还是仅仅把基座/SFT 模型原本就包含在 `Pass@64` 支撑集内的概率质量重新集中到 `Pass@1`？
   - **单卡验证方案**：直接复用 `bridge/` 的 `1,065 tok/s` 高速 64 路 Rollout 与 Countdown/Maze/SQL 严格 `dev/test/ood` 切分，对比 **Base → SFT → GRPO（短预算 vs 长预算 500s）** 的完整 `Pass@k`（`k = 1, 2, 4, 8, 16, 32, 64`）与 `Maj@k` 曲线，10 分钟内即可产出硬实证数据。
3. **`dynamic-compute-depth-vs-sparse-moe`（MoE 宽度稀疏 vs LoopLM 深度循环的等算力边界）**
   - **研究问题**：Sparse MoE 在恒定 FLOPs 下扩参数宽度（偏记忆/广度），而 Recurrent-Depth / Looped Transformer（`looped-latent-depth-transformers`）在恒定参数下扩循环深度（偏多步推理）。两者在单卡带宽墙与推理任务上如何权衡？
   - **单卡验证方案**：在 `mechanisms/` 补一个约 50 行的 Looped Transformer 原型，与 `engine/` 的 `MoEFFN` 做等参数量/等 FLOPs 的单卡 Roofline 算术强度与多步推理能力对照。

---

## 5. 分阶段落地路线图与全局验收门禁

遵循 `pretrain-index` 的 **“先低 `blast_radius`、高 `T1` 确定性收益，再做机制深化与引擎内核”** 原则，规划 3 个增量交付阶段：

### 5.1 阶段排期与优先级

| 阶段 | 里程碑与交付内容 | 主要涉及层 | 爆炸半径 | 核心验收指标 |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 4A（快赢 + 治理基座）** | **M4.1** `training/` Chunked Linear Cross-Entropy（解决 151K 词表显存峰）<br>**M4.2** 7 信号机制遥测 + ZClip + CWD + WSD/Adapter Souping<br>**M4.3** 声明式 `stack-check` 预检 + 结构化症状 Playbook + 负结果元字段 | `training/` + 顶层治理 | `config-only` / `local-module` / `optimizer-loop` | ① Chunked CE 与参考 FP32 误差 `<1e-4`，峰值显存显著下降；<br>② 遥测步时开销 `<1%`，Wortsman 高 LR 代理可提前捕获失稳信号；<br>③ `make stack-check` 拦截全部已定义冲突组合；<br>④ 52+ 现有单测零回退 |
| **Phase 4B（前沿机制微对拍）** | **M4.4** `mechanisms/C2`：MLA 训练展开 vs 推理权重吸收对拍<br>**M4.5** `mechanisms/C3`：Gated DeltaNet（强制 L2 key norm）+ 3:1 Hybrid 大海捞针回忆<br>**M4.6** `mechanisms/C4`：Post-SDPA Gated Attention & `softmax1` Sink 抑制 + Kahan BF16 微单测 | `mechanisms/` | `local-module` | ① 全部核心实现控制在 30–70 行可读 PyTorch；<br>② FP32 数值对拍 `<1e-5`（CPU/MPS/CUDA 三端离线可测）；<br>③ 复现 Gated DeltaNet + 3:1 Hybrid 消除 C1 召回断崖 |
| **Phase 4C（引擎 & RLVR 深化 + 统一 Workbench）** | **M4.7** `engine/`：3:1 SWA + CLA-2 异构 Paged KV 块回收；MoE 升级 Aux-Loss-Free 动态偏置 + Shared Expert + LatentMoE<br>**M4.8** `bridge/`：ESLM 高熵 Token 加权 GRPO、`Pass@1..64` RLVR 上界实测、Batch-Invariant KL 漂移四因子拆解、可选 1-step MTP 自投机原型<br>**M4.9** 统一离线四层 Workbench HTML（对齐 `bench-report-v1.1`、含 M4 Pro vs RTX 5070 Ti Fleet 对比与 Run Diff） | `engine/` + `bridge/` + `report` | `local-module` / `distributed-kernel` | ① 全部 Phase 2–3 既有 7 条推理路径 FP32 逐 token parity 与 `BlockManager.check_invariants()` 零回退；<br>② 产出可复现的 `Pass@1..64` 与 KL 漂移拆解实测报告；<br>③ 离线 HTML Workbench 一键生成并可接入总看板 |

### 5.2 全局硬性不变量（沿用并强化 [AGENTS.md](AGENTS.md)）

1. **离线 CPU 冒烟必过**：所有新增机制、Chunked CE、优化器、异构 Paged KV 与 `stack-check` 均须在无 GPU、无真实模型权重的 CPU 环境下跑通单测；
2. **严守四层单向依赖**：`mechanisms/`、`engine/`、`training/` 仍严禁反向导入 `bridge/`，新 rollout 能力继续通过 `register_rollout_backend` 显式注册；
3. **诚实标注后端与规模边界**：任何新增实测均须明确标出硬件（CPU / Apple M4 Pro MPS / RTX 5070 Ti CUDA）、精度（FP32 / FP16 / BF16）、权重类型（合成 / 真实 Qwen3-0.6B）及负结果，绝不将 0.6B 合成权重结论直接外推为前沿规模结论；
4. **验证门禁**：每个里程碑交付前必须执行：

```bash
cd labs/llm-system
make test-engine-cpu && make test-training && make test-bridge && make test-mechanisms
python3 ../../tools/lab.py lint llm-system
python3 ../../tools/check_formatting.py
python3 ../../tools/check_repo_hygiene.py
```
