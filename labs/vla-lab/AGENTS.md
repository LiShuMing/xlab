# AGENTS.md — labs/vla-lab（Tier 3 LeRobot × OpenVLA 仿真与黑匣子实验台）

先读根 `RULES.md` 与 `AGENTS.md`。本目录覆盖 LeRobot 与 OpenVLA 的仿真冒烟、延迟×Action Chunking 消融及 MuJoCo 六维力黑匣子原型。

## 定位与前置条件

- `scripts/` 提供环境体检、外部仓库同步、仿真冒烟、OpenVLA 256-bin 离散化对拍与 MuJoCo 500Hz 黑匣子演示；通过 `Makefile` 调度。
- **宿主要求**：完整仿真与推理需本机 GPU/MPS、MuJoCo 及独立的 LeRobot/OpenVLA checkout（通过环境变量定位，不拷贝进 `xlab`）。

## 硬性不变量

1. **外部仓库只引用不复制**：不得把外部 `lerobot` / `openvla` 源码或 `.venv` 拷贝进本目录；路径通过环境变量或 `$HOME` 解析，严禁硬编码绝对路径。
2. **仿真产物与录制文件隔离**：Parquet、MP4、模型权重与日志全部写入被忽略的 `.local/`，严禁提交。
3. **显式触发拉取与重仿真**：`doctor` / `check-env` 保持只读快速，不得隐式 `git clone`/`git pull` 或下载大权重。

## 验证命令

```bash
python3 tools/lab.py doctor vla-lab
python3 tools/lab.py lint vla-lab
```

## 已知陷阱

- 对比 OpenVLA 256-bin 离散化误差与连续 Flow Matching 策略时，须固定动作归一化区间与随机种子，避免把缩放口径差异误判为模型误差。
