# AGENTS.md — labs/llm（Tier 2 LLM 环境、训练与评测实验）

先读根 `RULES.md` 与 `AGENTS.md`。本目录按「环境 → 训练 → 评测 + 数值基础」拆分为 5 个独立子模块。

## 子目录路由

| 目录 | 职责 | 嵌套指南 |
| --- | --- | --- |
| `bench/` | Markdown 驱动的多模态/Agent/推理基准评测框架（直接依赖 `norma>=0.2.0`） | 见 `bench/README.md` |
| `train/` | 微调与训练脚本实验 | [train/AGENTS.md](train/AGENTS.md) |
| `torch/` | PyTorch 基础机制练习 | [torch/AGENTS.md](torch/AGENTS.md) |
| `env/` | 环境检查与配置脚手架 | 见 `env/README.md` |
| `numpy-pandas/` | 数值计算与表格处理基础 | 见 `numpy-pandas/README.md` |

## 硬性不变量

1. **单轨直连 `norma`**：`bench/` 直接依赖公开库 `norma>=0.2.0`（`norma.llm` / `norma.llm.env` / `SQLiteUsageLedger`），**严禁重新引入 `NORMA_AVAILABLE` 双轨 `httpx` 回退或 `openai`/`anthropic` SDK 副本**。
2. **评测题与代码解耦**：`bench/` 新增确定性评测题优先以 Markdown + YAML frontmatter 放入 `bench/benchmarks/`，不把题库硬编码回 Python。
3. **测试严格离线**：`bench/tests/` 必须使用 `pytest-httpx` / mock transport，严禁读真实 `$HOME/.env` 或发起真实 API 调用；真实模型打分仅在用户显式执行 CLI 时触发。
4. **运行产物隔离**：`.venv/`、评测结果 JSON/HTML 与缓存一律保持未跟踪或落入 `.local/` / `results/`（被 `.gitignore` 忽略）。

## 验证命令

```bash
python3 tools/lab.py test llm
python3 tools/lab.py lint llm
```

## 已知陷阱

- `bench` 多轮推理/工具调用测试依赖 `norma.core.types.ChatMessage` 的 `tool_calls`、`tool_call_id`、`name`、`reasoning_content` 字段，修改 `api/client.py` 必须透传并跑全 `tests/test_markdown_benchmarks.py`。
