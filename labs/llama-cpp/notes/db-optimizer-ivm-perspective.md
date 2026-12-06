# 从数据库 / Optimizer / IVM 视角理解 LLM 推理与 llama.cpp

> 配套架构笔记：[architecture.md](architecture.md)；实测数据基线：[../RESULTS.md](../RESULTS.md)。
> 源码锚定：`ggml-org/llama.cpp` `b8578`（`f5d1c4179`）。

本文把本机 RTX 5070 Ti + Zen 5 的实测数据与源码实现，整理为三条主线：**① 按“一个请求的一生”建立 LLM 推理物理直觉；② 厘清 `llama.cpp` 与 `vLLM` / `SGLang` 的定位关系；③ 提炼面向数据库执行引擎、Query Optimizer 与增量计算（IVM）工程师的六大架构借鉴。**

---

## 一、借实测逆向理解 LLM 推理的 5 个阶段

把一次 LLM 推理请求拆成 5 个物理阶段，每阶段均对应 [../RESULTS.md](../RESULTS.md) 中的实测数字与精确源码锚点：

| 阶段 | 核心计算与物理瓶颈 | 本机实测锚点（`Qwen3-4B-Q4_K_M`） | 源码锚点 |
| :--- | :--- | :--- | :--- |
| **1. 权重布局与量化** | 将 FP16 参数压缩为块量化（如 `Q4_K_M`），直接降低显存占用与解码搬运量 | 4.02B 参数从 ~8 GiB 压至 **`2,375 MiB`** | `src/llama-model.cpp`、`ggml/src/ggml-quants.c` |
| **2. Prefill vs Decode 割裂** | Prefill 把 $L$ 个 token 拼成矩阵做 GEMM（**Compute-Bound**）；Decode 每次 1 token 退化为 GEMV，每吐 1 字读全量权重（**Memory-Bandwidth-Bound**） | `pp2048 = 9,217 t/s` vs `tg128 = 170 t/s`（**相差 54×**）；纯 CPU 12 核 `tg16 = 16.64 t/s`（≈41.5 GB/s）vs GPU `170 t/s`（≈425 GB/s）；`nsys` 实证 MMVQ+MMQ 占 GPU 算时 **79.9%** | `ggml/src/ggml-cuda/ggml-cuda.cu`（`ggml_cuda_op_mul_mat`）、`mmvq.cu`、`mmq.cu` |
| **3. Attention 与 KV Cache** | 缓存历史 $K, V$ 避免重算，显存与访存随上下文 $d$ 线性增长；FlashAttention 把 $Q K^T \to \text{Softmax} \to V$ 融在片上 SRAM 避免 $O(N^2)$ 落 HBM | `-c 4096` 下 KV 占 `576 MiB`；`-fa 1` 让 `pp2048 @ d4096` 提速 **2.40×**（`3,050 → 7,322 t/s`）；`d0 → d8192` 下 `tg128` 从 `161 → 123.5 t/s`，对称 `q8_0` KV 量化反升至 **`125.1 t/s`** | `src/llama-kv-cache.cpp`、`ggml/src/ggml-cuda/fattn.cu` |
| **4. 计算图、内存规划与发射开销** | 单步前向含数百微秒级小算子；CPU 逐核发射延迟可能反超 GPU 实际算时 | `quantize_q8_1` 执行仅 `0.66 µs`、发射却要 `9.7 µs`；关 CUDA Graphs 时 `cudaLaunchKernel` 耗时 `455.4 ms` 是 GPU 总算时（`229.6 ms`）的 **2 倍**，Decode 暴跌 **-62%**；`ggml_gallocr` 把 36 层临时激活压至 **`301 MiB`** | `src/llama-context.cpp`（`decode`/`process_ubatch`）、`src/llama-graph.h`（`can_reuse`）、`ggml/src/ggml-alloc.c` |
| **5. 采样与多路并发** | 词表 logits 经 Temperature/Top-K/Top-P/Grammar 采样出 token；多请求通过 Continuous Batching 拼批复用权重读取，将 GEMV 推向 GEMM | 待通过 `llama-batched-bench` 实测 `batch=1 → 32` 吞吐/延迟拐点 | `src/llama-sampler.cpp`、`tools/server/server-context.cpp` |

---

## 二、`llama.cpp` 与 `vLLM` / `SGLang` 的关系

一句话定位：**三者解决的是同一套数学与硬件物理问题（上表 5 个阶段），但处于“单机端侧极致效率”与“数据中心高并发服务”两个互补生态位；底层算子物理规律高度相通，上层并发与内存调度取舍截然不同。**

### 1. 定位分工

- **`llama.cpp`**：**端侧 / 单机 / 异构低显存优先**。零 Python/PyTorch 依赖，面向消费级 GPU、Apple Silicon、纯 CPU AVX-512 与边缘设备，核心优势是低比特块量化（2~8 bit）、CPU/GPU 混合卸载和单用户低延迟。
- **`vLLM`**：**数据中心高并发服务事实标准**。以 **PagedAttention** 解决多请求并发下的 KV Cache 显存碎片，生态最广、多卡分布式（TP/PP/EP）与生产部署最成熟。
- **`SGLang`**：**数据中心高吞吐 + 复杂 Agent/多轮结构化生成先锋**。与 `vLLM` 同赛道竞争并互相借鉴，招牌是 **RadixAttention**（基数树自动管理跨请求前缀 KV 复用）、Zero-Overhead CPU Scheduler 以及大规模 MoE（PD 分离、EP）上的极致算子压榨。

### 2. 核心维度对照

| 维度 | `llama.cpp` | `vLLM` | `SGLang` |
| :--- | :--- | :--- | :--- |
| **主战场** | 本地单机、消费级 GPU、Mac、CPU 边缘端 | 数据中心多卡高并发在线服务 | 数据中心高并发 + 多轮/Agent/前缀高复用 + MoE |
| **技术栈** | 纯 C/C++ + 自研 `ggml` | Python 控制面 + PyTorch / Triton / FlashInfer / CUTLASS | 轻量化 Python 调度 + FlashInfer / Triton / 自研 CUDA 核 |
| **格式与量化** | GGUF；细粒度 K-quants / I-quants（2~8 bit 带宽优先） | Safetensors；FP8 / FP4 / AWQ / GPTQ / Marlin（算力优先） | 同 vLLM，对 FP8 / MoE 融合核优化极激进 |
| **KV Cache 管理** | 静态槽位池（`llama_kv_cache`）+ KV 量化 + 原生混合 SSM 状态（`llama_memory_hybrid`） | **PagedAttention**（类 OS 页表块级分页）+ Prefix Caching | **RadixAttention**（基数树 LRU 自动复用前缀） |
| **调度与分布式** | 单机 `llama-server` 槽位级 Continuous Batching + 前缀缓存 | Continuous Batching + Chunked Prefill + TP/PP/DP | Zero-Overhead Scheduler + Chunked Prefill + PD 分离 + EP |
| **CPU/GPU 混合** | **一等公民**（逐层 `-ngl` + 按张量正则 `-ot` 将 MoE 专家留 CPU） | GPU-first，CPU 主要作 KV swap 兜底 | GPU-first，聚焦集群多卡扩展 |

### 3. 学习衔接路线

1. **先通过 `llama.cpp` 吃透“单卡底层物理层”**：无框架黑盒，直接看清 GGUF、量化反量化（MMVQ/MMQ）、FlashAttention、静态内存规划、CUDA Graphs 与 CPU SIMD。
2. **再过渡到 `vLLM` / `SGLang` 的“高并发系统调度层”**：重点转向多请求场景下的 PagedAttention 块表、Radix Tree 前缀复用、Chunked Prefill、PD 分离与多卡通信（AllReduce / All-to-All）。

---

## 三、面向数据库 / Query Optimizer / IVM 工程师的六大借鉴

### 1. 增量计算（IVM）同构：`llama_memory_i` 统一多种状态语义

自回归推理本质是**流式增量视图维护（IVM）**：历史 KV 是物化状态，新 token 是 $\Delta x$，Online Softmax 满足结合律可做增量状态合并。`src/llama-memory.h` 将差异极大的四类状态抽象在统一事务化接口（`init_batch` / `apply` / `seq_rm` / `seq_cp`）之下：

| `llama.cpp` 状态类 | 数据库 / IVM 同构 | 核心启示 |
| :--- | :--- | :--- |
| `llama_kv_cache` | **Append-only 明细状态表**（支持前缀共享 `seq_cp` 与尾部撤回 `seq_rm`） | 低成本支持乐观执行回滚（投机解码撤回 ≈ IVM Retraction） |
| `llama_kv_cache_iswa` | **Sliding Window State**（带过期淘汰边界） | 窗口外状态自动淘汰，有界内存 |
| `llama_memory_recurrent` | **不可逆定长折叠聚合状态**（$O(1)$ 空间） | 不可直接截断撤回，回滚必须依赖状态快照（Checkpoint） |
| `llama_memory_hybrid` | **混合明细 + 折叠状态后端**（如 `qwen35` 的 Attention + SSM） | 在同一微批调度接口下统一协调两类状态生命周期，直接可借鉴给流批一体/DBSP 状态引擎 |

### 2. Query Optimizer 同构：物理算子分发、能力回退陷阱与 Dry-Run 估算

1. **按基数分发 + 压缩态直接执行**：
   - `ggml_cuda_op_mul_mat()` 按 batch 大小在 `MMVQ`（低基数/带宽受限）与 `MMQ`/`cuBLAS`（高基数/算力受限）间切换，等价于优化器按基数选 `Hash Join` vs `Nested Loop`。
   - `MMVQ` 将量化块读入寄存器后**片上解压即算**、不把解压权重落回全局显存，与列存引擎（DuckDB / Velox）在压缩态直接执行和 **Late Materialization** 完全同构。
2. **异构切分与“静默回退（Silent Fallback）”警示**：
   - `ggml_backend_sched_split_graph()`（`ggml/src/ggml-backend.cpp:925`）依据数据分布（Locality）与后端 `supports_op()`（Capability）切分子图并在边界插入 `cpy`，等价于分布式物理优化器插入 `Exchange` 算子。
   - **实测教训（[../RESULTS.md](../RESULTS.md) §3.2）**：默认 `GGML_CUDA_FA_ALL_QUANTS=OFF` 下，非对称 KV 量化因 CUDA `supports_op()` 返回 `false` 而**静默回退到 CPU**，吞吐暴跌 **49×~1,055×**。这提醒优化器设计者：**任何基于能力回退的异构调度器，若缺乏 Cost Guard 或显式 Fail-Fast 告警，一次静默降级比直接报错更具破坏力。**
3. **Dry-Run 内存估算与自动配平**：
   - `llama_params_fit()` 与 `llama_context::sched_reserve()` 在执行前构造最坏情况测量图，提前算出峰值资源并自动调整卸载/上下文策略，可对应数据库的 **Memory Grant Estimator 与准入控制（Admission Control）**。

### 3. 执行引擎同构：Plan Cache + CUDA Graphs ↔ Whole-Stage Codegen

- `llm_graph_result::can_reuse()`（`src/llama-graph.h:564`）即 **Prepared Plan Cache**：当物理微批形态未变时复用整个计算图拓扑，仅重绑输入参数。
- **CUDA Graphs（本机实测 2.63× 加速）↔ 消除 Volcano `next()` 解释开销**：当微算子耗时跌至亚微秒级（`quantize_q8_1 = 0.66 µs`）而跨边界提交开销高达 `9.7 µs` 时，控制面发射成为第一瓶颈。任何低延迟执行引擎面对高频小算子时，要么靠 **Vectorized Batching** 摊薄，要么靠 **Graph Capture / Whole-Stage Codegen** 消除边界调用。

### 4. 内存管理同构：`ggml_gallocr` 静态活性复用分配器

- `ggml/src/ggml-alloc.c` 对整张 DAG 做**编译期式静态活性分析（Liveness Analysis / 区间复用）**，按中间张量首次写入与最后消费节点在单块预留缓冲区内静态规划偏移。
- 实测 36 层模型中间激活 `compute` 缓冲仅需 **`301 MiB`**，推理全程零动态 `cudaMalloc` 碎片与锁竞争。对于拓扑固定/可复用的查询流水线或物化视图 DAG，静态缓冲规划极具借鉴价值。

### 5. 并发与线程模型：OLAP/OLTP 混合切分 + SMT 过订断崖

- **防队头阻塞**：`src/llama-batch.cpp` 将超长 Prompt（OLAP 型大算量）切成固定上限 `n_ubatch` 的微批与低延迟 Decode（OLTP 型）交错执行，与 Morsel-Driven / Micro-Batch 调度同构。
- **物理核甜点与自旋断崖**：纯 CPU（`-dev none`）实测在 **12 物理核**达峰值 `16.64 t/s`，拉满 24 逻辑线程后因屏障自旋与内存总线竞争**暴跌 -91% 至 `1.47 t/s`**，印证了内存带宽受限算子必须严格限制工作线程 ≤ 物理核数的铁律。

### 6. 极简可观测性与零重编译消融范式

- **运行时单变量消融开关**：`GGML_CUDA_DISABLE_GRAPHS=1`、`GGML_CUDA_DISABLE_FUSION=1`、`LLAMA_GRAPH_REUSE_DISABLE=1`、`GGML_SCHED_DEBUG=1`——让每项核心优化都能在 10 秒内通过控制变量法证伪或量化收益，非常值得引入数据库优化器与执行引擎。
- **强制资源拆账**：`llama_memory_breakdown_print` 固定输出 `model / context / compute / unaccounted`，杜绝黑盒内存增长。
- **内置多维扫参基准器**：`llama-bench` 原生支持参数笛卡尔积网格扫描与结构化导出（Markdown / CSV / JSON）。

---

## 四、高 ROI 源码精读推荐（面向 DB / Optimizer / IVM 背景）

1. **`src/llama-memory.h` + `src/llama-memory-hybrid.cpp`**：增量状态机如何统一管理 Append-only KV 与不可逆 Recurrent State。
2. **`ggml/src/ggml-alloc.c`**（`ggml_gallocr_alloc_graph_impl`）：DAG 静态生命周期复用分配器。
3. **`ggml/src/ggml-backend.cpp:925`**（`ggml_backend_sched_split_graph`）：异构计算图切分、能力回退与跨设备 Exchange 插入。
