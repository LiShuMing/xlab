# 本机编译、模型规划与五层性能剖析手册

> 对应架构与源码笔记：[architecture.md](architecture.md)；实测数据回填：[../RESULTS.md](../RESULTS.md)。

## 1. 实验环境基线与避坑清单

| 项目 | 当前环境基线 | 关键注意事项 |
| :--- | :--- | :--- |
| **OS** | Ubuntu 24.04.4 LTS（WSL2） | 跨 `/mnt/c`（9P 协议）读取大文件 I/O 较慢；基准测试前应将 GGUF 复制到 WSL2 本地 ext4 分区。 |
| **GPU** | NVIDIA GeForce RTX 5070 Ti（Blackwell，`sm_120`，16,303 MiB VRAM） | 16 GiB 显存可全量驻留 4B~14B（`Q4_K_M`）模型；27B `Q4_K_M` 需部分 offload 到 CPU。 |
| **CPU** | AMD Ryzen AI 9 HX 370（12 物理核 / 24 线程，Zen 5） | 支持完整 AVX2 + AVX-512（`avx512f/bw/vl/vnni/bf16/vbmi`）；纯 CPU 线程数通常以物理核数（12）为拐点。 |
| **WSL2 内存** | 默认分配 **15 GiB RAM** + 4 GiB Swap | **小于 GPU 显存**：跑 15 GiB+ 模型或混合 offload 前，建议在 `%USERPROFILE%\.wslconfig` 增加 `memory=24GB`（视宿主机总内存而定）并重启 WSL。 |
| **CUDA 版本冲突** | `/usr/local/cuda` 为 CUDA 13.3（含 `nsys`/`ncu`），而用户目录 `$HOME/.local/bin/nvcc` 软链指向 CUDA 12.8 且排在 `PATH` 前面 | CMake 的 `FindCUDAToolkit` 会优先扫 `PATH` 下的 `nvcc` 导致找不到 `cuda_runtime.h`；必须**同时**将 `/usr/local/cuda/bin` 置于 `PATH` 前面并传入 `-DCUDAToolkit_ROOT=/usr/local/cuda -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc`（本 lab `Makefile` 已内置）。 |

## 2. 编译方案

### 2.1 性能与 Profiling 版（`RelWithDebInfo`）

同时保留 `-O3` 优化与调试符号（便于 `nsys` / `gdb` 还原函数名），只编译 `sm_120` 单架构以缩短编译耗时，同时开启 `GGML_NATIVE=ON` 激活 AVX-512：

```bash
make build CUDA_HOME=/usr/local/cuda CUDA_ARCH=120
```

等价原生 CMake 命令：

```bash
PATH="/usr/local/cuda/bin:$PATH" cmake -S "$HOME/work/llama.cpp" -B "$HOME/work/llama.cpp/build" \
  -DCMAKE_BUILD_TYPE=RelWithDebInfo \
  -DGGML_CUDA=ON \
  -DCUDAToolkit_ROOT=/usr/local/cuda \
  -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc \
  -DCMAKE_CUDA_ARCHITECTURES=120 \
  -DGGML_NATIVE=ON

cmake --build "$HOME/work/llama.cpp/build" -j 12
```

> 可选扩展：安装 `ninja-build` / `ccache` 加快二次增量编译；若需压测全部 KV 量化组合的 FlashAttention，可加 `-DGGML_CUDA_FA_ALL_QUANTS=ON`。

### 2.2 源码单步调试版（`Debug`）

```bash
make build-debug CUDA_HOME=/usr/local/cuda CUDA_ARCH=120
```

## 3. 模型选型与兼容性策略

| 实验目标 | 推荐模型 | 兼容性与实操说明 |
| :--- | :--- | :--- |
| **全 GPU 纯净性能剖析**（`llama-bench` / `nsys` / `ncu` Roofline） | 4B~8B `Q4_K_M`（约 2.5~5 GiB，如 `Qwen2.5-7B` / `Qwen3-8B`） | **建议优先准备一份**：可全量驻留 RTX 5070 Ti 显存并留足长上下文与批处理空间，无 CPU offload 干扰。可通过 `llama-cli -hf <repo>:<quant>` 拉取。 |
| **混合架构（Attention+SSM）与异构 offload 分析** | 本地已有 `Qwen3.8-27B-Q4_K_M.gguf`（15.66 GiB，架构 `qwen35`，65 层 + `mmproj`） | `b8578` 原生支持 `qwen35`；因权重接近 16 GiB 上限，天然适合测试 `llama-fit-params` 与 GPU/CPU 边界切分（建议复制到 WSL2 ext4 并调大 `.wslconfig` 内存）。 |
| **零负担轻量权重** | 本地 HF 缓存已有 `BAAI/bge-small-zh-v1.5`（93 MiB） | 完整本地中文 BERT Embedding 权重（注：`convert_hf_to_gguf.py` 暂未内置该中文 WordPiece pre-tokenizer，可用于 PyTorch Embedding 实验）。 |

> **本机模型位置索引**：已统一维护在 `$HOME/.MODELS`，可直接运行 `make list-models` 查看各模型路径。

## 4. 五层渐进式分析实验

### Lab 1：端到端基准吞吐（Prefill / Decode / 线程 / 并发）

使用 `llama-bench`（剔除 tokenize 与 sampling，精准隔离计算图耗时）：

```bash
# GPU 扫参：Prefill(pp) / Decode(tg)、上下文深度(-d)、FlashAttention(-fa)、批大小(-b)
make bench MODEL="$MODEL"

# GPU 对比 KV Cache 量化（f16 vs q8_0）在长上下文下的吞吐
"$HOME/work/llama.cpp/build/bin/llama-bench" -m "$MODEL" -ngl 99 -fa 1 \
  -p 512 -n 128 -d 4096,8192 -ctk f16,q8_0 -ctv f16,q8_0 -o md

# CPU (Zen 5 AVX-512) 线程扩展性
make bench-cpu MODEL="$MODEL"
```

**关键换算**：
- Decode 有效显存带宽估算：`BW_eff (GB/s) ≈ 有效权重体积 (GB) × tg (tok/s)`，对照 RTX 5070 Ti 理论显存带宽判断带宽利用率。

### Lab 2：显存拆解、异构切分与 KV Cache 调度观测

```bash
# 1. 自动拟合本机显存最优参数（尤其适用于 27B 或 MoE）
make fit-params MODEL="$MODEL"

# 2. 打印多后端计算图切分详情（每层落在 CUDA0 还是 CPU、跨设备拷贝节点）
GGML_SCHED_DEBUG=1 "$HOME/work/llama.cpp/build/bin/llama-cli" \
  -m "$MODEL" -ngl 50 -n 8 -p "Hello" --no-conversation

# 3. 观测 KV Cache 槽位分配与 micro-batch 切分
LLAMA_KV_CACHE_DEBUG=1 LLAMA_BATCH_DEBUG=1 \
  "$HOME/work/llama.cpp/build/bin/llama-cli" \
  -m "$MODEL" -ngl 99 -n 16 -p "Hello world" --no-conversation
```

重点记录日志中的 `llama_memory_breakdown_print`（`model / context / compute` 三段显存占用）。

### Lab 3：核心优化机制消融实验（Ablation）

```bash
# 一键对比：Baseline vs 关 CUDA Graphs vs 关 CUDA Fusion
make ablation MODEL="$MODEL"

# 单独对照：关闭计算图复用
LLAMA_GRAPH_REUSE_DISABLE=1 "$HOME/work/llama.cpp/build/bin/llama-cli" \
  -m "$MODEL" -ngl 99 -n 128 -p "Hello" --no-conversation
```

进阶对照：另建构建目录分别测试 `-DGGML_CUDA_FORCE_MMQ=ON` 与 `-DGGML_CUDA_FORCE_CUBLAS=ON`，对比自定义量化核与 cuBLAS 在 Blackwell 架构上的 `pp` / `tg` 差异。

### Lab 4：算子微基准、张量追踪与 GGUF 静态剖析

```bash
# 1. 毫秒级解析 GGUF 头部元数据（零依赖、不 memmap）
make inspect-gguf MODEL="$MODEL"

# 2. 单算子性能微基准（MUL_MAT / FLASH_ATTN_EXT）
"$HOME/work/llama.cpp/build/bin/test-backend-ops" perf -o MUL_MAT -b CUDA0
"$HOME/work/llama.cpp/build/bin/test-backend-ops" perf -o FLASH_ATTN_EXT -b CUDA0

# 3. 逐算子输出张量值与 logits 落盘
"$HOME/work/llama.cpp/build/bin/llama-debug" \
  -m "$MODEL" -ngl 99 -p "Hello" --tensor-filter "blk\.0\." --verbose
```

### Lab 5：GPU 硬件级 Profiling（`nsys` & `ncu`）

```bash
# 1. Nsight Systems：分别采集关/开 CUDA Graph 的时间线与 Kernel 耗时分布
make profile-nsys MODEL="$MODEL"

# 2. Nsight Compute：采样 Decode 核心量化矩阵-向量乘 Kernel (mul_mat_vec_q)
make profile-ncu MODEL="$MODEL"
```

> **WSL2 `ncu` 权限前置**：需先在 Windows 侧 **NVIDIA 控制面板 → Developer → Manage GPU Performance Counters** 开启 *"Allow access to the GPU performance counters to all users"*。产物保存在 `.local/nsys/` 与 `.local/ncu/`，可直接用 Windows 侧 Nsight Systems / Nsight Compute GUI 打开分析 Roofline（`Memory Throughput %` vs `SM Throughput %`）与 `Warp State Statistics`。
