# mechanisms — LLM 核心机制三组极小对拍实验（FlashAttention / RingAttention / Selective SSM）

本目录补齐 [engine/](../engine/README.md)（单机 Serving）与 [training/](../training/README.md)（RLVR 后训练）之外的 3 个核心机制微实验，全部使用极简核心实现（~30–60 行），并配齐 FP32/BF16 数值对拍单测与 Apple M4 Pro / CUDA 实测基准。

## 包含实验

| 实验 | 源码 | 核心实现与验证点 |
| --- | --- | --- |
| **B1. FlashAttention-2 Forward** | [flash_attention.py](src/llm_mechanisms/flash_attention.py) | 30 行 PyTorch 2D 分块 Online Softmax（`m_new = max(m_old, m_blk)`、`exp(m_old - m_new)` 重缩放）+ 60 行 **Metal MSL**（`torch.mps.compile_shader`）与 **Triton** Forward 内核；以 `_sdpa` 为真值 FP32 `< 1e-5` 对拍，并对比 $N=512\sim 8192$ 下的 HBM 流量与 Roofline 算术强度 |
| **B2. RingAttention & Striped Attention** | [ring_attention.py](src/llm_mechanisms/ring_attention.py) | 单机 40 行模拟 $P=4$ 张卡顺时针环传 `(K_j, V_j)` + 局部 `(O_i, m_i, l_i)` 更新；验证与全量 Causal Attention 误差 `< 1e-5`，并量化连续切分（`6.95×` 倾斜）vs Striped 交错切分（`1.01×` 均衡） |
| **C1. Selective SSM（Mamba）与大海捞针边界** | [selective_ssm.py](src/llm_mechanisms/selective_ssm.py) | ~40 行输入依赖离散化与递推 $h_t = \bar{A}_t h_{t-1} + \bar{B}_t x_t,\; y_t = C_t h_t$；对比 $L=256\sim 16384$ 下零 KV Cache（$O(1)$ 状态）vs Transformer KV（$O(L)$），并在随机 6 位验证码回忆任务上复现 $K > N$ 的秩/信息容量断崖 |

## 快速运行

在 `labs/llm-system/` 根目录执行：

```bash
# 运行全部 3 组对拍单测（自动选择 MPS / CUDA / CPU）
make test-mechanisms

# 运行完整基准（输出写入 labs/llm-system/.local/mechanisms_bench.json）
make bench-mechanisms
```

## Apple M4 Pro（MPS + Metal MSL）实测要点

- **B1 FlashAttention-2（$B=1, H=8, D=64$, Causal, BF16）**：
  - FP32 非对齐 `N=147` 对拍误差 `< 1e-5`；BF16 `N=512..8192` 误差 `≤ 9.8e-4`。
  - `N=4096` 时标准 Attention 需物化 `1,024 MB` 额外矩阵（HBM 流量 `2,064 MB`，算术强度被锁在 `7.94 FLOPs/Byte`），FlashAttention 仅需 `16 MB`（**HBM 降 `129×`**，算术强度跃升至 **`1,024 FLOPs/Byte`**）；`N=8192` 时 **HBM 降 `257×`**（`8,224 MB → 32 MB`，`2,048 FLOPs/Byte`）。
  - 同时对照标量 Metal MSL 教学内核（`N=8192` 耗时 `599.6 ms`）与 Apple 原生 `simdgroup_matrix` SDPA（`11.4 ms`），直观展示生产级 FlashAttention 的双重来源：**IO 感知分块（降显存）+ 硬件矩阵指令（拉算力）**。
- **B2 RingAttention vs Striped Attention（$P=4, N=512$, Causal）**：
  - 两者相对全量 Causal SDPA 最大误差均仅 **`5e-7 ~ 6e-7`**；
  - 连续切分下各卡有效计算对数为 `[8256, 24640, 41024, 57408]`（活跃步数 `[1, 2, 3, 4]`，**负载不均衡比 `6.953×`**）；
  - **Striped 交错切分**将各卡计算对数压平至 `[32640, 32768, 32896, 33024]`（**`1.012×`**）。
- **C1 Selective SSM vs KV Cache（$D=1024, N=16$）**：
  - **内存与延迟交叉点**：`L=16,384` 时单层 BF16 KV Cache 膨胀至 **`32,768 KB`**（为 SSM 恒定 `64 KB` 状态的 **`512×`**），单步耗时 `0.360 ms` 反超 SSM 恒定的 **`0.096 ms`（`3.75×` 更快）**；
  - **大海捞针随机 6 位验证码容量边界**：KV Cache 在 `K = 4..128` 始终保持 **`100.0%`** 精确召回；固定状态维度 $N$ 的最优秩-$N$ 线性压缩器在 $K \le N$ 时 `100.0%` 召回，一旦进入 $K = 2N$（如 $N=64, K=128$），精确召回率立刻从 **`100.0%` 断崖跌至 `0.0%`**（`digit MSE = 3.88`），直接解释了为什么固定大小状态与有损压缩无法替代完整 KV 索引、以及为什么现代长上下文架构走向 **Hybrid（SSM + 周期性全注意力）**。

## NVIDIA RTX 5070 Ti（WSL2 + CUDA 13 + Triton 3.6）实测要点

- **B1 FlashAttention-2（$B=1, H=8, D=64$, Causal, BF16）**：
  - **精度工程细节**：Triton 在 Blackwell 上默认将 FP32 `tl.dot` 降精度为 TF32（10-bit 尾数，误差 `~2.5e-3`）；[flash_attention.py](src/llm_mechanisms/flash_attention.py) 已针对 FP32 输入显式指定 `input_precision="ieee"`（16-bit 仍走 `"tf32"` Tensor Core），FP32 非对齐 `N=147` 误差 `< 1e-5`、BF16 相对 FP32 真值误差 `< 1e-2`。
  - **跨硬件算力对比**：`N=4096` 时 Standard Attention `8.05 ms` → **60 行 Triton FA2 `0.64 ms`（`12.58×` 加速）** vs PyTorch CUDA SDPA `0.40 ms`；`N=8192` 时 **Triton FA2 `1.83 ms`**（对比 M4 Pro 标量 Metal `599.6 ms` 快 **`327×`**，甚至快于 M4 Pro 原生 SDPA `11.4 ms` 达 `6.2×`），原生 CUDA SDPA 仅 **`0.99 ms`**（超 M4 Pro `11.5×`）。
- **B2 Ring vs Striped Attention（$P=4, N=512$）**：输出最大误差 `1.4e-6`，负载不均衡比同样从 `6.953×` 压平至 `1.012×`。
- **C1 Selective SSM vs KV Cache（$D=1024, N=16$）**：`L=256..4096` 时受 WSL2 Python 发核税影响，纯 PyTorch 递推 `ssm_step`（`0.44–0.61 ms`）慢于单核 SDPA（`0.25–0.28 ms`）；到 **`L=16,384`**（KV 膨胀至 SSM 状态的 `512×`），Attention 跳升至 `0.622 ms` 被 SSM 恒定 **`0.513 ms`** 反超；大海捞针容量断崖与 M4 Pro 完全一致。
