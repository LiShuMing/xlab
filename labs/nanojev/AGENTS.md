# AGENTS.md — labs/nanojev（Tier 3 NanoJev System-1 决策模型实验台）

先读根 `RULES.md` 与 `AGENTS.md`。本目录用于 NanoJev（0.6B 并行决策模型）的环境构建、冒烟测试与本地服务调度。

## 定位与前置条件

- `scripts/` 封装环境体检、权重获取、三原语冒烟与本地推理服务调度；`RESULTS.md` 记录实机测量。
- **宿主要求**：Apple Silicon（MPS/CPU）或 NVIDIA CUDA GPU + `uv` + Python 3.11+（依赖锁在 `pyproject.toml` / `uv.lock`）。

## 硬性不变量

1. **权重与环境严禁入库**：`.venv/`、下载的模型权重、推理日志一律保持在被忽略的 `.venv/` / `.local/`。
2. **显式触发下载与常驻服务**：不得在 `doctor` 或静态检查期间隐式拉取模型权重或拉起后台 HTTP 服务。
3. **服务仅绑 loopback**：本地调度服务默认监听 `127.0.0.1`，不对外网暴露端口。

## 验证命令

```bash
python3 tools/lab.py doctor nanojev
python3 tools/lab.py lint nanojev
```

## 已知陷阱

- MPS 与 CUDA 在 `bfloat16`/`float16` 算子支持上存在差异，修改推理脚本时须同时保留 CPU 回退路径并在 `RESULTS.md` 注明设备与 dtype。
