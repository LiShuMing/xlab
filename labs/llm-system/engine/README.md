# infer-engine — 从零实现的单机迷你推理引擎（mini-vLLM）

前置条件：
- **macOS Apple Silicon GPU（MPS + Metal MSL）** 或 **Linux / WSL2 + NVIDIA CUDA GPU（CUDA Graph + Triton）**，纯 CPU 亦可运行单元测试；
- Python `3.11+`、PyTorch（支持 `mps` 或 `cuda`；推荐在目录内建独立 `.venv`，`Makefile` 自动优先使用 `.venv/bin/python`）。

本目录 100% 自包含，不依赖同仓库其他 lab 或外部模型下载；所有运行产物写入被忽略的 `.local/`。

## 覆盖机制（Phase 2 M2.1–M2.4 + Phase 3 M3.1–M3.5）

| 模块 | 源码 | 核心机制与教学点 |
| --- | --- | --- |
| **跨后端设备抽象** | [device.py](src/infer_engine/device.py) | 统一 `cuda` / `mps` / `cpu` 设备解析、精确同步（`synchronize`）、缓存清理与硬件元信息探测 |
| **M2.1 Static vs Concat KV** | [model.py](src/infer_engine/model.py) | Qwen3 风格 GQA + RoPE + RMSNorm + SwiGLU；预分配定长 KV 槽位消除 `torch.cat` 重分配 |
| **M2.2 / M3.4 Paged KV & COW** | [paged_kv.py](src/infer_engine/paged_kv.py) | 固定 `block_size` 物理页池、逻辑页表、引用计数、CPU Swap-Out/In、**零拷贝 `fork_sequence` 与非整块尾部真 Copy-on-Write** |
| **M2.3 / M3.2 / M3.4 / M3.5b 调度器** | [scheduler.py](src/infer_engine/scheduler.py) | Waiting / Running / Swapped 三队列、Chunked Prefill、Recompute vs Swap、**GPU 融合 `logprob/entropy/topk_conf` 与生成期低置信度早停**、**`SequenceGroup` 共享 Prefill 组采样**、`fifo / sjf / decode_priority` 混合 CoT 调度 |
| **M2.4 Radix Prefix Cache** | [prefix_cache.py](src/infer_engine/prefix_cache.py) | 按 block 哈希建前缀树，Prefill 完成即刻入缓存，对比 LRU 与 LFU（频率感知）在扫描污染下的命中率与 TTFT |
| **M2.4 / M3.1 动态投机解码** | [speculative.py](src/infer_engine/speculative.py) | Leviathan 无损拒绝采样、**熵感知动态 $\gamma \in [\gamma_{\min}, \gamma_{\max}]$**、合并满接受 `draft_pending_tokens` 消除冗余 Draft 发核 |
| **M3.3 Static Decode & 浅草稿** | [cuda_graph.py](src/infer_engine/cuda_graph.py) | NVIDIA CUDA 上自动捕获 `torch.cuda.CUDAGraph`；Apple MPS 上运行固定形状 `StaticKVCache.update_static` 静态路径；4 层浅 Draft（`QWEN_SHALLOW_DRAFT_CONFIG`）对比 24 层 0.6B Draft |
| **M3.5a 零拷贝 PagedAttention Kernel** | [paged_attention.py](src/infer_engine/paged_attention.py) | **Apple Silicon 原生 Metal Shading Language（MSL，`torch.mps.compile_shader`）** 与 **NVIDIA Triton** 单文件 Online-Softmax PagedAttention Decode Kernel，消除 gather 拷贝，并附纯 PyTorch 参考回退 |
| **M3.5c Sparse MoE FFN** | [model.py](src/infer_engine/model.py) | `8 Experts Top-2` 稀疏 MoE 层，支持 `learned / uniform / skewed` 路由模式，复现小 Batch 权重带宽墙与热点负载倾斜 |

## 快速运行

```bash
cd labs/infer-engine

# 0. 可选：创建独立虚拟环境（若系统 Python 未装 PyTorch）
uv venv .venv --python 3.11 && uv pip install --python .venv/bin/python "torch>=2.8,<3"

# 1. 运行单元测试（强制指定设备，不可用时报错不静默降级）
make test-cpu
make test-mps    # Apple Silicon Mac GPU（含 Metal MSL PagedAttention 数值对拍）
make test-cuda   # NVIDIA CUDA GPU（含 CUDA Graph 与 Triton PagedAttention 对拍）

# 2. 运行 Phase 2 + Phase 3 全量基准测试（自动检测 cuda / mps）
make bench

# 3. 生成离线 HTML 观测报告（.local/report.html）
make report
```

`make test` 自动选择设备；也可用 `make test TEST_DEVICE=mps` 或 `TEST_DEVICE=cuda:0` 显式指定。
全部基准均使用 Qwen3 架构维度的合成权重，不下载外部模型；完整实测数据与跨硬件（Apple M4 Pro MPS vs RTX 5070 Ti WSL2）对比见 [RESULTS.md](RESULTS.md)，Phase 3 详细设计见 [PHASE3_ROADMAP.md](PHASE3_ROADMAP.md)。
