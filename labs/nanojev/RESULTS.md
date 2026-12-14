# NanoJev Apple Silicon 实机 E2E 测试与应用记录

测试日期：2026-12-12  
测试环境：Apple M4 Pro (arm64) / 24.0 GB 统一内存 / macOS 15.5 / Python 3.12.13 / PyTorch 2.15.0 (`mps: True`) / Transformers 5.27.1 / Safetensors 0.8.0  
适配仓分支：`~/xwork/NanoJev` (`feat/macos-mps-support`，基线 `45b6292`)  
官方权重：`C-Tianyu/NanoJev` (`revision="unified-games-v1"`，`best.safetensors` 2.39 GB FP32)

---

## 1. HTTP 契约、不变性与 MPS/CPU 数值对拍（`make e2e`）

全部 **6 组端到端校验 100% 通过**（运行于 `http://127.0.0.1:8765`，`device=mps`，`precision=fp32`）：

| 校验项 | 结果 | 关键实测证据 |
|---|---|---|
| 健康检查 & 静态页面 | **PASS** | `/api/health`、`/`: 8788 B、`/dev/index.html`: 7381 B、`/dev/side-by-side.html`: 5588 B、`/dev/predict-position.html`: 8199 B；路径穿越 `/../.env` → `404` |
| 重复请求确定性 | **PASS** | `max_abs_prob_delta = 0.0`（MPS 上完全可复现），`forward_passes = 1`，`autoregressive_decode_steps = 0` |
| `choice` 选项置换不变性 | **PASS** | 反转 4 候选顺序后选中项同为 `east`，逐项概率差 `max_abs_prob_delta = 0.0` |
| 传输 ID 隔离性 | **PASS** | 修改 `state.id` 与 `qid` 后概率差 `max_abs_prob_delta = 0.0` |
| 异常与安全护栏 | **PASS** | 空 `states` → `400`、未知端点 → `404`、重复 JSON 键 → `400`、跨源 `Origin` → `400`、256 候选超限 → `400` |
| **MPS vs CPU 数值对拍** | **PASS** | 三原语 argmax **100% 一致**，`max_abs_prob_diff = 1.49e-7`（FP32 机器精度量级）；同 8-path 请求 MPS **169.5 ms** vs CPU **710.6 ms**（**MPS 快 4.2x**） |

---

## 2. Apple M4 Pro MPS 批处理延迟扩展性（`prefix_sharing=False`）

| 场景 | States | Questions | Candidate Paths | HTTP 均值 (ms) | Server 均值 (ms) | 单路径均摊 (ms/path) |
|---|---:|---:|---:|---:|---:|---:|
| `1_state_1_choice_4paths` | 1 | 1 | 4 | 80.24 | 79.06 | 19.76 |
| `1_state_3_prims_8paths` | 1 | 3 | 8 | 170.78 | 169.52 | 21.19 |
| `4_states_12_prims_32paths` | 4 | 12 | 32 | 642.07 | 640.80 | 20.03 |
| `8_states_24_prims_64paths` | 8 | 24 | 64 | 1289.44 | 1288.42 | 20.13 |

> **系统观察**：由于当前原型未开启共享前缀 KV / Tree Attention（`prefix_sharing: false`），同一 `State + Question` 下的多个候选会重复编码前缀，因此延迟几乎严格按路径数线性增长（稳定在 **~20 ms/path**）。引入 Shared-Prefix KV Cache 或 Tree Attention 后，多候选批量决策仍有显著加速空间。

---

## 3. 真实闭环游戏 E2E（`make e2e-games`，直连本地 MPS HTTP 服务）

复用 NanoJev 官方 `UnifiedMazeEnv` 与 `UnifiedSnakeEnv` 模拟器及训练时的 `POLICY_QUESTION`，以贪婪策略闭环运行 8 局：

| 任务 | 局数 / 规格 | 通关率 | 实测步数 / 碰撞 | 模型调用次数 | 单步决策平均延迟 |
|---|---|---:|---|---:|---:|
| **Maze** | 6×6 `corridor` (seed 100) | **PASS** | 7 步 / 1 次碰撞 | 7 | 349.3 ms |
| **Maze** | 6×6 `tree` (seed 101) | **PASS** | 10 步 / 4 次碰撞 | 10 | 360.2 ms |
| **Maze** | 8×8 `loops` (seed 102) | **PASS** | 21 步 / 7 次碰撞 | 20 | 427.9 ms |
| **Maze** | 8×8 `random_obstacle` (seed 103) | **PASS** | 66 步 / 20 次碰撞 | 44 | 449.7 ms |
| **Maze 汇总** | **4 拓扑全覆盖** | **4/4 (100%)** | — | **81** | **424.6 ms** |
| **Snake** | 6×6 目标 2 食物 (seed 200) | **PASS** | 13 步 / 0 碰撞 | 13 | 304.5 ms |
| **Snake** | 6×6 目标 3 食物 (seed 201) | **PASS** | 9 步 / 0 碰撞 | 9 | 269.7 ms |
| **Snake** | 8×8 目标 2 食物 (seed 202) | **PASS** | 14 步 / 0 碰撞 | 14 | 309.7 ms |
| **Snake** | 8×8 目标 3 食物 (seed 203) | **PASS** | 27 步 / 0 碰撞 | 27 | 349.8 ms |
| **Snake 汇总** | **6×6 & 8×8** | **4/4 (100%)** | **0 死亡碰撞** | **63** | **320.2 ms** |

---

## 4. 本地应用验证：System-1 并行决策路由器（`make demo-router`）

`scripts/system1_router.py` 将 3 个工程场景（生产删列 PR、推理 Worker OOM 告警、README 拼写修复）打包为 **1 次前向**（3 states / 9 questions / 24 paths / **0 decode steps**，MPS 实测 **867.0 ms**）：

| 场景 | 零样本 `choice` 路由结果 | 置信度 / Margin | 零样本 `severity` (0–2) | 零样本 `escalate_gate` (`p_true`) |
|---|---|---:|---:|---:|
| 生产表 `DROP COLUMN` PR | **`schema_guard`**（命中） | 0.3278 / +0.0923 | level 2 (期望 1.318) | 0.7951 |
| 推理 Worker OOM CrashLoop | **`memory_oom_diagnose`**（命中） | 0.3125 / +0.0708 | level 1 (期望 1.003) | 0.7744 |
| README 拼写修复 | **`docs_linter`**（命中） | 0.3328 / +0.0889 | level 1 (期望 1.135) | 0.8386 |

> **校准与落地边界**：即便 `unified-games-v1` 权重只在 Maze/Snake/ViZDoom 策略上微调过，其底层 `Qwen3-0.6B` 仍让 `choice` 路由在 3/3 工程场景上全部排到 Top-1；但也可以清楚看到零样本 `choice` 分布熵仍偏高（~1.98 / 2.00 bits），且 `boolean` 门禁在无域内校准数据时偏向高 `p_true`。将其投入生产工程路由时，使用大模型教师产出域内软标签并经 NanoJev 的 SFT + Calibration 管线微调即可拉大置信度间隔。
