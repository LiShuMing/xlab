# 实测结果与分析（Phase 2 & Phase 3：M2.1–M3.5）

离线报告：`.local/report.html`（由 `make report` 生成，支持 CUDA 与 Apple Silicon MPS 双后端数据）。

---

## 第一部分：Phase 3（M3.1–M3.5）Apple M4 Pro GPU（MPS + Metal MSL）实测

测试日期：2026-12-12
硬件环境：Apple M4 Pro（`Apple Metal (MPS)`，24.0 GiB 统一内存）
软件环境：Python `3.11.15`（独立 `.venv`）、PyTorch `2.15.0`（原生 `mps` + `torch.mps.compile_shader`）、离线 Qwen3 架构维度模型（GQA + RoPE + RMSNorm + SwiGLU / Sparse MoE）

### 1.1 正确性与不变量验证（19/19 全通过）

- `make test-cpu`：`19 tests`（18 通过，1 项 GPU Kernel 专项跳过）。
- `make test-mps`：**`19/19` 全通过**，覆盖：
  - Phase 2 全部 7 条路径逐 Token 精确对拍与物理块守恒不变量；
  - **M3.1**：动态 $\gamma$ 熵早停/延长、合并满接受 Draft 批（省去额外发核）与贪婪/采样双模式无损性；
  - **M3.2**：GPU 融合 `logprob / entropy / top-k mean logprob` 数值对拍（误差 `< 1e-5`）、确定性 `top_p/temperature/seed` 采样、生成期低置信度早停立即释放 KV 且不污染 Prefix Cache；
  - **M3.3**：固定形状 `StaticDecodeRunner`（CUDA 上自动捕获 `torch.cuda.CUDAGraph`，MPS 上固定形状静态槽位前向）与 4 层浅草稿对拍；
  - **M3.4**：非整块尾部共享块真 Copy-on-Write（`allocate_slots_with_cow` 验证 `refcount` 降级与父块零污染）、`is_prefill_done` 即刻写入 RadixCache、`SequenceGroup` 多路独立生成且无泄漏；
  - **M3.5**：原生 Metal Shading Language（MSL）零拷贝 PagedAttention Decode Kernel（FP32 `< 1e-5`、BF16 `< 1e-3` 数值对拍）、`fifo / sjf / decode_priority` 调度策略与 Sparse `MoEFFN`（`learned / uniform / skewed`）。
- **双后端说明**：`torch.cuda.CUDAGraph` 与 Triton PagedAttention Decode Kernel 已在同一代码路径中完整实现并保留向后兼容，可在 NVIDIA GPU 机器上直接通过 `make test-cuda && make bench` 验证。

### 1.2 Phase 2 基线在 Apple M4 Pro 上的横向对比

| 模块 | 关键指标（Apple M4 Pro MPS） | 对比 RTX 5070 Ti WSL2 洞察 |
| --- | --- | --- |
| **M2.1 Static vs Concat KV**（0.6B BF16） | Concat `6.945 ms`（`138.5 tok/s`）vs Static `6.936 ms`（`139.8 tok/s`，P99 `7.615 → 7.210 ms`） | 原生 Metal 无 WSL2 发核税，Eager Decode 比 RTX 5070 Ti WSL2（`45.78 ms`）快 **`6.6×`** |
| **M2.2 Paged KV 碎片** | Static `8` 并发（`89.0%` 浪费）→ Paged **`38` 并发（`4.75×` 增益，`1.74%` 浪费）** | 与硬件无关的纯块管理收益 |
| **M2.3a Chunked Prefill**（`budget=64` vs `2048`） | Decode P99 ITL **`113.18 ms → 44.09 ms`（`-61.0%`）**；长 Prefill TTFT `113.16 → 343.53 ms` | 摆脱 WSL2 发核税后，即使 384-token Prefill 也能真实压低 Decode 尾延迟 |
| **M2.3b Preemption**（Recompute vs Swap） | Recompute `1281.8 ms`（359 重算 tokens）vs Swap `1285.6 ms`（Swap-out `27.11 ms` + Swap-in `26.80 ms`） | 统一内存下 Swap 拷贝耗时比离散 PCIe（`76.5 ms`）低一倍以上，与 Recompute 基本打平 |
| **M2.4a Radix Prefix Cache** | 无缓存 `0.0%`（TTFT `38.34 ms`）→ LRU `58.1%`（`22.49 ms`）→ **LFU `68.6%`（`18.27 ms`，`2.10×` 加速）** | LFU 淘汰次数从 `29` 降至 `18`，稳定保护热点 System Prompt |
| **M2.4b 24L 0.6B + 4B Speculative**（FP16） | Target-Only `924.9 ms` → 0% 接受 `2326.2 ms`（`0.40×`）；`72.9%` 接受 **`669.4 ms`（`1.38×` 加速，`parity_ok=True`）** | 无 WSL2 发核税时，即使 24 层 0.6B Draft 在高接受率下也已取得正加速 |

> **16-bit 对拍精度教训（FP16 vs BF16）**：在随机初始化的 24 层合成权重上，词表 top-1 与 top-2 logit 间隔局部可低至 `~0.015`。`bfloat16` 仅有 7-bit 尾数（`eps ≈ 0.0078`），`T=1` GEMV 与 `T=k+1` Verify GEMM 的累加误差（`~0.03–0.05`）会触发随机权重 argmax 翻转，导致静态对齐包装器后半段失配（这也是 Phase 2 RTX 5070 Ti BF16 实测接受率仅 `33.3%` 的根因）。在投机解码基准中采用同等 2-byte 带宽、10-bit 尾数精度的 **`float16`** 后，所有对比组全部达成 **100% 精确对拍（`parity_ok=True`）**，真实还原了 16-bit 带宽与接受率收益。

### 1.3 Phase 3（M3.1–M3.5）核心实测结果

#### M3.1 熵感知动态 $\gamma$ 投机解码（4L Shallow Draft `104 MB` + 4B Target `3170 MB`，FP16，64 tokens）

| 模式 | 墙钟耗时 | 吞吐 | 接受率 | 平均 $\gamma$ | Target 调用 | Draft 调用 | 加速比 | 逐 Token 对拍 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Target-Only（4B） | `1220.6 ms` | `52.4 tok/s` | — | — | `64` | `0` | `1.00×` | 基准 |
| 80/20 CoT · 固定 $\gamma=4$ | `581.8 ms` | `110.0 tok/s` | `59.2%` | `4.00` | `20` | `77` | `2.10×` | `PASS` |
| **80/20 CoT · 动态 $\gamma \in [1, 8]$** | **`435.7 ms`** | **`146.9 tok/s`** | **`87.9%`** | **`4.46`** | **`14`** | **`59`** | **`2.80×`** | **`PASS`** |
| 低接受（0%）· 固定 $\gamma=4$ | `2221.2 ms` | `28.8 tok/s` | `0.0%` | `3.90` | `64` | `247` | `0.55×` | `PASS` |
| **低接受（0%）· 动态 $\gamma \in [1, 8]$** | **`1425.9 ms`** | **`44.9 tok/s`** | `0.0%` | **`1.00`** | `64` | **`64`（`-74.1%`）** | **`0.86×`** | **`PASS`** |

- **结论**：
  1. 在 80% 低熵确定性推理段 + 20% 高熵分支段（典型 Reasoning CoT 分布）上，动态 $\gamma$ 在低熵段自动拉长至 `max_gamma=8`、遇高熵立刻停草稿，配合满接受 `draft_pending_tokens` 合并批处理，端到端加速比从 `2.10×` 跃升至 **`2.80×`**（相对固定 $\gamma=4$ 再快 **`+33.5%`**），4B Target 调用减少 **`4.57×`**（`64 → 14`）。
  2. 在最坏 0% 接受场景下，熵门控在第一步即及时熔断（`mean_gamma = 1.00`），将无效 Draft 调用直接砍掉 **`74.1%`**（`247 → 64`），把退化从 `0.55×` 收敛到 `0.86×`。

#### M3.2 GPU 融合统计与生成期低置信度早停（32 条 Rollout，50% 低置信度分支，`window=16`）

| 策略 | 生成总 Token | 早停剪枝条数 | 峰值 KV 物理块 | 总耗时 |
| --- | --- | --- | --- | --- |
| Full Rollout + 事后过滤 | `1536` | `0` | `224` | `1632.6 ms` |
| **生成期 Early-Abort（滑动窗口）** | **`1024`（`-33.3%`）** | **`16 / 32`** | **`160`（`-28.6%`）** | **`1533.5 ms`（`1.06×`）** |

- **结论**：每步在 GPU 内一次融合计算 `logprob / entropy / top-k mean logprob` 并单次批量回传主机；当低置信度轨迹在窗口满 16 步触发早停时，立即释放其 KV 物理块，不仅省下 **`33.3%` 计算 Token**，更将集群 **峰值 KV 显存占用直降 `28.6%`**。

#### M3.3 固定形状 Static Decode 与 4 层极浅 Draft（打破 Phase 2 投机负加速）

- **Static Decode Runner（0.6B BF16）**：在 MPS 上通过 `StaticKVCache.update_static` 跑通固定形状前向（`6.801 ms` vs Eager `6.788 ms`，`parity_ok=True`）；在 CUDA 上自动切换 `torch.cuda.CUDAGraph` 消除宿主发核税。
- **4 层极浅 Draft（`104.0 MB`）vs 24 层 0.6B Draft（`584.1 MB`）对 4B Target（`3170.2 MB`，`72.9%` 接受率）**：
  - Target-Only：`909.0 ms`（48 Target 调用）；
  - 24 层 0.6B Draft：`669.4 ms`（**`1.38×`**）；
  - **4 层极浅 Draft**：**`377.0 ms`（`2.41×` 加速，13 Target 调用，`parity_ok=True`）**——比 24 层 0.6B Draft 再快 **`1.75×`**，直接验证了 EAGLE / Medusa 类极浅草稿头的核心优势。

#### M3.4 真 COW Fork 与 GRPO 组采样（`8 prompts × n=16 = 128` 轨迹，Prompt=256, Gen=64）

| 方案 | 总 Prefill Token | 峰值 KV 块 | 总耗时 | Decode 吞吐 |
| --- | --- | --- | --- | --- |
| 128 路独立 Prefill | `32,768` | `320` | `19,567.5 ms` | `418.7 tok/s` |
| **`SequenceGroup` 共享 Prefill + COW Fork** | **`2,048`（`16.0×` 压缩）** | **`80`（`-75.0%`）** | **`15,429.3 ms`（`1.27×`）** | **`530.9 tok/s`** |

- **结论**：每个 Prompt 仅 Prefill 1 次并立即写入 RadixCache，再通过 `fork_sequence` 零拷贝分叉给 16 条采样轨迹（非整块尾部共享页由 `allocate_slots_with_cow` 在写入前自动复制写时隔离），**Prefill 计算量直降 `16.0×`、峰值 KV 块直降 `75.0%`、整体 Rollout 提速 `1.27×`**。

#### M3.5a 原生 Metal MSL 零拷贝 PagedAttention Decode Kernel vs Gather+SDPA（0.6B BF16，`ctx=256`）

| Batch | Gather+SDPA 单层 | **Metal MSL 单层** | 单层加速 | 数值最大误差 | 24 层 Gather+SDPA | **24 层 Metal MSL** | **24 层整步加速** |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `B=1` | `0.201 ms` | `0.550 ms` | `0.37×` | `0.0e+00` | `10.62 ms` | `21.80 ms` | `0.49×` |
| `B=8` | `1.695 ms` | **`0.504 ms`** | **`3.36×`** | `0.0e+00` | `44.60 ms` | **`23.56 ms`** | **`1.89×`** |
| `B=16` | `3.200 ms` | **`0.510 ms`** | **`6.27×`** | `2.0e-06` | `77.48 ms` | **`26.03 ms`** | **`2.98×`** |

- **关键架构观察**：传统 Gather+SDPA 逐序列搬运物理页并串行发核，单层延迟随 Batch 线性膨胀（`0.201 → 1.695 → 3.200 ms`）；而自定义 **Metal MSL Online-Softmax PagedAttention Kernel** 将整个 Batch 的 `(B × H)` 个 Query 头映射为并发 Threadgroup 直接按 `block_tables` 间接寻址物理页池，从 `B=1` 到 `B=16` 单层耗时几乎恒定在 **`~0.51 ms`**！在 `B=16` 时实现 **单层 Attention `6.27×`、24 层完整 Decode 步 `2.98×` 实测加速**，且精度误差仅 `2e-6`。

#### M3.5b 长短 CoT 混合调度策略（16 短请求 + 6 长 CoT 混合）

| 策略 | 短请求 P50 TTFT | 短请求 P99 TTFT | 短请求平均 E2E | 全局 P99 ITL | 总墙钟耗时 |
| --- | --- | --- | --- | --- | --- |
| `fifo` | `923.6 ms` | `1824.8 ms` | `1520.6 ms` | `30.96 ms` | `5482.5 ms` |
| **`sjf`** | **`335.9 ms`（`-63.6%`）** | **`616.1 ms`（`-66.2%`）** | **`841.2 ms`（`-44.7%`）** | **`29.21 ms`** | `6439.4 ms` |
| `decode_priority` | `918.2 ms` | `1814.5 ms` | `1513.1 ms` | `31.38 ms` | `5480.3 ms` |

- **结论**：`sjf` 通过按剩余预算优先接纳短请求，彻底打破长 CoT 队头阻塞（HOL blocking），将短请求 **P50 TTFT 砍掉 `63.6%`、P99 TTFT 砍掉 `66.2%`、平均 E2E 砍掉 `44.7%`**；代价是长 CoT 尾段延后导致整体批次拉长 `17.5%`，直观呈现在线服务中交互尾延迟与总吞吐的经典权衡。

#### M3.5c Sparse MoE FFN 带宽墙实验（`8 Experts Top-2`，12 层，`656.2 MB` BF16）

| 路由模式 | Batch=1 | Batch=4 | Batch=16 | Batch=64 | 活跃专家占比变化 |
| --- | --- | --- | --- | --- | --- |
| **`uniform`（均衡路由）** | `18.25 ms` / `54.8 tok/s`（`25%`） | `23.75 ms` / `168.4 tok/s`（`100%`） | `28.43 ms` / `562.9 tok/s`（`100%`） | **`34.05 ms` / `1879.8 tok/s`**（`100%`） | `B=1` 仅搬 `2/8` 专家；`B≥4` 全部 `8/8` 激活 |
| **`skewed`（热点倾斜）** | `16.55 ms` / `60.4 tok/s`（`25%`） | `17.02 ms` / `235.0 tok/s`（`25%`） | `19.16 ms` / `835.0 tok/s`（`25%`） | **`21.28 ms` / `3007.6 tok/s`**（`25%`） | 始终仅搬 `2/8` 专家权重，单步节省 `37.5%` 带宽 |

- **结论**：在均衡路由下，Batch 从 `1` 增至 `64` 时单步延迟仅上升 `1.87×`（`18.25 → 34.05 ms`），吞吐暴涨 **`34.3×`**（`54.8 → 1879.8 tok/s`），直观展示 Sparse MoE 在小 Batch 下极度受限于权重带宽、必须靠大 Batch 摊薄每个专家权重的加载成本；而热点倾斜路由虽然单卡省下 `6/8` 专家加载带宽（`B=64` 吞吐高 `1.60×`），但在多卡 EP 并行中则会引发严重的跨卡热点失衡。

---

## 第二部分：Phase 3（M3.1–M3.5）RTX 5070 Ti（WSL2 + CUDA 13 + Triton 3.6 + CUDA Graph）实测

测试日期：`2026-12-20`
硬件环境：NVIDIA GeForce RTX 5070 Ti（Blackwell `sm_120`，70 SMs，15.92 GiB GDDR7），WSL2 (`6.6.87`)
软件环境：Python `3.12.3`（共享 `~/.venvs/ml-cu13` 零拷贝薄环境）、PyTorch `2.11.0+cu130`、Triton `3.6.0`
测试状态：`make test-cuda` **19/19 全通过**（`M3.5` Triton PagedAttention 相对 FP32 真值舍入到 BF16 误差实测 `0.0`，与 CUDA BF16 SDPA 最大差 1 ULP = `0.00390625`）。

### 2.1 Phase 3 核心指标与 Apple M4 Pro 横向对比

| 模块 | RTX 5070 Ti（WSL2 + CUDA 13 / Triton） | Apple M4 Pro（MPS / Metal MSL） | 核心跨硬件洞察 |
| --- | --- | --- | --- |
| **M3.3 CUDA Graph（0.6B BF16）** | Eager `30.268 ms` (`30.8 tok/s`) → **CUDA Graph `2.888 ms` (`293.4 tok/s`，`10.48×` 加速)** | Static `6.801 ms` (`139.8 tok/s`) | 开启 CUDA Graph 彻底消除 WSL2 宿主发核税，反超 M4 Pro **`2.35×`** |
| **M3.5a PagedAttention Kernel（`B=16`, `ctx=256`）** | Gather `6.079 ms` → **Triton `0.049 ms`（`123.25×`！）**；24 层整步 `206.39 → 29.45 ms`（**`7.01×`**） | Metal MSL `0.510 ms`（`6.27×`）；24 层整步 `77.48 → 26.03 ms`（`2.98×`） | Triton 单层仅 **49 µs**（比 M4 Pro Metal 快 **`10.4×`**）；24 层整步在 `B=1→16` 稳态 `34.9 → 29.5 ms` 说明剩余耗时几乎全是 WSL2 Python 发核税 |
| **M3.1 动态 $\gamma$ 投机解码（80/20 CoT, FP16）** | Target `2787.0 ms` → 固定 $\gamma=4$ `2542.1 ms` (`1.10×`) → **动态 $\gamma$ `1530.5 ms`（`1.82×`, `parity_ok=True`）**；0% 接受 Draft 调用 **`-74.1%`** | 动态 $\gamma$ `2.80×` | 即使未开 Graph，动态 $\gamma$ 已在 WSL2 Eager 上跑出明确正加速 |
| **M3.4 COW Fork 128 路 GRPO** | Prefill `32,768 → 2,048`（**`16.0×`**），峰值 KV `320 → 80` 块（**`-75.0%`**），`315.8 → 338.7 tok/s`（`1.07×`） | `418.7 → 530.9 tok/s`（`1.27×`） | 显存与 Prefill 收益硬件无关；WSL2 上须叠加上层分桶 CUDA Graph 才能把整步吞吐拉到 `1,000+ tok/s` |
| **M3.5b 长短 CoT 混合调度** | `sjf` 短请求 P50 TTFT `1848.8 → 1031.9 ms`（`-44.2%`），P99 TTFT `3477.7 → 1794.6 ms`（`-48.4%`） | P50 TTFT `-63.6%`，P99 `-66.2%` | 同样稳定打破长 CoT 队头阻塞，代价为整体批次墙钟拉长（`9963.9 → 14554.1 ms`） |
| **M3.5c Sparse MoE（8E Top-2）** | `uniform` `B=1→64`：`89.12 → 81.70 ms`，吞吐 `11.2 → 783.3 tok/s`（**`70.0×`**） | `18.25 → 34.05 ms`（`34.3×`） | 大 Batch 同时摊薄专家权重带宽与 WSL2 发核税 |

> **精度边界说明**：在 16-bit 合成随机权重下，`M3.3`（BF16）与 `M2.4b`（FP16 on CUDA）存在局部 argmax 尾数翻转（`parity_ok=False`），而 `M3.1` 80/20 CoT（`parity_ok=True`）及全部 19 项 FP32/结构单测 100% 精确通过。

---

## 第三部分：Phase 2（M2.1–M2.4）RTX 5070 Ti WSL2 历史实测

测试日期：2026-11-21
硬件环境：NVIDIA GeForce RTX 5070 Ti（`sm_120`，15.92 GiB GDDR7），WSL2 (`6.6.87`)
软件环境：PyTorch `2.10.0+cu128`，离线 Qwen3 架构维度模型（GQA + RoPE + RMSNorm + SwiGLU）

### 2.1 M2.1 Static KV vs Concat KV（0.6B 架构 BF16，Prompt=256, Gen=128）
- `concat`：Median ITL `35.95 ms`（26.4 tok/s）；`static`：Median ITL `45.78 ms`（21.0 tok/s）。
- **结论**：在 WSL2 Python Eager 模式下，24 层每步 ~35–45 ms 的宿主发核税完全掩盖了短上下文下 `torch.cat` 的显存拷贝差；Static KV 的核心工程价值在于**消除长上下文 $O(L^2)$ 拷贝**，以及作为 **CUDA Graph 捕获的前提（地址静态不可变）**。

### 2.2 M2.2 Static KV vs Paged KV 显存碎片（固定 8192 token 预算，max_len=1024，block_size=16）
- **Static KV**：仅能并发 **8 条**请求，内部碎片浪费高达 **89.0%**；
- **Paged KV**：并发飙升至 **38 条**（**4.75× 并发增益**），内部碎片骤降至 **1.74%**。

### 2.3 M2.3 Continuous Batching：Chunked Prefill 与抢占（Recompute vs CPU Swap）
- **Chunked Prefill**（6 条 Decode + 2 条 384-token 长 Prefill）：在无 CUDA Graph 的 WSL2 Eager 实现下，切分 chunk 增加了总迭代步数（20 → 23 步），高发核税推高了长 Prefill TTFT（`109.8 ms → 1525.0 ms`）且未压低 P99 ITL（`181.2 → 208.9 ms`）——与 Apple M4 Pro 原生 Metal 的 `-61.0%` P99 ITL 形成鲜明对照，直接印证 **Chunked Prefill 生效的前提是单步 launch 成本远低于长 Prefill 计算时间**。
- **Preemption（24 块紧张池）**：Recompute（3 次抢占，重算 359 tokens，总耗时 `4620.4 ms`）与 CPU Swap（4 次抢占，PCIe Swap-out `76.51 ms` + Swap-in `26.64 ms`，总耗时 `4645.1 ms`）几乎持平——验证了为什么 vLLM 对中短序列默认采用 **Recompute** 而非 CPU Swap。

### 2.4 M2.4 Radix Prefix Cache（LRU vs LFU）与 Speculative Decoding（0.6B + 4B）
- **Radix Prefix Cache**：无缓存 `0.0%` → **Radix LRU `58.1%`**（29 次淘汰）→ **Radix LFU `68.6%`**（18 次淘汰）。
- **Speculative Decoding（WSL2 Eager 0.6B + 4B，$\gamma=4$）**：Target-Only `2238.2 ms` → 未对齐 `11372.1 ms`（`0.20×`）→ 模拟 75% 对齐（BF16 下 33.3% 接受）`4564.6 ms`（`0.49×`）——直接催生了 Phase 3 的 **4 层极浅 Draft（M3.3）+ 动态 $\gamma$（M3.1）** 演进路线。
