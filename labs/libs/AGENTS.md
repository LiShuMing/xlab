# AGENTS.md — labs/libs（Tier 1 跨实验基础设施）

先读根 `RULES.md` 与 `AGENTS.md`。本目录是 `labs/` 的 Tier 1 共享基础层。

## 定位与 Non-Goals

- 收口至少被 2 个独立实验复用的零依赖共享模块：`report_ui/`（Vanilla JS 离线 HTML 交互）与 `bench_report/`（Python 标准库 `bench-report-v1` 契约与安全子进程/原子写工具）。
- **Non-Goals**：不收纳单实验专用逻辑（应留在 `labs/<topic>/common/`）；不引入第三方依赖或网络调用。

## 架构与依赖方向

- 被消费方：`labs/cache`、`labs/hashmap`、`labs/counting`、`labs/lab-viewer` 等（受 `tools/modules.toml` 管控）。
- 依赖方向：`labs/libs` 仅依赖语言标准库与 `docs/contracts/bench-report-v1.schema.json`，禁止反向导入任何具体 lab。

## 硬性不变量

1. **零第三方依赖**：Python 3.11+ 纯标准库，JS 纯 Vanilla JS，离线可直接运行。
2. **契约兼容**：修改 `bench_report` 输出字段必须同步更新 `docs/contracts/bench-report-v1.schema.json` 与 `labs/lab-viewer` 解析测试。
3. **安全与原子性**：子进程封装必须显式 `check`/`timeout`；JSON 输出走原子替换，严禁半截文件。
4. **格式门禁**：Python 代码启用 `ruff check` 与 `ruff format --check`（Tier 1 零债）。

## 验证命令

```bash
python3 tools/lab.py test libs
python3 tools/lab.py lint libs
```

## 已知陷阱

- 修改 `report_ui/` 选择器或表格字段名时，必须同时跑 `labs/cache` 与 `labs/hashmap` 的工具测试，防止离线 HTML 交互回归。
