# LeRobot `v0.7.2` 架构全景、实机消融专题与 VLA 生产机理

本目录沉淀了针对开源项目 [LeRobot](https://github.com/huggingface/lerobot)（`$LEROBOT_DIR`，默认
`$HOME/xwork/lerobot`，当前基线 `v0.7.2`）的**整体架构剖析、VLA 生产系统全景、实机 MPS 可复现专题实验与结论沉淀**。

- 实测实验总账：[RESULTS.md](RESULTS.md)
- 专题 #1 深度报告：[topics/01-diffusion-action-chunking.md](topics/01-diffusion-action-chunking.md)
- 专题 #2 深度报告：[topics/02-diffusion-vs-flow-matching.md](topics/02-diffusion-vs-flow-matching.md)（同底座 Diffusion vs. Flow Matching 严格对照）
- 原始去敏实验快照：[topic01_ablation.json](results/topic01_ablation.json) · [topic01_train_curve.json](results/topic01_train_curve.json) · [topic02_fm_ablation.json](results/topic02_fm_ablation.json) · [topic02_fm_diagnostics.json](results/topic02_fm_diagnostics.json)
- 后续 Agent 续接台账：[../AGENTS.md](../AGENTS.md)

---

## 快速开始（复现专题 #1 & 专题 #2）

前置条件：已完成 `make -C labs/vla-lab sync-lerobot`（`$LEROBOT_DIR/.venv` 含 Python 3.12+、PyTorch MPS/CUDA、`pusht` / `aloha` / `diffusion` / `smolvla` / `remote`）。

```bash
cd labs/vla-lab

# 专题 #1：Diffusion Policy（7,000 步 EMA + 16 组消融 + 对比回放 MP4）
make lerobot-train
make lerobot-train-buggy   # 可选：复现漏配 ENV 归一化对照组（3,000 步）
make lerobot-ablation
make lerobot-videos

# 专题 #2：同底座 Flow Matching（7,000 步 EMA + Euler 消融 + 60 回合跨种子诊断 + FM-2/10 录像）
make lerobot-fm-train
make lerobot-fm-ablation
make lerobot-fm-diag
make lerobot-fm-videos
```

---

## 一、LeRobot `v0.7.2` 六层架构与四大核心抽象

虽然 `$LEROBOT_DIR/src/lerobot/` 下包含 31 个子包，但约 60% 的代码是各类具体策略（`policies/` 230 文件）与具体硬件驱动（`robots/` + `teleoperators/` 135 文件）。抓住以下 **4 根主柱 + 2 个扩展层** 即可掌握全局：

| 层次 | 关键目录（`$LEROBOT_DIR/src/lerobot/`） | 核心抽象 / 契约 | 职责定位 |
| :--- | :--- | :--- | :--- |
| **L1. CLI 与编排层** | `scripts/`（25）、`jobs/`（4）、`common/`（4） | 23 个 `lerobot-*` CLI + HF Jobs 远程提交 | 串联采数（`record`）、训练（`train`）、仿真评测（`eval`）、真机部署（`rollout`）、远程推理服务（`policy-server`）与 VLM 标注（`annotate`） |
| **L2. 算法与策略层** | `policies/`（230）、`rewards/`（26）、`rl/`（21）、`optim/`（7）、`distributed/`（5） | `PreTrainedPolicy(nn.Module, HubMixin)` + `_fsdp_wrap_modules` | 30+ 策略统一 `forward(batch)`（训练）与 `select_action / predict_action_chunk`（推理）；按需懒加载隔离重依赖；支持 FSDP2 / Accelerate、PEFT、奖励模型（SARM/ROBOMETER/TOPReward）与 HIL-SERL 强化学习 |
| **L3. 配置与变换流水线** | `configs/`（12）、`processor/`（26）、`transforms/`（3）、`lerobot_types.py` | `draccus.ChoiceRegistry` + `DataProcessorPipeline` / `ProcessorStep` | **核心解耦层**：所有 CLI 参数多态注册且可完整落盘复现；归一化、坐标转换、图像增强、设备搬运与字段映射从模型本体剥离，随 Checkpoint 一同 `save_pretrained`，保证训推一致 |
| **L4. 数据与流式存储** | `datasets/`（28）、`streaming/`（10）、`annotations/`（15） | `LeRobotDataset v3` / `LeRobotDatasetMetadata` | Episode 感知多模态格式：**Parquet 存低维状态/动作 + MP4 存视觉帧**（`torchcodec` / `pyav` 解码），以 `delta_timestamps` 切取历史观测与未来动作块；支持流式读取、LanceDB 与 VLM 子任务标注 |
| **L5. 推理、仿真与传输** | `inference/`（12）、`remote_inference/`（9）、`rollout/`（17）、`envs/`（4）、`sim/`（17）、`transport/`（9） | `PolicyRunner` + 5 种 Rollout 策略 + `make_env()` | 本地同步、**RTC（Real-Time Chunking）** 异步平滑与 **Zenoh + MsgPack** 远程 GPU 推理；统一接入 15 种仿真基准（PushT / ALOHA / Meta-World / LIBERO / RoboCasa 等） |
| **L6. 物理硬件与底层工具** | `robots/`（72）、`teleoperators/`（63）、`cameras/`（14）、`motors/`（13）、`controllers/`（5）、`utils/`（30） | `Robot` 基类（`connect / calibrate / get_observation / send_action / disconnect`） | 18+ 真机与 `sim_robot` 共享观测/动作契约；`utils/` 零内部依赖，统一管理常量与可选依赖守卫（`_foo_available` + `require_package`） |

### 依赖边界与 Checkpoint 自包含契约

一个标准 LeRobot Checkpoint 目录（`pretrained_model/`）不仅保存模型权重，还自包含完整的训推数据变换链：
- `model.safetensors` + `config.json` + `train_config.json`
- `policy_preprocessor.json` + `policy_preprocessor_step_*_normalizer_processor.safetensors`
- `policy_postprocessor.json` + `policy_postprocessor_step_*_unnormalizer_processor.safetensors`

---

## 二、E2E 评测闭环执行脉络（以 `lerobot-eval` + PushT 为例）

从 `$LEROBOT_DIR/src/lerobot/scripts/lerobot_eval.py` 切入，一次标准闭环仿真评测经过 5 个阶段：

```text
eval_main()
  ├─ 1. 搭环境 + 准入校验: make_env() -> make_env_pre_post_processors() -> validate_checkpoint()
  ├─ 2. 恢复模型与流水线:  make_policy() -> policy.eval() -> make_pre_post_processors(device_override)
  ├─ 3. 分批回合调度:      eval_policy_all() -> eval_policy() 按 batch_size 循环调 rollout(seeds=...)
  ├─ 4. 单回合闭环循环:    rollout() 每步执行:
  │       Obs -> prepare_canonical_observation -> env_pre -> preprocessor(搬设备+归一化)
  │           -> policy.select_action() [内部 deque: 队空触发预测 Chunk, 非空直接 popleft]
  │           -> postprocessor(反归一化+回CPU) -> env_post -> env.step(action) [内部高频 PD]
  │           -> render_frame() 抓高分辨率帧 + 记录 reward / is_success / done
  └─ 5. 掩码聚合与落盘:    done 掩码截断 -> 计算 sum/max_reward、成功率与 95% Wilson CI
                          -> 后台线程 write_video() 写 MP4 -> 落盘 eval_info.json & task_descriptions.json
```

> **Action Chunking 在闭环中的物理体现**：当 `n_action_steps = 8`（或 `32`）时，每回合仅在队列排空的少数步数真正执行神经网络推理，其余步数直接 `popleft()` 零前向耗时，因此日志中单步吞吐会在块边界后跃升一个数量级。

---

## 三、VLA 双系统架构与生产级参数规模

### 1. 演进三代际

1. **第一代 · 专用模仿学习（Specialist IL）**：如 `ACT`、`Diffusion`、`VQ-BeT`。轻量视觉编码器 + 1D-UNet / Transformer 直接回归动作块；单任务极稳、参数 `20M–100M`，但不具备开放语言泛化能力。
2. **第二代 · 双专家 VLA（Vision-Language-Action）**：如 `SmolVLA`、`π₀`、`π₀.₅`、`GR00T N1.7`。采用 **“System 2 预训练 VLM 大脑 + System 1 Flow Matching Action Expert 小脑”** 架构：VLM 负责多视角视觉与语言指令理解并一次性产出 KV Cache，Action Expert 复用 KV Cache 通过 5–10 步欧拉积分生成平滑连续动作块。
3. **第三代探索 · 世界-动作模型（World-Action Model）**：如 `Cosmos3`、`FLUX 3 Action`、`Praxis`、`VLA-JEPA`，联合预测未来隐状态/视频演化与动作序列。

### 2. 生产界 System 2 / System 1 / System 0 参数规模规律

受限于 **去噪步数乘法效应（5–10× 前向）× 机载显存功耗（8–24 GB）× 互联网图文与真机轨迹数据量级差**，生产界收敛到经典配比：

- **System 2（慢思考 · VLM 语义/规划）**：主流 **`2B – 7B`**（轻量端侧 `0.3B – 1B`，云端低频任务规划可上探 `7B – 70B+`）
- **System 1（快执行 · Action Expert / 底层策略）**：主流 **`80M – 500M`**（集中在 **`100M – 300M`**）
- **System 0（脊髓 · 全身控制 WBC / 关节伺服）**：**`< 10M` 轻量 RL 网络或纯 PID/导纳控制**（`200 – 1000 Hz`）

| 代表架构 / 源码位置 | System 2（慢） | System 1（快） | 典型频率与算力档位 |
| :--- | :--- | :--- | :--- |
| `SmolVLA`（`policies/smolvla/`） | `~350M`（`SmolVLM2-500M` 前 16 层） | `~100M`（`0.75×` 宽度 Action Expert） | 10–30 Hz 出块 · 单消费级 GPU / Apple Silicon (~4 GB) |
| `π₀ / π₀.₅`（`policies/pi05/`） | **`~3B`**（PaliGemma：`SigLIP + gemma_2b`） | **`~300M`**（`gemma_300m` Flow Matching） | 5–15 Hz 出块 → 20–50 Hz 执行 · RTX 4090 / A100 |
| `GR00T N1.7`（`policies/groot/`） | **`~2B+`**（Cosmos-Reason2 / Qwen3-VL） | **`~500M`**（DiT Flow Matching 头） | 10–20 Hz 出块 · Jetson Thor / L40S / 4090 |
| `Figure Helix`（显式双进程解耦） | **`~7B`**（开源 VLM） | **`~80M`**（视觉-动作 Transformer） | S2: `7–9 Hz` / S1: `200 Hz` · 机载双嵌入式 GPU |
| 纯小脑基线（`ACT` / `Diffusion`） | 无 | `4M – 100M` | 30–100 Hz · 笔记本 / M4 Pro / 边缘盒子 |

---

## 四、生产环境运转方式：三层异频控制 × 数据飞轮

### 1. 运行时三层异频（云边协同）
- **慢循环（1–5 Hz，GPU 服务器）**：边缘主机经 **Zenoh + MsgPack**（`remote_inference/server.py`）上报观测快照，`lerobot-policy-server` 推理吐出未来 0.5–1 秒的 Action Chunk。
- **中循环（20–50 Hz，工控机）**：`PolicyRunner` + **RTC（`inference/rtc.py`）** 边执行上一个 Chunk 剩余动作，边异步请求下一个 Chunk，通过前缀引导消除块拼接处的跳变与卡顿。
- **快循环（200–1000 Hz，实时固件/控制器）**：执行 PID / 导纳力控、限位保护与碰撞急停（详见本 lab 的 `scripts/mujoco_force_blackbox.py`），大模型永远不直接写底层电流。

### 2. 迭代期生产数据飞轮（对抗分布偏移）
1. **标准采数**：遥操作与仿真合成统一落盘为 `LeRobotDataset v3`。
2. **自动清洗与打标**：用 VLM 标注管线（`annotations/steerable_pipeline/`）自动切分子任务，用奖励模型（`rewards/sarm/`、`rewards/robometer/`）筛选高质轨迹。
3. **云端微调与仿真门禁**：FSDP2 / LoRA（PEFT）或 `--policy.train_expert_only=true`（冻结 3B System 2 只微调 300M System 1）快速适配新工位，上线前过 `lerobot-eval` 回归。
4. **真机灰度巡检与人在回路纠偏（DAgger / RaC）**：`lerobot-rollout` 挂载 `sentry`（持续回传）、`highlight`（环形缓冲异常抓取）与 **`dagger`**（`rollout/strategies/dagger.py`，出错前人工无缝接管纠偏并回流黄金数据），将真机成功率从 60% 推向 95%+。

---

## 五、核心源码阅读导航（从零到精通 7 文件主线）

按以下顺序精读 `$LEROBOT_DIR/src/lerobot/` 即可串起 80% 框架主干：

1. `configs/train.py` & `configs/policies.py` — `draccus` 多态配置树
2. `datasets/lerobot_dataset.py` & `datasets/dataset_metadata.py` — `delta_timestamps` 切片与 v3 格式
3. `processor/pipeline.py` & `processor/normalize_processor.py` — 训推一致的数据变换流水线
4. `policies/pretrained.py` → `policies/act/modeling_act.py` / `policies/diffusion/modeling_diffusion.py` — 策略契约与典范实现
5. `policies/common/flow_matching.py` & `policies/smolvla/modeling_smolvla.py` — 现代 VLA KV Cache + Flow Matching
6. `scripts/lerobot_train.py` & `scripts/lerobot_eval.py` — 训练与仿真评测主编排
7. `inference/policy_runner.py`、`remote_inference/server.py`、`rollout/strategies/dagger.py` — 生产级推理与人机纠偏
