# vla-lab 实测实验结果台账

本文件按专题汇总 `labs/vla-lab` 在真实硬件上的受控实验数据、复现入口与核心工程结论；每项数据均对应 `results/*.json` 中的原始结构化快照。

---

## 专题 #1：Diffusion Policy 收敛机理、ENV 归一化对照与 16 组消融实测

- **测试日期**：2026-12-19
- **测试平台**：Apple M4 Pro（14 核 / 24 GB 统一内存 / macOS 15.5）/ Python `3.12.13` / PyTorch `2.15.0`（`mps: True`）/ LeRobot `0.7.2`
- **基准任务与模型**：`PushT-v0`（`lerobot/pusht_keypoints`，206 条演示 / 24,208 窗口），官方 `DiffusionPolicy`（`4.22M` 1D-UNet，`down_dims=(64,128,256)`，`n_obs_steps=2`，`horizon=16`，`n_action_steps=8`，EMA 权重）
- **深度分析报告**：[topics/01-diffusion-action-chunking.md](topics/01-diffusion-action-chunking.md)
- **原始数据快照**：[results/topic01_train_curve_no_env_norm.json](results/topic01_train_curve_no_env_norm.json)、[results/topic01_train_curve.json](results/topic01_train_curve.json)、[results/topic01_ablation.json](results/topic01_ablation.json)

### 1.1 E2E 闭环冒烟 vs 全量收敛对照（同随机种子 `seed=1000 / 1001`）

| 实验臂 | 数据与步数 | `seed=1000` maxR / sumR / 结果 | `seed=1001` maxR / sumR / 结果 |
| :--- | :--- | :--- | :--- |
| 最小闭环冒烟（图像 `lerobot/pusht`） | 2 ep · 10 steps（MPS 37 ms/step） | `0.0162` / `0.08` / FAIL（50 步） | `0.0000` / `0.00` / FAIL（50 步） |
| **收敛模型（关键点 `pusht_keypoints`）** | 206 ep · 7,000 steps + EMA（`DDIM-10`） | **`1.0000` / `114.64` / PASS（258 步）** | **`0.9904` / `141.43` / NEAR（94.1% 重合）** |

### 1.2 特征归一化 A/B 踩坑对照（10 固定种子 `seed 1000..1009`，`DDIM-15`）

`DiffusionConfig` 默认 `normalization_mapping` 未包含 `ENV`，导致 16 维积木关键点以原始像素尺度 `[23.2, 518.9]` 灌入 UNet FiLM 调制层（比 `[-1, 1]` 归一化后的 `STATE` 大 250×）：

| Step | Epochs | 未归一化 `ENV` · Loss | 未归一化 `ENV` · `maxR` | 补齐 `ENV: MIN_MAX` · Loss | 补齐 `ENV: MIN_MAX` · `maxR` | 补齐后成功率 (10ep) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 0.5 | 0.0991 | 0.088 | 0.0839 | 0.115 | 0% |
| 500 | 2.6 | 0.0896 | 0.091 | 0.0654 | 0.142 | 0% |
| 1000 | 5.3 | 0.0670 | 0.139 | **0.0399** | **0.564** | 0% |
| 2000 | 10.6 | 0.0597 | 0.221 | **0.0353** | **0.778** | 0% |
| 3000 | 15.9 | 0.0473 | 0.206 | **0.0209** | **0.752** | 10% (1/10) |
| 5000 | 26.4 | — | — | 0.0253 | **0.941** | 10% (1/10) |
| 7000 | 37.0 | — | — | 0.0249 | **0.889** *(20ep DDIM-10: 0.955)* | **30% (3/10)** *(20ep DDIM-10: 55%)* |

### 1.3 去噪调度器 × 步数帕累托消融（`step=7000` EMA，零重训，20 固定种子 `seed 1000..1019`，`chunk=8`）

| 调度器 | 步数 | 成功率 (20ep) | 平均 `maxR` | 平均回合步数 | 单 Chunk 延迟 (B=1 MPS) | 摊薄每步 | 理论上限 Hz |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DDPM | 100 | 35.0% (7/20) | 0.956 | 256.6 | 741.8 ms | 92.72 ms | 10.8 Hz |
| DDPM | 50 | 45.0% (9/20) | 0.972 | 251.2 | 371.6 ms | 46.45 ms | 21.5 Hz |
| DDPM | 20 | 35.0% (7/20) | 0.978 | 267.6 | 150.5 ms | 18.81 ms | 53.2 Hz |
| DDPM | 10 | **15.0% (3/20)** | 0.954 | 282.9 | 75.7 ms | 9.47 ms | 105.6 Hz |
| DDPM | 5 | 20.0% (4/20) | 0.899 | 273.2 | 38.7 ms | 4.83 ms | 206.9 Hz |
| DDIM | 50 | 20.0% (4/20) | 0.971 | 289.0 | 371.2 ms | 46.40 ms | 21.6 Hz |
| DDIM | 20 | 35.0% (7/20) | 0.970 | 266.1 | 149.8 ms | 18.72 ms | 53.4 Hz |
| **DDIM ★** | **10** | **55.0% (11/20)** | **0.955** | **252.9** | **76.1 ms** | **9.51 ms** | **105.2 Hz** |
| DDIM | 5 | 25.0% (5/20) | 0.932 | 282.0 | 38.7 ms | 4.84 ms | 206.7 Hz |
| DDIM | 2 | **0.0% (0/20)** | **0.333** | 300.0 | 16.5 ms | 2.06 ms | 484.7 Hz |

> **关键洞察**：确定性 ODE 采样 `DDIM-10` 相对默认 `DDPM-100` 提速 **9.7×** 且成功率反超（`35% → 55%`），但 `DDIM-2` 瞬间崩盘至 `0%`，直接印证弯曲扩散路径在超低步数下截断误差爆炸——这正是现代 VLA 全面改用**直路径 Flow Matching**（`euler_integrate`）的根本原因。

### 1.4 Action Chunk 执行视野（`n_action_steps`）倒 U 型消融（`DDIM-10`，20 固定种子）

| `n_action_steps` | 成功率 (20ep) | 平均 `maxR` | 平均步数 | 推理次数/回合 | 摊薄每步 | 理论上限 Hz |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 30.0% (6/20) | 0.905 | 271.2 | **271.2 次** | 76.18 ms | 13.1 Hz |
| 2 | 30.0% (6/20) | 0.939 | 269.8 | 135.0 次 | 38.08 ms | 26.3 Hz |
| 4 | 20.0% (4/20) | 0.957 | 276.7 | 69.2 次 | 18.94 ms | 52.8 Hz |
| **8 ★** | **55.0% (11/20)** | **0.955** | **252.9** | **32.0 次** | **9.45 ms** | **105.9 Hz** |
| 12 | **15.0% (3/20)** | 0.922 | 291.6 | 24.4 次 | 6.34 ms | 157.7 Hz |
| 15 | 30.0% (6/20) | 0.925 | 266.8 | 17.9 次 | 5.04 ms | 198.3 Hz |

> **关键洞察**：`chunk=1` 每步重采样会在多峰人类轨迹间来回切意图且算力暴涨 8.5×；`chunk=12` 连续 1.2 秒盲推来不及应对碰撞滑移；`chunk=8`（0.8 秒连贯承诺 + 及时闭环纠偏）达到倒 U 曲线最优甜点。

### 1.5 复现命令

```bash
cd labs/vla-lab
make lerobot-train      # 在 MPS 上完成 7,000 步 PushT Keypoints EMA 训练 (-> .local/topic01/)
make lerobot-ablation   # 在 20 组固定种子上复现全部 16 组消融矩阵 (-> .local/topic01/ablation.json)
make lerobot-videos     # 导出 seed 1000..1005 对比回放 MP4 (-> .local/topic01/videos/)
```

---

## 专题 #2：同底座 Diffusion vs. Flow Matching 严格受控对照实验

- **测试日期**：2026-12-23
- **测试平台**：与专题 #1 完全一致（Apple M4 Pro / 24 GB / PyTorch `2.15.0` MPS / LeRobot `0.7.2`）
- **控制变量**：完全相同的 `4,217,218` 参数 1D-UNet 底座、`lerobot/pusht_keypoints`（24,208 窗口 + `ENV: MIN_MAX`）、7,000 steps Cosine LR + EMA `0.995`；**仅替换**损失函数与采样器为 LeRobot 官方 `flow_matching` 原语（`NOISE_AT_ONE` + `Beta(1.5, 1.0)` + `time * 100.0` + `euler_integrate`）
- **深度分析报告**：[topics/02-diffusion-vs-flow-matching.md](topics/02-diffusion-vs-flow-matching.md)
- **原始数据快照**：[results/topic02_fm_train_curve.json](results/topic02_fm_train_curve.json)、[results/topic02_fm_ablation.json](results/topic02_fm_ablation.json)、[results/topic02_fm_diagnostics.json](results/topic02_fm_diagnostics.json)

### 2.1 低步数跨随机种子大考（`3 RNG × 20 PushT 种子 = 60 回合`，`chunk=8`）

| 步数 `N` | 单 Chunk 延迟 (`B=1` MPS) | 理论上限 Hz | DDIM (60ep 均值 `succ` / `maxR`) | **EulerFM (60ep 均值 `succ` / `maxR`)** | Flow Matching 净收益 |
| ---: | ---: | ---: | ---: | ---: | :--- |
| **`1`** | **8.5 ms** | **944 Hz** | `0.0%` / `0.107`（完全失效） | **`26.7%` / `0.921`** | **`+26.7%` / `+0.814`（1 步打平 DDIM-5）** |
| **`2`** | **17.0 ms** | **470 Hz** | `5.0%` / `0.360`（断崖崩盘） | **`20.0%` / `0.905`** *(单种子最高 50%)* | **`+15.0%` / `+0.545`（成功率 4×）** |
| **`3`** | **25.3 ms** | **316 Hz** | `11.7%` / `0.809` | **`20.0%` / `0.869`** | **`+8.3%` / `+0.060`** |
| **`5`** | **41.6 ms** | **192 Hz** | `28.3%` / `0.915` | **`36.7%` / `0.935`** | **`+8.4%` / `+0.020`** |
| **`10` ★** | **82.4 ms** | **97 Hz** | `46.7%` / `0.963` `[35–55%]` | **`48.3%` / `0.952`** `[45–55%]` | **`+1.6%` 且跨种子更稳** |

### 2.2 关键机理补充实测

- **训练收敛提速**：Flow Matching 在 `step=2000` 即达到 `20% / maxR=0.959`（Diffusion 同步为 `0% / maxR=0.778`），提前 **1,000 步（5.3 epochs）** 破零；`step=7000` 在线 10 种子探针达 `40% / 0.917`（Diffusion 为 `30% / 0.889`）。
- **Action Chunk 倒 U 规律复现**：`FM-10` 下 `chunk = 1 / 2 / 4 / 8 / 12 / 15` 对应成功率 **`15% / 25% / 25% / 55% ★ / 30% / 15%`**（`chunk=8` 时 `maxR=0.975`），与 `DDIM-10` 峰值完全重合。
- **高斯先验不可替代性（`x₁ = 0` 诊断）**：将初始噪声强行置零（`x₁ = 0`）后，`FM-5` 与 `FM-10` 成功率从 `36.7% / 48.3%` **暴跌至 `5.0% / 15.0%`**，实证高维球壳先验 $\mathcal{N}(0, I)$ 对多模态对称破缺与流形内积分不可或缺。

### 2.3 复现命令

```bash
cd labs/vla-lab
make lerobot-fm-train     # 同底座 7,000 步 Flow Matching EMA 训练 (-> .local/topic02_fm/)
make lerobot-fm-ablation  # 20 种子 Euler 步数 + Action Chunk 视野消融与横向对比
make lerobot-fm-diag      # 60 回合跨 RNG 稳定性 + 噪声发散度 + x1=0 诊断
make lerobot-fm-videos    # 导出 FM-2 & FM-10 (seed 1000..1005) 对比回放 MP4
```
