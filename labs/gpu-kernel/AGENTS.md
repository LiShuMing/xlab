# AGENTS.md — labs/gpu-kernel（Tier 3 单卡 Roofline 与 CUDA/Triton 算子实验）

先读根 `RULES.md` 与 `AGENTS.md`。本目录覆盖单卡 Roofline 标定、融合算子（Fused RMSNorm / Online Softmax）与 CUDA Graph 调度。

## 结构与前置条件

- `roofline/`（带宽与算力标定）、`fused_ops/`（CUDA C++ 与 Triton 融合内核）、`scheduling/`（CUDA Graph / 单卡共享）、`tools/`（报告汇总）。
- **宿主要求**：实测需要 Linux/WSL2 + NVIDIA CUDA GPU、CUDA Toolkit（`nvcc`、`compute-sanitizer`）、PyTorch CUDA 与 Triton。

## 硬性不变量

1. **正确性对拍先于性能**：任何 CUDA/Triton 内核改动必须与 FP32/FP64 参考实现数值对拍（覆盖非对齐维度、长序列与边界 batch），并通过 `make -C labs/gpu-kernel sanitize`（可用时）。
2. **严禁伪造 GPU 数据**：无 GPU 宿主只运行静态 lint（`python3 tools/lab.py lint gpu-kernel`），不得编造吞吐/TFLOPS 数值或把未执行的内核测试标为通过。
3. **产物隔离**：编译二进制落入 `fused_ops/bin/`，报告与 Triton 缓存落入 `.local/`，严禁提交。

## 验证命令

```bash
python3 tools/lab.py doctor gpu-kernel
python3 tools/lab.py lint gpu-kernel
# 仅在具备 NVIDIA GPU 的主机运行：
make -C labs/gpu-kernel test
```

## 已知陷阱

- CUDA Graph 捕获期间禁止发生动态 host-device 同步或临时内存分配变更，修改调度实验前先确认张量地址静态复用。
