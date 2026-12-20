# 研究专题 #1：从“乱动”到“精准推到位”——Diffusion Policy 核心机理、16 组受控消融与 VLA Flow Matching 演进

> **实验环境**：Apple M4 Pro（14 核 / 24 GB 统一内存 / macOS 15.5）/ PyTorch `2.15.0` MPS / LeRobot `v0.7.2`
> **实验数据集**：`lerobot/pusht_keypoints`（206 条人类演示 / 24,208 个有效滑动窗口，2.25 MB）
> **模型配置**：官方 `DiffusionPolicy`（`4.22M` 1D-UNet，`down_dims=(64,128,256)`，`n_obs_steps=2`，`horizon=16`，`n_action_steps=8`，EMA 权重）
> **原始数据**：[topic01_train_curve_no_env_norm.json](../results/topic01_train_curve_no_env_norm.json) · [topic01_train_curve.json](../results/topic01_train_curve.json) · [topic01_ablation.json](../results/topic01_ablation.json)

---

## 一、核心研究问题与结论

本专题围绕四个核心问题展开受控实测：
1. **归一化契约如何影响条件扩散策略收敛？**
   `DiffusionConfig` 默认 `normalization_mapping` 漏配了 `ENV`，导致 16 维积木关键点以原始像素坐标 `[23.2, 518.9]` 灌入 UNet FiLM 调制层（比归一化到 `[-1, 1]` 的 `STATE` 大 250×），训练 3,000 步最高重合奖励卡死在 **`0.206`（0% 成功）**。补齐 `"ENV": NormalizationMode.MIN_MAX` 后，同等网络在 `step=7000` 将 20 种子均值推至 **`maxR=0.955`、成功率 `55% (11/20)`**，同种子 `seed=1000` 从 `0.016 FAIL` 跃升至 **`1.000 PASS`（258 步）**。
2. **不重新训练，推理端能把扩散策略加速多少倍？临界崩盘点在哪？**
   默认 `DDPM-100` 单次块推理需 **`741.8 ms`**（35% 成功）；硬砍 `DDPM-10` 会因随机项方差失配跌至 **15%**；切换为确定性 ODE 采样 **`DDIM-10`**，单次块延迟降至 **`76.1 ms`（9.7× 提速）** 且成功率反超至 **`55%`**。继续压到 **`DDIM-2`** 时，弯曲噪声路径的离散化截断误差令成功率瞬间归零（`0%`，`maxR=0.333`）。
3. **Action Chunk 为什么不是越短（全闭环）越好，也不是越长（最省算力）越好？**
   在 `DDIM-10` 下扫描 `n_action_steps ∈ {1, 2, 4, 8, 12, 15}` 呈现典型 **倒 U 型曲线**：`chunk=1` 每回合需推理 `271` 次且成功率仅 `30%`（多模态分布下每步重采样切换意图导致抖动）；`chunk=8` 达到甜点峰值 **`55%`**（仅 `32` 次推理/回合，摊薄 `9.45 ms/step`）；`chunk=12` 连续 1.2 秒开环盲推，接触旋转后无法纠偏，跌至 **`15%`**。
4. **为什么现代 VLA（`SmolVLA` / `π₀.₅` / `GR00T`）全面转向 Flow Matching？**
   对照 `$LEROBOT_DIR/src/lerobot/policies/diffusion/modeling_diffusion.py` 与 `policies/common/flow_matching.py`、`policies/smolvla/modeling_smolvla.py`，直路径速度场回归配合 System 2 VLM 单次 Prefill KV Cache 复用，是解决弯曲扩散低步数崩盘与云边异步控制（RTC）的必然演进。

---

## 二、实验一：特征归一化 A/B 对照与收敛轨迹

### 根因剖析（源码锚点）
- `$LEROBOT_DIR/src/lerobot/policies/diffusion/configuration_diffusion.py` 中默认 `normalization_mapping` 仅含 `VISUAL`（`MEAN_STD`）、`STATE`（`MIN_MAX`）、`ACTION`（`MIN_MAX`）。
- 当数据集使用 `observation.environment_state`（`FeatureType.ENV`）时，`NormalizerProcessorStep` 会将其跳过，原样输出 `[23.2, 518.9]`。
- 在 `DiffusionConditionalResidualBlock1d.forward()`（`$LEROBOT_DIR/src/lerobot/policies/diffusion/modeling_diffusion.py`）中，条件向量 `cond = cat([timesteps_embed, global_cond])` 经 `Mish -> Linear` 拆成 `scale` 与 `bias` 调制残差输出 `out = scale * out + bias`。250 倍量级差异会直接饱和 FiLM 调制通道并淹没推杆自身位置与时间步信息。

### 实测对照数据（10 固定种子 `seed 1000..1009`，`DDIM-15` 阶段评测）

| Step | Epochs | 未归一化 ENV · Loss | 未归一化 ENV · `avg_max_reward` | 修复后 · Loss | 修复后 · `avg_max_reward` | 修复后 · 成功率 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 0.5 | 0.0991 | 0.088 | 0.0839 | 0.115 | 0% (0/10) |
| 500 | 2.6 | 0.0896 | 0.091 | 0.0654 | 0.142 | 0% (0/10) |
| 1000 | 5.3 | 0.0670 | 0.139 | **0.0399** | **0.564** | 0% (0/10) |
| 2000 | 10.6 | 0.0597 | 0.221 | **0.0353** | **0.778** | 0% (0/10) |
| 3000 | 15.9 | 0.0473 | 0.206 | **0.0209** | **0.752** | 10% (1/10) |
| 5000 | 26.4 | — | — | 0.0253 | **0.941** | 10% (1/10) |
| 7000 | 37.0 | — | — | 0.0249 | **0.889** | **30% (3/10)** |

> 复现该 Bug 对照：`make lerobot-train-buggy`（传入 `--no-env-norm`）对比 `make lerobot-train`。

---

## 三、实验二：去噪调度器 × 采样步数消融（DDPM vs DDIM）

使用同一份 `step=7000` EMA 权重，**零重训**，仅替换 `noise_scheduler` 与 `num_inference_steps`（固定 `n_action_steps=8`，20 组固定种子 `seed 1000..1019`）：

| 调度器 | 推理步数 | 成功率 (20ep) | 平均 `maxR` | 平均步数 | 单 Chunk 延迟 (B=1 MPS) | 摊薄每步 | 理论上限 Hz |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DDPM | 100 | 35.0% (7/20) | 0.956 | 256.6 | 741.8 ms | 92.72 ms | 10.8 Hz |
| DDPM | 50 | 45.0% (9/20) | 0.972 | 251.2 | 371.6 ms | 46.45 ms | 21.5 Hz |
| DDPM | 20 | 35.0% (7/20) | 0.978 | 267.6 | 150.5 ms | 18.81 ms | 53.2 Hz |
| DDPM | 10 | 15.0% (3/20) | 0.954 | 282.9 | 75.7 ms | 9.47 ms | 105.6 Hz |
| DDPM | 5 | 20.0% (4/20) | 0.899 | 273.2 | 38.7 ms | 4.83 ms | 206.9 Hz |
| DDIM | 50 | 20.0% (4/20) | 0.971 | 289.0 | 371.2 ms | 46.40 ms | 21.6 Hz |
| DDIM | 20 | 35.0% (7/20) | 0.970 | 266.1 | 149.8 ms | 18.72 ms | 53.4 Hz |
| **DDIM ★** | **10** | **55.0% (11/20)** | **0.955** | **252.9** | **76.1 ms** | **9.51 ms** | **105.2 Hz** |
| DDIM | 5 | 25.0% (5/20) | 0.932 | 282.0 | 38.7 ms | 4.84 ms | 206.7 Hz |
| DDIM | 2 | **0.0% (0/20)** | **0.333** | 300.0 | 16.5 ms | 2.06 ms | 484.7 Hz |

### 机理分析
1. **线性延迟律（~7.4 ms / 去噪步）**：在 `DiffusionModel.conditional_sample()` 中，特征编码 `_prepare_global_conditioning()` 只跑一次，但 `for t in timesteps:` 必须串行跑 `N` 次完整 UNet1D 前向，在 MPS 上单步固定受限于 Kernel 调度开销（`100 步 = 741.8 ms`，`10 步 = 76.1 ms`，`5 步 = 38.7 ms`）。
2. **SDE vs ODE 跳步稳定性**：DDPM 在大步长跳步时局部高斯近似失效且逐步注入随机噪声，在 `10` 步下成功率跌至 `15%`；DDIM 移除随机噪声项，按确定性概率流 ODE 积分，在 `10` 步下既提速 **9.7×** 又消除了精细对齐时的随机抖动，成功率反超至 **55%**。
3. **`DDIM-2` 崩盘揭示弯曲路径上限**：余弦加噪表构造的扩散概率流具有显著曲率，仅用 2 步大跨度折线积分会把样本推离合法动作流形（`maxR` 由 `0.955` 断崖跌至 `0.333`）。

---

## 四、实验三：Action Chunk 执行视野消融（`n_action_steps`）

固定 `DDIM-10`（`horizon=16`, `n_obs_steps=2`，最大可执行步长 $16 - 2 + 1 = 15$），在相同 20 个种子上扫描 `n_action_steps`：

| `n_action_steps` | 成功率 (20ep) | 平均 `maxR` | 平均步数 | 推理次数/回合 | 摊薄每步 | 理论上限 Hz | 控制行为特征 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 1 | 30.0% (6/20) | 0.905 | 271.2 | 271.2 次 | 76.18 ms | 13.1 Hz | 每步重采样在多模态策略间反复横跳 + 算力暴增 8.5× |
| 2 | 30.0% (6/20) | 0.939 | 269.8 | 135.0 次 | 38.08 ms | 26.3 Hz | 仍偏高频重规划，动作连贯承诺不足 |
| 4 | 20.0% (4/20) | 0.957 | 276.7 | 69.2 次 | 18.94 ms | 52.8 Hz | 精细接触阶段频繁切换发力方向 |
| **8 ★** | **55.0% (11/20)** | **0.955** | **252.9** | **32.0 次** | **9.45 ms** | **105.9 Hz** | **最优甜点**：0.8 s 动作连贯承诺 + 及时闭环纠偏 |
| 12 | 15.0% (3/20) | 0.922 | 291.6 | 24.4 次 | 6.34 ms | 157.7 Hz | 开环 1.2 s 过长，接触旋转打滑后盲推偏航 |
| 15 | 30.0% (6/20) | 0.925 | 266.8 | 17.9 次 | 5.04 ms | 198.3 Hz | 算力最省但丧失末端微调反应速度 |

---

## 五、源码桥接：从 Diffusion Policy 到现代 VLA Flow Matching

| 比较维度 | Diffusion Policy (`policies/diffusion/modeling_diffusion.py`) | 现代 VLA Flow Matching (`policies/common/flow_matching.py` & `policies/smolvla/modeling_smolvla.py`) |
| :--- | :--- | :--- |
| **条件注入** | ResNet18 + `SpatialSoftmax`（或低维状态）拼成 1D `global_cond`，经 **FiLM** 调制 UNet1D | **System 2 VLM** 对图像 + 语言 + 状态做一次 **Prefill 产出 KV Cache** |
| **动作专家** | 1D 卷积 UNet（`DiffusionConditionalUnet1d`） | Transformer **Action Expert**（如 `gemma_300m`），每次去噪步复用前缀 KV Cache 并在步末 `layer.crop()` 复位后缀缓存 |
| **概率路径与目标** | 非线性余弦噪声表，预测噪声 $\epsilon$；流线弯曲 | 线性插值 $x_t = t\cdot\text{noise} + (1-t)\cdot a$，直接回归恒定速度场 $u_t = \text{noise} - a$（`make_flow_matching_inputs`） |
| **推理积分器** | DDPM (100 步) / DDIM (10 步)，≤2 步即崩盘 | 简洁前向欧拉积分 `x_t = x_t + dt * v_t`（`euler_integrate`），路径近似直线，5–10 步即高精度收敛 |
| **实时异步部署** | 阻塞式 `deque`（队空时停顿 76 ms） | `euler_integrate` 原生内嵌 **RTC** 前缀引导钩子，配合远程推理实现无停顿平滑拼接 |

---

## 六、实验中沉淀的 3 个工程实战坑

1. **低维状态集务必显式配 `"ENV": MIN_MAX`**：训练前应打印归一化后张量极值 `[min, max]` 做不变量自检（见 [t1_diffusion_train.py](../t1_diffusion_train.py)）。
2. **小数据集谨防 DataLoader 单线程 Parquet 瓶颈**：`lerobot-train` 直接在 `batch_size=256, num_workers=0` 下逐条读 `2.25 MB` Parquet 吞吐仅 `2.1 step/s`（95% 卡在 Python `__getitem__`）；将归一化张量常驻 MPS 显存（仅 25 MB）后速度跃升至 **`16.1 step/s`（7.5×）**。
3. **`LocalVectorEnv.render()` 依赖 RGB 观测**：LeRobot `v0.7.2` 中 `LocalVectorEnv.render()` 直接返回 `self.latest.frames()`，在纯关键点模式下录屏需直接调底层 `gym.make(..., render_mode="rgb_array")` + `write_video`（已封装在 [t1_diffusion_ablation.py](../t1_diffusion_ablation.py) `--record-videos`）。
