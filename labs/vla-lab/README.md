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
├── Makefile                        # 统一调度入口（不写死宿主路径）
├── README.md                       # 本说明与快速开始
├── .gitignore                      # 忽略 .local/ 运行产物与视频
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
```

---

## 进阶迭代命令（接入真实预训练 VLA 与远程环境）

```bash
# 评测指定 HuggingFace 或本地策略权重（自动检测 cuda / mps / cpu）
make eval-policy POLICY=lerobot/smolvla_libero ENV=libero TASK=libero_spatial EPISODES=5

# 启动 LeRobot Zenoh 远程仿真环境服务端（模拟工业端云/边端 C/S 架构）
make serve-env CONFIG=docker/sim/configs/libero.yaml TASK=libero_spatial
```
