# AGENTS.md — labs/raylab（Tier 3 Ray 调度、数据流水线与容错实验）

先读根 `RULES.md` 与 `AGENTS.md`。本目录包含 13 组 Ray 单机机制实验（`01`..`13`，含 `12_object_spilling`），覆盖调度、算子融合、shuffle、背压、容错、对象落盘 spill 与对象生命周期。

## 定位与前置条件

- `experiments/01_core.py`..`13_object_lifecycle.py` 通过 `lab.py` 与 `run.sh` 统一调度；学习记录见 `TUTORIAL.md` 与 `daily-learning/`；`lab.py export-bench` / `diff` 导出与对比 `bench-report-v1.1`。
- **宿主要求**：Linux + Python 3.11 + 已安装 Ray/NumPy 的独立环境（依赖见 `requirements.txt` / `requirements-local.lock.txt`）。

## 硬性不变量

1. **进程与临时目录洁净**：所有实验仅启动本地临时 Ray 会话并在退出时 `ray.shutdown()`；临时文件、日志、结果留在被忽略路径（`tmp/`、`logs/`、`results/`、`.local/`），不得提交运行状态。
2. **零外部集群依赖**：所有实验单机离线可运行，不得连接外部 Ray 集群或云存储。
3. **显式资源上限**：单机实验须显式限制 `num_cpus` / object store 内存，避免挤占宿主内存。

## 验证命令

```bash
python3 tools/lab.py test raylab
python3 tools/lab.py doctor raylab
python3 tools/lab.py lint raylab
```

## 已知陷阱

- Ray 本地 `tmp/` socket 路径超过 Linux Unix socket 107 字节上限会启动失败，必要时将 `_temp_dir` 设为短路径（如 `/tmp/ray-...`）并在结束时清理。
