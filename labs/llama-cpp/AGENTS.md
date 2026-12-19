# AGENTS.md — labs/llama-cpp（Tier 3 llama.cpp 源码剖析与性能实验台）

先读根 `RULES.md` 与 `AGENTS.md`。本目录用于本地 `llama.cpp` 编译基准、异构调度与 `nsys`/`ncu` 分层性能实验。

## 定位与前置条件

- `scripts/` 提供环境检查、GGUF 探测、参数拟合与 CPU/GPU 基准调度；`notes/` 记录源码剖析，`RESULTS.md` 记录实机测量。
- **宿主要求**：完整 GPU 基准需 Linux/WSL2 + NVIDIA CUDA GPU（如 `sm_120`）与本地 `llama.cpp` 源码/GGUF 权重；离线仅做 `doctor` 与静态 lint。

## 硬性不变量

1. **权重与日志严禁入库**：GGUF 模型文件、profiling `.nsys-rep`/`.ncu-rep` 报告与运行日志全部写入被忽略的 `.local/`。
2. **不隐式下载模型或重编外部仓库**：下载权重、修改外部 `~/xwork/llama.cpp` 源码或长时间 GPU 压测均需用户显式触发。
3. **测量结论绑硬件基线**：更新 `RESULTS.md` 时必须写明 commit SHA、GPU/CPU 型号、量化格式、上下文长度与线程参数。

## 验证命令

```bash
python3 tools/lab.py doctor llama-cpp
python3 tools/lab.py lint llama-cpp
```

## 已知陷阱

- 编译 CUDA 后端时 `CMAKE_CUDA_ARCHITECTURES` 须与目标卡 Compute Capability 匹配，错配会导致静默降级或内核启动失败。
