# nanojev — NanoJev 并行 System-1 决策模型构建与运行实验台

前置条件：macOS（Apple Silicon MPS / CPU）或 Linux（NVIDIA CUDA / CPU）、`uv`、Python 3.11+（推荐 3.12）、至少 4 GB 可用内存与 4 GB 磁盘空间，以及本地 NanoJev 适配源码 checkout（默认 `NANOJEV_DIR=$HOME/xwork/NanoJev`，Fork 自 `TianyuCodings/NanoJev`）。

本目录自包含，不依赖仓库其他语言目录；Python 虚拟环境（`.venv/`）与运行日志（`.local/`）均被 `.gitignore` 忽略。

## 目录结构

```text
labs/nanojev/
├── .gitignore                   # 忽略 .venv/、.local/、__pycache__/
├── Makefile                     # 统一调度入口（check-env / setup / download-model / test / smoke / serve）
├── pyproject.toml               # uv 管理的独立 Python 依赖清单（含可选 vizdoom extra）
├── README.md                    # 本文件
├── RESULTS.md                   # Apple Silicon M4 Pro 实机 E2E 与应用实测结果
└── scripts/
    ├── download_checkpoint.py   # 下载 C-Tianyu/NanoJev (unified-games-v1) 权重或数据集
    ├── smoke_eval.py            # boolean / choice / score 三原语端到端推理与延迟验证
    ├── e2e_verify.py            # HTTP 契约、置换不变性、MPS/CPU 对拍与批处理基准
    ├── run_game_e2e.py          # 真实 Maze（4 拓扑）+ Snake 闭环游戏 E2E
    └── system1_router.py        # System-1 本地并行决策路由器与风险门禁 CLI 应用
```

## 快速开始

```bash
cd labs/nanojev

# 1. 创建隔离 Python 3.12 环境并安装 PyTorch / Transformers / Safetensors
make setup

# 2. 体检本机芯片、PyTorch MPS/CUDA 可用性与 NanoJev 仓状态
make check-env

# 3. 下载 Hugging Face 公开权重（~2.4 GB，默认落盘到 $NANOJEV_DIR/checkpoints/NanoJev-unified）
make download-model

# 4. 运行 NanoJev 协议与适配单元测试
make test

# 5. 进程内三原语冒烟测试（自动选用 cuda:0 > mps > cpu）
make smoke

# 6. 启动本地 HTTP 推理服务 + Web 演示（http://127.0.0.1:8765）
make serve

# 7. 另开终端向本地服务发送三原语健康与推理验证
make smoke-http

# 8. 运行完整 E2E（HTTP 契约、置换不变性、MPS/CPU 数值对拍、批处理扩展性）
make e2e

# 9. 运行真实 Maze（4 拓扑）+ Snake 闭环游戏 E2E
make e2e-games

# 10. 运行 System-1 本地并行决策路由器应用（也支持自定义 --state / --route / --gate）
make demo-router
.venv/bin/python scripts/system1_router.py \
  --state "Need to optimize slow HashAgg query plan on 10TB table" \
  --gate "Should this be escalated to a senior optimizer engineer?" \
  --route "sql_diag:Diagnose slow SQL execution plans and skew" \
  --route "ui_lint:Check frontend CSS layout and accessibility"
```

实机测试数据与结论详见 [RESULTS.md](RESULTS.md)。

## 设备与精度说明

- `DEVICE=auto`（默认）：按 `cuda:0` → `mps` → `cpu` 自动选择设备；也可显式传 `DEVICE=mps`、`DEVICE=cpu` 或 `DEVICE=cuda:0`。
- `PRECISION=auto`（默认）：在支持 BF16 的 CUDA 设备上默认使用 `bf16`；在 Apple Silicon `mps` / `cpu` 上默认使用 `fp32`（0.6B 权重约 2.39 GB，24 GB 统一内存无压力，数值更稳定）。
- 可选射击环境：如需运行 ViZDoom 场景，执行 `make setup-vizdoom` 安装 `vizdoom` 与 `gymnasium`。
