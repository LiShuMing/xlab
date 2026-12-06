# llama-cpp — 本地大模型推理引擎源码剖析与性能实验台

前置条件：Linux / WSL2、NVIDIA CUDA GPU（推荐 Compute Capability 8.0+，本机基线 RTX 5070 Ti `sm_120` 16 GiB VRAM）、CUDA Toolkit（`nvcc`、`nsys`、`ncu`）、CMake 3.14+、GCC/Clang、Python 3.10+，以及本地 `llama.cpp` 源码 checkout（默认 `LLAMA_DIR=$HOME/work/llama.cpp`，基线 `b8578` / `f5d1c4179`）。

本目录自包含，不依赖仓库其他语言目录；所有运行日志、Profiling 报告与临时转换模型写入被忽略的 `.local/`。

## 目录结构

```text
labs/llama-cpp/
├── .gitignore                 # 忽略 .local/ 与 nsys/ncu 报告产物
├── Makefile                   # 统一调度入口（check-env / build / bench / ablation / profile-*）
├── README.md                  # 本文件：环境前提、目录导航与快速开始
├── RESULTS.md                 # 本机实测基线、实验记录表与证据边界
├── notes/
│   ├── architecture.md                 # 源码锚定架构剖析（decode / llama_memory_i / ggml-sched / CUDA 核）
│   ├── db-optimizer-ivm-perspective.md # DB / Optimizer / IVM 视角映射、与 vLLM/SGLang 关系及六大借鉴
│   └── profiling-guide.md              # 本机编译避坑、模型选型与 Lab 1~5 分层剖析手册
└── scripts/
    └── inspect_gguf.py        # 零依赖 GGUF 头部元数据快速解析脚本（不 memmap，适合跨盘检查）
```

## 快速开始

```bash
cd labs/llama-cpp

# 1. 环境体检（检查 GPU、CUDA 路径冲突、WSL2 内存与 llama.cpp 目录）
make check-env

# 2. 针对本机 RTX 5070 Ti (sm_120) + AVX-512 编译 RelWithDebInfo 版
make build CUDA_HOME=/usr/local/cuda CUDA_ARCH=120

# 3. 毫秒级解析任意 GGUF 文件元数据（架构、层数、上下文、量化类型）
make inspect-gguf MODEL=/path/to/model.gguf

# 4. Lab 1: 端到端 Prefill / Decode / FlashAttention 基准
make bench MODEL=/path/to/model.gguf

# 5. Lab 2: 自动显存规划（适合接近显存上限的模型，如 27B）
make fit-params MODEL=/path/to/model.gguf

# 6. Lab 3: CUDA Graphs / Fusion 消融实验
make ablation MODEL=/path/to/model.gguf

# 7. Lab 5: Nsight Systems 时间线 & Nsight Compute 单核剖析（报告写入 .local/）
make profile-nsys MODEL=/path/to/model.gguf
make profile-ncu  MODEL=/path/to/model.gguf
```

## 本机环境关键注意点

1. **显式指定 CUDA Toolkit**：若 `PATH` 中存在多个 `nvcc`（例如用户目录软链到旧版 CUDA，而 `/usr/local/cuda` 为新版），请始终通过 `CUDA_HOME=/usr/local/cuda` 传入 `make build`。
2. **WSL2 内存上限**：若加载 15 GiB+ 模型（如 27B `Q4_K_M`）或做 CPU/GPU 混合 offload，请先确认 `%USERPROFILE%\.wslconfig` 中的 `memory=` 足够大，并将测试模型复制到 WSL2 本地 ext4 分区以避开 `/mnt/c`（9P 协议）I/O 瓶颈。
3. **WSL2 硬件计数器权限**：执行 `make profile-ncu` 前需在 Windows 侧 NVIDIA 控制面板开启 *"Allow access to the GPU performance counters to all users"*。

## 学习路径与文档索引

- 深入理解核心架构与源码锚点：[notes/architecture.md](notes/architecture.md)
- 从数据库 / Optimizer / IVM 视角梳理推理全链路与 `vLLM`/`SGLang` 对照：[notes/db-optimizer-ivm-perspective.md](notes/db-optimizer-ivm-perspective.md)
- 按 Lab 1~5 系统开展编译、基准与硬件剖析：[notes/profiling-guide.md](notes/profiling-guide.md)
- 查看和回填本机实测数据与结论：[RESULTS.md](RESULTS.md)
