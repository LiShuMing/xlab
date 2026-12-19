# `labs/llm/env/` — GPU / CUDA / ROCm 环境诊断与安装说明

本目录收口本地 LLM 训练与推理前的 GPU 驱动、CUDA/ROCm 工具链和 PyTorch 加速器验证脚本（不执行模型评测，无构建步骤）。

## 常用入口

| 文件 | 用途 |
| --- | --- |
| [`verify_cuda.py`](verify_cuda.py) | NVIDIA CUDA 核验：输出计算能力、PyTorch/CUDA 版本、FP32 矩阵乘与 BF16 SDPA 实算 JSON |
| [`verify_pytorch.py`](verify_pytorch.py) | PyTorch 通用环境检查 |
| [`verify_rocm_pytorch.py`](verify_rocm_pytorch.py) | AMD ROCm PyTorch 核验 |
| [`diagnose_gpu.sh`](diagnose_gpu.sh) | GPU 驱动与设备节点诊断 |
| [`WSL2_GPU_SETUP.md`](WSL2_GPU_SETUP.md) | WSL2 下 NVIDIA CUDA 透传配置手册 |
| [`ENABLE_GPU.md`](ENABLE_GPU.md) / [`ROCm_vs_CUDA.md`](ROCm_vs_CUDA.md) | ROCm 与 CUDA 配置对照笔记 |

## 快速验证（需已安装 GPU 版 PyTorch）

```bash
python3 verify_cuda.py --device 0 --require-bf16
```
