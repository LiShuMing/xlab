# llama.cpp 架构剖析与源码阅读笔记（b8578）

> 源码锚定基线：`ggml-org/llama.cpp` `master`（`f5d1c4179`，tag `b8578`，默认 checkout 位于 `$HOME/work/llama.cpp`）。
> 配套编译与五层实验手册：[profiling-guide.md](profiling-guide.md)；实测数据记录：[../RESULTS.md](../RESULTS.md)。

## 1. 核心定位与设计哲学

`llama.cpp` 是面向**异构本地硬件（CPU / CUDA / Metal / Vulkan / ROCm / SYCL）与低比特量化推理**的 C/C++ 大模型推理引擎，底层构建在自研轻量张量计算库 `ggml` 之上。与面向数据中心高并发吞吐的 `vLLM` / `SGLang` 相比，其核心取舍体现在四点：

1. **零重型框架依赖**：不依赖 PyTorch / Python 运行时，核心库 `libllama` + `libggml` 为纯 C/C++（C API 定义在 `include/llama.h`），单二进制即可部署。
2. **量化原生（Quantization-First）**：从文件格式（GGUF）到内存布局再到算子内核（如 `Q4_K_M`、`Q8_0`、`IQ*`）全程以量化块（block）为一等公民，在消费级 GPU 显存带宽受限场景下直接压缩权重访存量。
3. **静态规划 + 异构调度**：不走动态 eager tensor 分配，而是先构建显式计算图（`ggml_cgraph`），由调度器（`ggml_backend_sched`）将算子切分到多后端，再由静态内存规划器（`ggml_gallocr`）在图执行前一次性规划生命周期复用缓冲区。
4. **统一的混合记忆抽象**：不仅支持标准 Transformer KV Cache，还原生统一抽象了 Recurrent/SSM State 以及 Attention + SSM 混合架构（如 `qwen35`、`jamba`）的内存状态管理。

## 2. 顶层分层架构

```text
+-----------------------------------------------------------------------------+
| 应用与工具层 (tools/ & examples/)                                            |
|   llama-cli | llama-server (HTTP/WebUI) | llama-bench | llama-batched-bench |
|   llama-fit-params | llama-perplexity | llama-quantize | llama-debug        |
+-----------------------------------------------------------------------------+
                                      |  C API (include/llama.h)
                                      v
+-----------------------------------------------------------------------------+
| 模型与推理编排层 (src/)                                                       |
|   模型加载/映射 : llama-model.cpp, llama-model-loader.cpp, llama-mmap.cpp    |
|   词表与采样    : llama-vocab.cpp, llama-sampler.cpp, llama-grammar.cpp      |
|   推理上下文    : llama-context.cpp (encode / decode / process_ubatch)       |
|   计算图构建    : llama-graph.cpp, src/models/*.cpp (如 llama.cpp, qwen35.cpp)|
|   记忆管理体系  : llama-memory.h -> llama-kv-cache / recurrent / hybrid      |
+-----------------------------------------------------------------------------+
                                      |  ggml_cgraph + ggml_backend_sched
                                      v
+-----------------------------------------------------------------------------+
| 张量引擎与异构调度层 (ggml/src/)                                              |
|   核心图与量化  : ggml.c, ggml-quants.c, gguf.cpp                            |
|   多后端调度    : ggml-backend.cpp (split_graph / alloc / compute_async)     |
|   静态内存规划  : ggml-alloc.c (ggml_gallocr 生命周期复用)                    |
+-----------------------------------------------------------------------------+
                                      |  Backend Interface
                                      v
+-----------------------------------------------------------------------------+
| 硬件后端层 (ggml/src/ggml-*)                                                 |
|   ggml-cuda (MMVQ / MMQ / cuBLAS / FlashAttention / CUDA Graphs / Fusion)   |
|   ggml-cpu  (AVX2 / AVX-512 / VNNI / BF16 / llamafile / OpenMP / Repack)    |
|   ggml-metal | ggml-vulkan | ggml-hip | ggml-sycl | ggml-rpc ...            |
+-----------------------------------------------------------------------------+
```

## 3. 源码锚定的五大核心机制

### 3.1 一次 `llama_decode()` 的完整执行主链

核心入口位于 `src/llama-context.cpp`：

1. **初始化期预留（`llama_context::sched_reserve()`，`src/llama-context.cpp:387`）**：
   - 在真正推理前调用 `graph_reserve()`（`src/llama-context.cpp:2083`）构造最坏情况的测量计算图（最大 `n_ubatch`、`n_tokens`），交给 `ggml_backend_sched_reserve()` 计算各后端所需 compute buffer 峰值并预先分配，避免推理期频繁 `cudaMalloc` 抖动或中途 OOM。
2. **批切分与记忆准备（`llama_context::decode()`，`src/llama-context.cpp:1529`）**：
   - 将外部传入的 `llama_batch` 按 `n_ubatch`（物理微批大小）和序列约束拆分为若干 `llama_ubatch`（由 `llama_batch_allocr` 负责，位于 `src/llama-batch.cpp`）。
   - 向 `llama_memory_i` 申请本批 token 对应的槽位（slot），返回本次调用的 `llama_memory_context_i`。
3. **微批执行与计算图复用（`llama_context::process_ubatch()`，`src/llama-context.cpp:1167`）**：
   - 检查上一次构建的 `llm_graph_result` 是否满足 `res->can_reuse(gparams)`（`src/llama-context.cpp:1181`，实现在 `src/llama-graph.h:564`）。
   - **图复用命中（Decode 阶段常见）**：当 `ubatch` 形状、序列布局、KV 状态兼容时，跳过重新构图与调度切分，仅刷新 `llm_graph_input_i` 的输入张量数据（token IDs、位置编码、KV 掩码、输出索引等）。环境变量 `LLAMA_GRAPH_REUSE_DISABLE=1` 可强制禁用该优化做消融对照。
   - **图复用未命中**：调用对应模型架构的构图器（如 `src/models/llama.cpp`、`src/models/qwen35.cpp`）构建 `ggml_cgraph`，再由 `ggml_backend_sched_alloc_graph()` 完成跨后端切分与显存绑定。
4. **异步执行与同步（`llama_context::graph_compute()`，`src/llama-context.cpp:2168`）**：
   - 内部调用 `ggml_backend_sched_graph_compute_async(sched.get(), gf)` 提交给各后端队列执行，随后同步并拷出所需 logits / embeddings。

### 3.2 统一的记忆抽象体系（`llama_memory_i`）

随着长上下文、滑动窗口（SWA）与混合 SSM 架构的普及，`llama.cpp` 将“状态缓存”抽象为统一接口 `llama_memory_i` / `llama_memory_context_i`（`src/llama-memory.h`），派生出四类核心实现：

| 实现类 | 源码位置 | 适用架构与特征 |
| :--- | :--- | :--- |
| `llama_kv_cache` | `src/llama-kv-cache.h` / `.cpp` | 标准 Transformer 逐层 K/V 张量缓存；支持统一槽位池、序列复制/裁剪、`f16`/`q8_0`/`q4_0` KV 量化。 |
| `llama_kv_cache_iswa` | `src/llama-kv-cache-iswa.h` | 交替滑动窗口 + 全注意力（Interleaved Sliding Window Attention，如 Gemma / Mistral SWA）。 |
| `llama_memory_recurrent` | `src/llama-memory-recurrent.h` | 纯循环/状态空间模型（Mamba / RWKV），维护固定大小的卷积状态与循环隐状态，内存不随上下文线性增长。 |
| `llama_memory_hybrid`（及 `iswa` 变体） | `src/llama-memory-hybrid.h` | **Attention + SSM 混合架构**（如 `qwen35`，见 `src/models/qwen35.cpp`：每 4 层 1 层 Full Attention + 3 层 SSM），内部组合一个 KV Cache 与一个 Recurrent Memory。 |

> **为什么值得重点研读**：相比仅支持标准 PagedAttention 的引擎，`llama_memory_hybrid` 清晰展示了如何在同一套 `ubatch` 调度接口下同时维护“随 seq_len 增长的 KV Cache”与“固定体积但需回滚/快照的 Recurrent State”。

### 3.3 多后端异构调度器与静态内存规划（`ggml-backend` & `ggml-alloc`）

核心实现在 `ggml/src/ggml-backend.cpp` 与 `ggml/src/ggml-alloc.c`：

- **图切分（`ggml_backend_sched_split_graph()`，`ggml/src/ggml-backend.cpp:925`）**：
  - 依据每个权重张量所在设备（例如通过 `-ngl` 或 `-ot <regex>=CPU` 指定的缓冲区类型）及后端算子支持度（`supports_op`），把一张完整计算图切分成多个连续子图（splits）。
  - 在相邻子图跨后端（如 GPU → CPU 或 CPU → GPU）的边界自动插入拷贝节点，实现无侵入的 CPU/GPU 混合推理。
  - 可通过 `GGML_SCHED_DEBUG=1`（或 `2`）在运行时直接打印完整切分决策与拷贝点。
- **静态生命周期内存复用（`ggml_gallocr`）**：
  - `ggml-alloc.c` 通过分析计算图中每个中间激活张量的首次写入和最后一次消费节点，在单块大缓冲区内做动态偏移复用（类似编译器寄存器分配），避免逐算子申请/释放显存，同时极大压低 compute buffer 峰值。
  - 结合 `llama_memory_breakdown_print` 日志，可将显存精确拆分为 `model`（权重）+ `context`（KV/SSM 状态）+ `compute`（临时激活图缓冲）三部分。

### 3.4 CUDA 后端核心路径（`ggml/src/ggml-cuda/`）

`llama.cpp` 的 GPU 性能核心集中在矩阵乘（`MUL_MAT`）、注意力（`FLASH_ATTN_EXT`）、CUDA Graph 与算子融合四大机制：

1. **矩阵乘三路分发（`ggml_cuda_op_mul_mat()`，`ggml/src/ggml-cuda/ggml-cuda.cu:1507`）**：
   - **MMVQ（`mmvq.cu`）**：面向 **Decode 阶段**（极小 batch，如 `bs=1..8`），典型 **Memory-Bound（显存带宽受限）**。直接将量化权重按块读入寄存器并在片上反量化做向量-矩阵乘，避免把权重反量化回全局显存。
   - **MMQ（`mmq.cu`）**：面向量化模型的中大批量（**Prefill 阶段**或高并发 batch），利用 Tensor Core / DP4A 自定义量化矩阵乘核，在减少额外反量化显存占用的同时保持高算力利用率。
   - **cuBLAS（`ggml_cuda_op_mul_mat_cublas()`，`ggml-cuda.cu:1272`）**：反量化到 FP16 后调用 cuBLAS GEMM。可通过编译选项 `-DGGML_CUDA_FORCE_MMQ=ON` 与 `-DGGML_CUDA_FORCE_CUBLAS=ON` 在不同架构 GPU（如 Blackwell `sm_120`）上做横向实测对比。
2. **FlashAttention（`fattn.cu` / `fattn-mma-f16.cuh` / `fattn-vec.cuh`）**：
   - 将 `Q·K^T -> Softmax -> ·V` 融合成单核，避免 `O(N^2)` 注意力矩阵落回 HBM，支持长上下文及量化 KV Cache（配合 `-DGGML_CUDA_FA_ALL_QUANTS=ON`）。
3. **CUDA Graphs（`GGML_CUDA_GRAPHS`，默认启用）**：
   - Decode 阶段单步算子多、每个 Kernel 执行时间极短（微秒级），CPU 侧逐个 launch 的开销显著。启用 CUDA Graphs 后，当 `llm_graph_result` 复用命中时直接以单次 Graph Replay 发射整张计算图，大幅压低 CPU-GPU 气泡。可用 `GGML_CUDA_DISABLE_GRAPHS=1` 量化其收益。
4. **算子融合（Fusion）**：
   - 在图执行期将相邻逐元素/归一化/激活算子合并减少全局显存读写；可用 `GGML_CUDA_DISABLE_FUSION=1` 做消融验证。

### 3.5 与 `vLLM` / `mini-vLLM` 的设计对照

| 维度 | `llama.cpp` | `vLLM`（及同仓库 `infer-engine` 实验室思路） |
| :--- | :--- | :--- |
| **核心优化目标** | 单机/边缘/消费级硬件低延迟、低显存占用、跨平台异构运行 | 数据中心多卡高并发吞吐、SLA 稳定 |
| **KV Cache 管理** | 静态预分配连续/统一槽位池（`llama_kv_cache`）+ 压缩量化（`q8_0`/`q4_0`）+ 混合 SSM 状态 | 块级虚拟分页（PagedAttention）消除并发碎片 + Prefix Caching |
| **量化体系** | 极细粒度块量化（K-quants / I-quants，2~8 bit 混合精度）原生核 | FP8 / AWQ / GPTQ / Marlin 等数据中心 Tensor Core 友好格式 |
| **执行模型** | 显式 `ggml_cgraph` + 图复用 + 静态内存规划 + 原生 C++ CUDA Graph | Python 调度循环 + PyTorch/Triton/FlashInfer 算子 + CUDA Graph |
| **混合 CPU/GPU** | 一等公民（逐层 `-ngl`、按张量正则 `-ot` 精准将 MoE 专家留在 CPU AVX-512） | 主要面向全 GPU，CPU offload 仅作兜底 |

## 4. 源码阅读与实验推进清单

- [x] **Phase 0：源码地图与核心接口锚定**（`llama-context.cpp`、`llama-graph.h`、`llama-memory-*.h`、`ggml-backend.cpp`、`ggml-cuda.cu`）
- [x] **Phase 1：端到端构建与基准基线**（已完成 CUDA 13.3 `sm_120a` + AVX-512 编译，完成 GPU FlashAttention / KV 量化 / 纯 CPU 线程扩展性全套基准，实测见 [../RESULTS.md](../RESULTS.md)）
- [x] **Phase 2（第一部分）：显存拆解、异构调度与架构兼容性实证**（已完成 `Qwen3-4B` 全 GPU vs `-ngl 20` 显存三段拆解与 `op_offload` 观测；实测 `Qwen3.8-27B` 因 `nextn_predict_layers=1` 超出 `b8578` 支持范围，待升级基线后复测 `qwen35` 混合架构）
- [x] **Phase 3（第一部分）：CUDA Kernel 消融与 `nsys` 时间线剖析**（已用 `llama-bench` + `nsys` 实证 CUDA Graphs 在 WSL2 下带来 2.63× Decode 加速，MMVQ+MMQ 占 GPU 算时 79.9%；`ncu` 待 Windows 开启性能计数器权限后补采 Roofline）
- [ ] **Phase 4：关键子系统源码精读**
  - [ ] `src/models/qwen35.cpp`：Attention + SSM 混合计算图构建细节
  - [ ] `ggml/src/ggml-alloc.c`：`ggml_gallocr` 张量生命周期复用算法
  - [ ] `ggml/src/ggml-cuda/mmvq.cu` & `mmq.cu`：量化反量化与 Warp/Tensor Core 排布
  - [ ] `tools/server/`：Continuous Batching 槽位调度与状态机
