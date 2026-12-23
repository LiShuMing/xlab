# vla-lab — 模块规范与多 Agent 双线交接台账（OpenVLA × LeRobot）

在修改本目录前，先完整阅读仓库根目录的 [AGENTS.md](../../AGENTS.md) 与 [RULES.md](../../RULES.md)。本文件是 `labs/vla-lab` 的**唯一模块级指令与多 Agent 续接入口**，统一承接 **`openvla-study/`** 与 **`lerobot-study/`** 两条源码研究与实验主线。

---

## 1. 模块强约束与环境护栏

- **自包含与隔离**：保持本实验台独立，禁止跨主题相对导入兄弟语言目录或其他未声明 lab（由 `tools/test_lab_isolation.py` 守护）。
- **复用外部源码与虚拟环境**：外部仓库通过环境变量 `LEROBOT_DIR`（默认 `$HOME/xwork/lerobot`）与 `OPENVLA_DIR`（默认 `$HOME/xwork/openvla`）定位，分别复用各自隔离的 `.venv`（LeRobot Python 3.12+；OpenVLA 轻量 Python 3.10），禁止把两仓或其 `.venv` 复制进 `xlab`。
- **路径可移植性**：跟踪文件（文档、脚本、JSON 基准快照）中禁止写死宿主机绝对用户路径，均使用相对路径、`$LEROBOT_DIR` / `$OPENVLA_DIR` 或环境变量。
- **运行产物统一落 `.local/`**：模型 Checkpoint、回放 MP4、日志与中间摘要统一写入 `.local/`（已被 `.gitignore` 忽略）；仅将轻量、去敏、可审计的文本实验快照（如 `lerobot-study/results/*.json`）与专题文档纳入版本控制。
- **保护既有 `.venv`**：不要在 `$LEROBOT_DIR` 下执行不带既有 extras 的裸 `uv sync`（会卸载已装好的 `aloha`/`pusht`/`metaworld`/`smolvla`/`pi`/`diffusion`/`remote`）；统一通过 `make sync-lerobot`、`make sync-openvla` 或 `uv run --with <pkg>` 操作。

### 已知平台与框架边界（避免后续 Agent 重复踩坑）

- **OpenVLA 侧**：
  1. `prismatic/__init__.py` 会级联导入 `rlds -> dlimp -> tensorflow`，轻量环境通过 `openvla-study/_common.py` 的 `stub_rlds_if_missing()` 无侵入绕开，无需安装 TensorFlow / `flash-attn`。
  2. 原生 Prismatic 轨（`prismatic/models/vlas/openvla.py`）与 HF 轨（`prismatic/extern/hf/modeling_prismatic.py`）并存；HF 轨解码前须扣回 `pad_to_multiple_of`（`32064 -> 32000`），推理时须在 `"Out:"` 后补特殊空 Token `29871`。
  3. 24 GB Apple Silicon 上不直接跑 `train.py` (FSDP) / `finetune.py` (7B LoRA)，机制验证统一用离线微型结构 + 静态源码解析。
- **LeRobot 侧**：
  1. macOS 上 `objc[...]: Class AVFFrameReceiver / SDL_* is implemented in both ...` 是 `opencv`、`av`、`pygame` 与 Homebrew `ffmpeg` 的动态库重名提示，非致命错误；日志汇总可过滤 `^objc\[`。
  2. `DiffusionConfig` 默认 `normalization_mapping` 仅含 `VISUAL / STATE / ACTION`，使用低维状态集（如 `lerobot/pusht_keypoints`）时**必须显式追加 `"ENV": NormalizationMode.MIN_MAX`**，否则原始 `[23, 519]` 坐标会以 250× 量级淹没 UNet FiLM 调制层。
  3. LeRobot `v0.7.2` 中 `make_env()` 返回的 `LocalVectorEnv` 带 `canonical_observations=True`，需用 `prepare_canonical_observation`；且其 `render()` 直接读取 RGB 观测，纯关键点模式录屏需调底层 `gym.make(..., render_mode="rgb_array")` + `write_video`（已封装在 `lerobot-study/t1_diffusion_ablation.py --record-videos`）。
  4. 对几十 MB 以内的 Parquet 状态集，`LeRobotDataset.__getitem__` 单线程逐条索引易占满 95% CPU（`~2 step/s`），快速实验可预加载归一化张量到目标设备（MPS/CUDA），同时沿用官方 `Policy`、`Pre/PostProcessor` 与 `save_pretrained` 契约落盘。
  5. 无 `HF_TOKEN` 时超过 1 GB 的官方权重（如 `lerobot/diffusion_pusht`）易限速或 Xet 分片停滞；优先复用小数据集本地快训或已缓存权重。
  6. `LeRobotDatasetMetadata(repo_id)` 在未传 `root` 时即使本地 `HF_LEROBOT_HUB_CACHE` 已有完整快照，仍会先发网络请求探测 Hub 版本；离线/弱网环境须像 `resolve_cached_dataset_root()` 一样显式传入 `HF_LEROBOT_HUB_CACHE/datasets--*/snapshots/*` 路径。
  7. PyTorch MPS 尚未实现 `_sample_dirichlet`，采样 Flow Matching `Beta(1.5, 1.0)` 时间步时须复用官方 `sample_time_beta`（CPU 采样后迁移 MPS）；且将 `t ∈ [0, 1]` 灌入 `DiffusionSinusoidalPosEmb` 时必须乘以 `100.0` 对齐原生频带。

---

## 2. 双线研究与实验交接台账

### 2.1 OpenVLA 主线（`openvla-study/`，架构与 6 专题离线实验集）

入口：[openvla-study/README.md](openvla-study/README.md) · 一键回归：`make openvla-flow && make openvla-study`

| 专题 | 脚本 | 核心关注点 | 当前状态 |
| :---: | :--- | :--- | :---: |
| **全景** | `openvla-study/debug_openvla_flow.py` | 串联 `ActionTokenizer` → `PurePromptBuilder` + `-100` Mask → `forward` 张量流 → `predict_action` | **已完成** |
| **专题 1** | `openvla-study/t1_action_tokenizer.py` | 256-bin 边界数学、`[q01, q99]` vs `[min, max]`、`29871` 空 Token | **已精讲并沉淀结论** |
| **专题 2** | `openvla-study/t2_vision_and_forward.py` | DINOv2+SigLIP 双视觉融合、`LayerScale` 补丁、Projector、5 Stage 冻结 | 脚本就绪，**待精讲沉淀** |
| **专题 3** | `openvla-study/t3_rlds_oxe_pipeline.py` | OXE Magic Soup++ 混合权重、多本体 `configs.py`、`RLDSBatchTransform` | 脚本就绪，**待精讲沉淀** |
| **专题 4** | `openvla-study/t4_fsdp_training_strategy.py` | `VLARegistry` 矩阵、FSDP Auto-Wrap、梯度累积与调度 | 脚本就绪，**待精讲沉淀** |
| **专题 5** | `openvla-study/t5_lora_deploy_eval.py` | PEFT LoRA (`all-linear`) 与 `merge_and_unload`、`json_numpy`、LIBERO 陷阱 | 脚本就绪，**待精讲沉淀** |
| **专题 6** | `openvla-study/t6_architecture_evolution.py` | OpenVLA 自回归 vs OFT 并行 Chunk（实测 23.7× 提速）& FAST DCT 压缩（3.7×） | 脚本就绪，**待精讲沉淀** |

### 2.2 LeRobot 主线（`lerobot-study/`，实机 MPS 训练与消融实验集）

入口：[lerobot-study/README.md](lerobot-study/README.md) · 实测总账：[lerobot-study/RESULTS.md](lerobot-study/RESULTS.md)

| 专题 | 产物与脚本 | 实测关键基准（Apple M4 Pro · 24 GB · MPS） | 当前状态 |
| :---: | :--- | :--- | :---: |
| **全景与生产机理** | `lerobot-study/README.md` | LeRobot `v0.7.2` 6 层架构、4 大核心抽象、`lerobot-eval` 5 阶段脉络，及生产界 VLA System 2 (`2B–7B`) / System 1 (`80M–500M`) / System 0 (`<10M/PID`) 异频架构与数据飞轮 | **已完成** |
| **专题 1** | `lerobot-study/topics/01-diffusion-action-chunking.md`<br>`lerobot-study/t1_diffusion_train.py`<br>`lerobot-study/t1_diffusion_ablation.py`<br>`lerobot-study/results/topic01_*.json` | `4.22M` 1D-UNet 在 `pusht_keypoints`（206 ep）实测：ENV 归一化 A/B（`0.206 / 0%` → `0.955 / 55%`）、10 组 `DDPM vs DDIM` 帕累托（`DDIM-10` 提速 **9.7×** 至 `76.1 ms` 且成功率反超至 **55%**，`DDIM-2` 崩盘 `0%`）、6 组 `n_action_steps` 倒 U 曲线（`chunk=8` 峰值 `55%`，`chunk=1` `30%`，`chunk=12` `15%`）；同 `seed=1000` 由 `0.016 FAIL` 跃升至 `1.000 PASS`（258 步） | **已完成并沉淀** |
| **专题 2（同底座 FM 对照）** | `lerobot-study/topics/02-diffusion-vs-flow-matching.md`<br>`lerobot-study/fm_runtime.py`<br>`lerobot-study/t2_flow_matching_train.py`<br>`lerobot-study/t2_flow_matching_ablation.py`<br>`lerobot-study/results/topic02_fm_*.json` | 完全相同 `4.22M` 1D-UNet / 7,000 steps 单一变量替换为官方 `flow_matching`（`NOISE_AT_ONE` + `Beta(1.5,1.0)` + `euler_integrate`）：收敛提前 1,000 步破零（`step=2000` `20% / 0.959` vs Diffusion `0% / 0.778`）；**60 回合跨 RNG 大考** `FM-1 (8.5ms)` 达 **`26.7% / 0.921`**（`DDIM-1: 0% / 0.107`）、`FM-2` 达 **`20.0% / 0.905`**（`DDIM-2: 5.0% / 0.360`）、`FM-5` 达 **`36.7% / 0.935`**（`DDIM-5: 28.3% / 0.915`）、`FM-10` 达 **`48.3% / 0.952`**；复现 `chunk=8` 倒 U 峰值（`55% / 0.975`）；`x₁=0` 零噪声诊断暴跌至 `5% / 15%` 实证高斯先验不可替代性 | **已完成并沉淀** |
| **专题 2A** | 规划：`t2a_act_vs_diffusion.py` | **策略范式横评（ACT vs Diffusion vs Temporal Ensembling）**：在 ALOHA / PushT 上对比 CVAE Transformer 单次前向 vs 10 步去噪、多模态建模能力与 `temporal_ensemble_coeff` 消融 | **待开展** |
| **专题 2B** | 规划：`t2b_rtc_zenoh_serving.py` | **生产级推理（Zenoh 远程推理 + RTC 异步前缀引导）**：双进程拉起 `lerobot-policy-server` 与客户端，注入 `50 / 150 / 300 ms` 延迟，量化对比同步阻塞队列与异步 RTC（`inference/rtc.py`）的尖峰延迟与轨迹平滑度 | **待开展** |
| **专题 2C** | 规划：`t2c_vla_flow_matching.py` | **真 VLA 内部解剖（SmolVLA / π₀.₅ KV Cache + Flow Matching）**：实测 System 2 VLM 单次 Prefill 产出 KV Cache 与 System 1 Action Expert 10 步欧拉积分复用（含 `layer.crop()` 复位）与 `att_2d_masks` 耗时占比 | **下一优先（待用户确认启动）** |

> 本机若保留了 `.local/topic01/` 与 `.local/topic02_fm/`，其中已缓存两套 `step=7000` EMA Checkpoint 与对比回放 MP4；若为空，执行 `make lerobot-train && make lerobot-ablation` 与 `make lerobot-fm-train && make lerobot-fm-ablation && make lerobot-fm-diag` 即可全量复现。

---

## 3. 后续 Agent 续接协议（Standard Handoff）

1. **接手 OpenVLA 专题 2–6**：先运行 `make openvla-topic TOPIC=t2`（依次到 `t6`），对照 `$OPENVLA_DIR` 对应源码向用户精讲并把结论追加到 `openvla-study/README.md` 第 3 节，然后更新本文件 2.1 状态表。
2. **接手 LeRobot 专题 2A / 2B / 2C**：
   - 新增脚本放 `lerobot-study/`（命名 `t2*.py`，遵循根目录 `ruff.toml`），在 `Makefile` 增加对应 `lerobot-*` 目标；
   - 轻量去敏数据快照写入 `lerobot-study/results/topic02*.json`，重产物（权重/视频）一律落 `.local/topic02/`；
   - 新增报告 `lerobot-study/topics/02-*.md`，同步追加核心表格到 `lerobot-study/RESULTS.md` 并更新本文件 2.2 状态表与 `README.md`。
3. **提交前必跑守卫（在 `xlab` 根目录执行，未获授权不自动 commit/push）**：
   ```bash
   ruff check --config ruff.toml labs/vla-lab
   ruff format --config ruff.toml --check labs/vla-lab
   python3 -B -m unittest discover -s tools -p 'test_*.py' -v
   python3 tools/check_formatting.py
   python3 tools/check_repo_hygiene.py
   bash tools/healthcheck.sh --fast
   ```

---

## 4. 目录治理不变量与校验入口

1. **外部仓库只引用不复制**：不得把外部 `lerobot` / `openvla` 源码或 `.venv` 拷贝进本目录；路径通过环境变量或 `$HOME` 解析，严禁硬编码绝对路径。
2. **仿真产物与录制文件隔离**：Parquet、MP4、模型权重与日志全部写入被忽略的 `.local/`，严禁提交。
3. **显式触发拉取与重仿真**：`doctor` / `check-env` 保持只读快速，不得隐式 `git clone`/`git pull` 或下载大权重。
4. **已知陷阱**：对比 OpenVLA 256-bin 离散化误差与连续 Flow Matching 策略时，须固定动作归一化区间与随机种子，避免把缩放口径差异误判为模型误差。

```bash
python3 tools/lab.py doctor vla-lab
python3 tools/lab.py lint vla-lab
```
