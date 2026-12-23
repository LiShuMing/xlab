# vla-lab — LeRobot × OpenVLA 仿真、延迟与工业力控黑匣子实验台

把 **LeRobot（新一代 Flow Matching / Action Chunking / Zenoh 远程仿真）** 与 **OpenVLA（第一代自回归 256-bin 离散 VLA）** 的日常开发、拉取更新、仿真冒烟、延迟抖动消融和工业力控多模态黑匣子原型收敛为一个自包含实验台。

前置条件：
- **Apple Silicon macOS**（默认 `MUJOCO_GL=glfw`，支持 `pusht` / `aloha` / `metaworld` 与 Apple MPS）或 **Linux + NVIDIA CUDA**（默认 `MUJOCO_GL=egl`，自动追加 `libero` 仿真套件）。
- 工具链：`git`、`uv`、`Python 3.12+`、`ffmpeg`、`cmake`。
- 外部源码默认指向 `LEROBOT_DIR=$HOME/xwork/lerobot` 与 `OPENVLA_DIR=$HOME/xwork/openvla`（均可通过环境变量覆写，不写死宿主机路径）。

---

## 目录结构

```text
labs/vla-lab/
├── AGENTS.md                       # 模块规则 + OpenVLA & LeRobot 双线专题进度与多 Agent 交接台账
├── Makefile                        # 统一调度入口（不写死宿主路径）
├── README.md                       # 本说明与快速开始
├── .gitignore                      # 忽略 .local/ 运行产物与视频
├── openvla-study/                  # OpenVLA 架构剖析、6 专题零下载离线实验集与结论沉淀
│   ├── README.md                   # 架构总览、6 专题计划与已沉淀结论（含专题 1 精讲）
│   ├── _common.py                  # 动态加载 OPENVLA_DIR、轻量 RLDS stub 与微型离线模型
│   ├── debug_openvla_flow.py       # 0->1 全景调试脚本（ActionTokenizer -> Forward -> predict_action）
│   ├── t1_action_tokenizer.py      # 专题 1：256-bin 边界、q01/q99 vs min/max、29871 空 Token
│   ├── t2_vision_and_forward.py    # 专题 2：双视觉融合、LayerScale 补丁、Projector、5 Stage 冻结
│   ├── t3_rlds_oxe_pipeline.py     # 专题 3：OXE Magic Soup++ 权重、多本体配置、RLDSBatchTransform
│   ├── t4_fsdp_training_strategy.py# 专题 4：VLARegistry 矩阵、FSDP Auto-Wrap、梯度累积与调度
│   ├── t5_lora_deploy_eval.py      # 专题 5：PEFT LoRA all-linear + merge、json_numpy、LIBERO 陷阱
│   ├── t6_architecture_evolution.py# 专题 6：OpenVLA 自回归 vs OFT 并行解码 & FAST DCT 压缩
│   └── run_all.py                  # 一键顺序运行 6 专题并生成 .local/openvla-study-summary.md
├── lerobot-study/                  # LeRobot v0.7.2 架构、VLA 生产机理与实机 MPS 消融专题
│   ├── README.md                   # LeRobot 6 层架构、E2E 评测脉络、VLA System 2/1 生产全景与源码导航
│   ├── RESULTS.md                  # 专题 #1 & #2 实测总账（ENV 归一化 + DDPM/DDIM vs Flow Matching 对照）
│   ├── topics/
│   │   ├── 01-diffusion-action-chunking.md    # 专题 #1：Diffusion Policy 收敛与 16 组消融报告
│   │   └── 02-diffusion-vs-flow-matching.md   # 专题 #2：同底座 Diffusion vs. Flow Matching 60 回合受控对照
│   ├── results/                    # 轻量去敏实验 JSON 快照（topic01_* / topic02_fm_*）
│   ├── fm_runtime.py               # 同底座 Flow Matching 适配层（NOISE_AT_ONE + Beta + euler_integrate）
│   ├── t1_diffusion_train.py       # 专题 #1: PushT Keypoints DiffusionPolicy 快速 EMA 训练与归一化对照
│   ├── t1_diffusion_ablation.py    # 专题 #1: 16 组 DDPM/DDIM 步数 + Action Chunk 视野消融与 MP4 录像导出
│   ├── t2_flow_matching_train.py   # 专题 #2: 同底座 Flow Matching 7,000 步 EMA 训练脚本
│   └── t2_flow_matching_ablation.py# 专题 #2: Euler 步数消融、60 回合跨 RNG 稳定性诊断与对比录屏
└── scripts/
    ├── setup.sh                    # 两仓浅克隆/快进拉取、uv sync 构建隔离环境与体检
    ├── lerobot_sim_smoke.py        # PushT / ALOHA / MetaWorld 三套仿真闭环冒烟与录像导出
    ├── lerobot_latency_exp.py      # 推理延迟注入 × Action Chunking 抖动微实验（生成 Markdown 报告）
    ├── lerobot_server_ctl.sh       # LeRobot Zenoh C/S 环境服务端与 lerobot-eval 评测封装
    ├── openvla_anatomy.py          # 直接加载 OpenVLA ActionTokenizer 实测 256-bin 误差 + 两代 VLA 源码对照
    └── mujoco_force_blackbox.py    # 原生 MuJoCo 500Hz 六维力接触打磨微场景 -> Parquet+MP4 黑匣子与异常切片检索
```

---

## 快速开始

```bash
cd labs/vla-lab

# 1. 环境体检（若未克隆或未构建，先执行 make clone && make sync-lerobot）
make check-env

# 2. 同步两仓主干最新提交（日常迭代入口）
make pull

# 3. 跑通 PushT / ALOHA / MetaWorld 三套仿真闭环并导出录像至 .local/smoke/
make smoke-sim ENV=all STEPS=30

# 4. 延迟注入 × Action Chunking 抖动微实验（-> .local/latency-report.md）
make bench-latency ENV=aloha

# 5. OpenVLA 256-bin 离散化误差实测 + OpenVLA vs LeRobot(pi0/smolvla) 源码对照（-> .local/vla-compare.md）
make openvla-anatomy

# 6. 原生 MuJoCo 500Hz 六维接触力仿真 -> Parquet + MP4 黑匣子录制与力超限切片检索（-> .local/blackbox/）
make blackbox-demo

# 7. 纯位控盲打 vs 500Hz 恒力导纳闭环双臂对拍 -> 并排 HUD 对比视频与报告（-> .local/blackbox-compare/）
make blackbox-compare

# 8. OpenVLA 轻量调试环境 + 0->1 全景流 + 6 专题零下载实验回归（-> .local/openvla-study-summary.md）
make sync-openvla && make openvla-flow && make openvla-study

# 9. 按专题逐个精读实验（t1..t6，详见 openvla-study/README.md 与 AGENTS.md 交接台账）
make openvla-topic TOPIC=t1

# 10. LeRobot 专题 #1：PushT Keypoints Diffusion EMA 训练 + 16 组 DDPM/DDIM & Chunk 消融 + 回放视频
make lerobot-train && make lerobot-ablation && make lerobot-videos

# 11. LeRobot 专题 #2：同底座 Flow Matching EMA 训练 + 60 回合跨 RNG 稳定性对照 + FM-2/10 对比视频
make lerobot-fm-train && make lerobot-fm-ablation && make lerobot-fm-diag && make lerobot-fm-videos
```

深度研究入口：
- 多 Agent 双线交接台账：[AGENTS.md](AGENTS.md)
- OpenVLA 架构与 6 专题：[openvla-study/README.md](openvla-study/README.md)
- LeRobot 架构与 VLA 生产全景：[lerobot-study/README.md](lerobot-study/README.md) · [lerobot-study/RESULTS.md](lerobot-study/RESULTS.md) · [专题 #1 报告](lerobot-study/topics/01-diffusion-action-chunking.md) · [专题 #2 报告](lerobot-study/topics/02-diffusion-vs-flow-matching.md)

---

## 进阶迭代命令（接入真实预训练 VLA 与远程环境）

```bash
# 评测指定 HuggingFace 或本地策略权重（自动检测 cuda / mps / cpu）
make eval-policy POLICY=lerobot/smolvla_libero ENV=libero TASK=libero_spatial EPISODES=5

# 启动 LeRobot Zenoh 远程仿真环境服务端（模拟工业端云/边端 C/S 架构）
make serve-env CONFIG=docker/sim/configs/libero.yaml TASK=libero_spatial
```
