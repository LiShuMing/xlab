# RESULTS — llama.cpp 本机实测基线与实验记录

## 1. 环境基线（2026-12-05 实测采集）

- **源码基线**：`llama.cpp` `master`（`f5d1c4179`，tag `b8578`）
- **构建参数**：`RelWithDebInfo`、`-DGGML_CUDA=ON`、`-DCUDAToolkit_ROOT=/usr/local/cuda`、`-DCMAKE_CUDA_ARCHITECTURES=120`（CMake 自动映射到 `120a`）、`-DGGML_NATIVE=ON`（Zen 5 AVX-512）、`GGML_CUDA_FA_ALL_QUANTS=OFF`（默认）
- **OS**：Ubuntu 24.04.4 LTS on WSL2（`6.6.87.2-microsoft-standard-WSL2`）
- **GPU**：NVIDIA GeForce RTX 5070 Ti（Blackwell，`sm_120`，16,302 MiB VRAM，15,009 MiB free，Driver 610.88 / CUDA 13.3.73）
- **CPU**：AMD Ryzen AI 9 HX 370（12 物理核 / 24 线程，Zen 5，AVX2 / AVX-512 / VNNI / BF16）
- **WSL2 RAM**：15 GiB + 4 GiB Swap

## 2. 本机可用模型盘点与实测兼容性（位置索引见 `$HOME/.MODELS`）

| 模型 | 大小 | 架构 / 规格 | `b8578` 实测兼容性 | 实测结论 / 实验定位 |
| :--- | :---: | :--- | :---: | :--- |
| `Qwen3-4B-Q4_K_M` | 2.33 GiB | `qwen3`（36 层，GQA `32/8`，40K ctx） | **完全兼容** | 主力基准模型；40K 全上下文仅需 `8,437 MiB` 显存（余量 `6,571 MiB`） |
| `Qwen3.8-27B-Q4_K_M`（+ `mmproj` 889 MiB） | 15.66 GiB | `qwen35`（65 层，`nextn_predict_layers=1`，262K ctx） | **加载报错** | `b8578`（2026-03）报 `missing tensor 'blk.64.ssm_conv1d.weight'`：模型第 65 层（`blk.64`）为新版 MTP 层，需升级新版 `llama.cpp` 后再测 |
| `BAAI/bge-small-zh-v1.5`（HF 缓存） | 93 MiB | Safetensors（BERT Embedding） | 暂未转换 | `convert_hf_to_gguf.py` 对该中文 WordPiece pre-tokenizer 报未实现 |

---

## 3. Lab 1：端到端基准吞吐（`Qwen3-4B-Q4_K_M`，`2.32 GiB` / `4.02 B`）

### 3.1 GPU：FlashAttention、批大小与上下文深度（RTX 5070 Ti，`-ngl 99`，`-r 3`）

| `n_batch` | FlashAttn (`-fa`) | `pp512` (t/s) | `pp2048` (t/s) | `tg128` (t/s) | `pp512 @ d4096` (t/s) | `pp2048 @ d4096` (t/s) | `tg128 @ d4096` (t/s) |
| ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 512 | `0`（关） | 6,573.18 | 5,747.19 | 142.98 | 2,539.52 | 3,193.61 | 124.81 |
| 512 | `1`（开） | **9,125.36** | **8,992.05** | **159.41** | **7,216.60** | **7,137.62** | **139.12** |
| 2048 | `0`（关） | 7,890.94 | 6,034.83 | 147.83 | 2,433.41 | 3,050.02 | 121.48 |
| 2048 | `1`（开） | **9,048.60** | **9,076.55** | **161.46** | **7,308.71** | **7,321.52** | 92.80 ± 80.41* |

*\*注：`n_batch=2048, d4096` 的 3 次重复中存在一次 WSL2 调度抖动导致标准差偏大；稳态下 `tg128 @ d4096` 约 `139~143 t/s`（见下表）。*

**核心结论**：
- **FlashAttention 收益在长上下文 Prefill 极显著**：`pp2048 @ d4096` 从 `3,050 t/s` 跃升至 **`7,322 t/s`（2.40×）**，`pp2048 @ d0` 亦提升 **+50.4%**（`6,035 → 9,077 t/s`），Decode `tg128` 提升 **+9%~11%**。
- **有效显存带宽推算**：稳态最优 Decode `tg128 = 170.08 t/s`（见 Lab 3，`-r 5`），按 `2.497 GB` 权重体积估算有效权重带宽 **`≈ 424.7 GB/s`**（约为 RTX 5070 Ti 896 GB/s 理论 GDDR7 带宽的 47%；对 4B 小模型而言，每层微核开销与 WSL2 提交延迟占比不可忽视）。

### 3.2 GPU：KV Cache 量化对照与“非对称回退陷阱”（`-ngl 99 -fa 1 -r 3`）

| `type_k` | `type_v` | `pp512 @ d4096` | `tg128 @ d4096` | `pp512 @ d8192` | `tg128 @ d8192` | 机制分析 |
| :---: | :---: | ---: | ---: | ---: | ---: | :--- |
| `f16` | `f16` | 6,326.76 | **143.11** | **5,932.88** | 123.51 | 默认全 CUDA FlashAttention 基线 |
| `q8_0` | `q8_0` | **6,701.70** | 135.55 | 5,440.60 | **125.11** | 对称 `q8_0` 原生走 CUDA FA；KV 显存减半，且在 `d8192` 下 Decode 略反超 `f16` |
| `f16` | `q8_0` | **13.60** | **4.70** | **5.62** | **2.51** | **陷阱实证**：默认 `GGML_CUDA_FA_ALL_QUANTS=OFF` 未编译非对称核，静默回退 CPU（暴跌 **49×~1,055×**） |
| `q8_0` | `f16` | **26.31** | **6.16** | *(中止)* | *(中止)* | 同上，非对称组合回退 CPU |

> **工程守卫**：使用非对称 KV Cache 量化前必须开启 `-DGGML_CUDA_FA_ALL_QUANTS=ON` 重新编译；默认构建下应坚持对称组合（`f16/f16` 或 `q8_0/q8_0`）。

### 3.3 CPU（Zen 5 AVX-512）：线程扩展性与超订断崖

**A. 真纯 CPU（`-dev none`，完全禁用 CUDA op-offload，`-p 64 -n 16 -r 1`）**：

| 线程数 `-t` | `pp64` (t/s) | 相对 `t=1` | `tg16` (t/s) | 相对 `t=1` | 推算内存带宽 (GB/s) | 说明 |
| ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 1 | 6.37 | 1.00× | 3.49 | 1.00× | 8.7 | 单核 AVX-512 基线 |
| 4 | 23.33 | 3.66× | 9.96 | 2.85× | 24.9 | 近线性扩展 |
| 8 | 40.83 | 6.41× | 14.30 | 4.10× | 35.7 | 接近系统内存带宽上限 |
| **12（物理核）** | **55.24** | **8.67×** | **16.64** | **4.77×** | **41.5** | **甜点峰值**（等于 12 物理核数） |
| 24（全 SMT） | 21.59 | 3.39× | **1.47** | **0.42×** | 3.7 | **严重超订断崖（-91%）**：SMT 与同步自旋竞争 |

**B. 对比 `-ngl 0`（未传 `-dev none`，触发 `op_offload`）**：`-ngl 0` 在 `-t 1..24` 下 `pp128` 始终保持 **`220~242 t/s`**（说明大批量 Prefill 算子仍被动态 offload 到 CUDA），但 Decode 最高仅 `11.55 t/s`（`-t 12`，低于纯 CPU `-dev none` 的 `16.64 t/s`），且 `-t 24` 同样暴跌至 `1.49 t/s`。因此做纯 CPU 基准必须显式传 `-dev none`。

---

## 4. Lab 2：显存拆解与部分 Offload 对照（`llama-cli`，`-c 4096`，`-fa on`）

| 配置 | CUDA0 (`total = free + (self = model + ctx + compute) + unaccounted`) | Host (`self = model + ctx + compute`) | 短生成速率 |
| :--- | :--- | :--- | ---: |
| `-ngl 99`（全 GPU） | `16302 = 11727 + (3253 = 2375 + 576 + 301) + 1321` MiB | `322 = 304 + 0 + 18` MiB | `100.4 t/s`（8 tok 含首 token 预热） |
| `-ngl 20`（半卸载） | `16302 = 12973 + (2006 = 1401 + 304 + 301) + 1322` MiB | `1569 = 1279 + 272 + 18` MiB | `27.8 t/s` |

- `llama_gallocr` 静态复用效果显著：36 层模型的 `compute` 临时激活缓冲仅需 **`301 MiB`**。
- 部分卸载（`-ngl 20`）时，权重与对应层 KV Cache（`272 MiB`）同步留在 Host，每生成一个 token 都要跨 PCIe + 走 16 层 CPU 计算，生成速度直接降至全 GPU 的 ~1/4~1/6。

---

## 5. Lab 3：CUDA Graphs 与算子融合消融实验（`-ngl 99 -fa 1 -r 5`）

| 实验配置 | `pp512` (t/s) | `pp2048` (t/s) | `tg128` (t/s) | `tg128` 相对基线 |
| :--- | ---: | ---: | ---: | ---: |
| **Baseline**（CUDA Graphs=ON, Fusion=ON） | 9,218.44 ± 1,877 | **9,216.88 ± 120** | **170.08 ± 1.47** | **1.00×** |
| `GGML_CUDA_DISABLE_GRAPHS=1`（关 Graphs） | 7,560.79 ± 4,227 | 9,297.29 ± 134 | **64.72 ± 0.38** | **0.38×（暴跌 62%）** |
| `GGML_CUDA_DISABLE_FUSION=1`（关 Fusion） | 8,910.12 ± 1,912 | 8,822.60 ± 179 | 164.98 ± 3.64 | 0.97×（-3.0%） |

**核心结论**：
- **CUDA Graphs 是 WSL2 下 Decode 性能的绝对关键（2.63× 加速）**：Prefill（`pp2048`）由少量大核主导，关闭 Graph 几乎无影响；但 Decode 每 token 需发射数百个微秒级 Kernel，在 WSL2（WDDM/DXG 半虚拟化提交路径）下逐核发射延迟极高，关闭 Graph 直接造成 **-62%** 的吞吐崩塌。

---

## 6. Lab 5：硬件级 Profiling（`nsys` 实证 + `ncu` 权限验证）

### 6.1 `nsys` 开关 CUDA Graphs 对照（同一负载：`pp512` + `tg32`，`-r 1`）

报告文件：`.local/nsys/qwen3_4b_no_graph.nsys-rep` 与 `.local/nsys/qwen3_4b_with_graph.nsys-rep`。

| 维度 | `GGML_CUDA_DISABLE_GRAPHS=1` | 开启 CUDA Graphs（默认） | 变化与根因 |
| :--- | ---: | ---: | :--- |
| `cudaLaunchKernel` 次数 | **27,553** | **3,900** | **-85.8%**（仅剩 Prefill 与捕获期） |
| `cudaLaunchKernel` CPU 总耗时 | **455.4 ms**（均 `16.5 µs`/次） | **102.6 ms** | **-77.5%** |
| `cudaGraphLaunch` | 0 | **33 次 / 31.2 ms**（中位 `0.73 ms`/图） | 单次 Graph Replay 替代 ~700+ 次逐核 launch |
| 全部 GPU Kernel 执行总时间 | **229.6 ms** | **226.1 ms** | **几乎不变**（证明 2.63× 收益几乎 100% 来自消除 CPU-GPU 发射气泡） |
| 探针下 `tg32` | `57.86 t/s` | **`141.99 t/s`** | **2.45×** |

### 6.2 `nsys` Top GPU Kernels 耗时拆解（`pp512` + `tg32` 合计 ~226 ms）

| Kernel 族 | 占比 | 调用次数 | 单次中位耗时 | 角色说明 |
| :--- | ---: | ---: | ---: | :--- |
| `mul_mat_vec_q`（`Q4_K` / `Q6_K`，Decode） | **52.4%** | 7,167 | `3.1~28.2 µs` | Decode 主热点（片上反量化 + 向量矩阵乘，Memory-Bound） |
| `mul_mat_q`（`Q4_K` / `Q6_K`，Prefill） | **27.5%** | 498 | `41.5~91.6 µs` | Prefill 主热点（MMQ Tensor Core 量化 GEMM，Compute-Bound） |
| `rms_norm_f32`（`1024` / `256`） | **6.1%** | 5,075 | `1.1~2.6 µs` | 层归一化 + Qwen3 QK-Norm（小核高频） |
| `flash_attn_ext_f16` + `flash_attn_ext_vec` | **4.0%** | 1,260 | `64.6 µs` / `3.5 µs` | Prefill / Decode 注意力（短上下文占比极低） |
| `quantize_q8_1` | **2.1%** | 7,167 | **`0.66 µs`** | 激活在线量化为 `Q8_1`；关闭 Graph 时启动开销（`9.7 µs`）是执行时间的 **14×** |
| `rope_neox` + `unary_gated_op(silu)` + 其余 | **7.9%** | — | `0.7~52 µs` | 位置编码、SwiGLU、Stream-K fixup 与 KV 写入 |

### 6.3 `ncu` 硬件计数器权限状态

- 实测执行 `ncu --set roofline` 报错：`ERR_NVGPUCTRPERM`（当前 Windows 宿主机未放开非管理员 GPU Performance Counters 权限）。
- 解锁步骤：在 Windows 侧 **NVIDIA 控制面板 → Developer → Manage GPU Performance Counters** 勾选 *"Allow access to the GPU performance counters to all users"*，随后执行 `make profile-ncu MODEL=...` 即可采集 `mul_mat_vec_q` 的 Roofline 与 Warp Stall 数据。

### 6.4 2026-12-20 复测补记（`b8578 / f5d1c4179`，CUDA 13.3 + `sm_120a`，WSL RAM 9.7 GiB）

- **编译与端到端**：`-j 4` 稳定编齐 `llama-bench` / `llama-cli` / `llama-fit-params` / `llama-server` / `test-backend-ops`（10 GB WSL 内存下零 OOM）；`llama-cli -c 4096 -ngl 99 -fa on` 实测生成 `157.7 t/s`，显存拆解 `3,253 MiB`（`model 2,375 + ctx 576 + compute 301`）。
- **Lab 1 / Lab 3 复测**：`pp512 (fa=1)` **`9,846.0 t/s`**、`pp2048 @ d4096` FA 提速 **`2.28×`**（`3,390 → 7,722 t/s`）、`tg128 @ d4096 = 146.64 t/s`；Lab 3 消融（`-r 5`）Baseline **`174.19 ± 2.22 t/s`**（有效权重带宽 ≈ **`435 GB/s`**）vs `GGML_CUDA_DISABLE_GRAPHS=1` `61.12 ± 1.67 t/s`（CUDA Graphs **`2.85×`**）。
- **Lab 5 离线 `nsys`（`pp512 + tg64`）与避坑**：本机带 `--trace=osrt` 时 `nsys` 导出阶段会卡在线符号下载；改为 `DEBUGINFOD_URLS="" nsys profile --trace=cuda --force-overwrite=true ...` 可快速离线导出 `.local/nsys/llama_{no,with}_graph.nsys-rep`，实证 `cudaLaunchKernel` 由 **`51,969 → 3,900`（`-92.5%`）**、CPU 发核总耗时 `755.3 → 209.2 ms`，探针下 `tg64` 由 `58.22 → 150.14 t/s`（**`2.58×`**）。
- **Lab 4 单算子微基准**：`test-backend-ops perf -o MUL_MAT -b CUDA0` 实测 `f16/bf16` GEMV `4096×1×14336` 耗时 `142 µs`（**`826 GFLOPS`**，对应 GDDR7 有效带宽约 `92%`）。

---

## 7. 证据边界

1. 以上 GPU 实测均基于 **WSL2 + 单卡 RTX 5070 Ti（16 GiB，`sm_120`）**，其中 CUDA Graphs 带来的 **2.63×** 收益叠加了 WSL2 WDDM/DXG 逐核提交延迟的放大效应（原生 Linux 下同样显著但放大倍数通常低于 WSL2）。
2. `Qwen3-4B-Q4_K_M` 为 4B Dense GQA 模型；更大规模模型（14B~32B）单步 Kernel 变长后，Decode 带宽利用率会进一步逼近 GDDR7 理论峰值，而 Launch Overhead 占比会相对下降。
