# datus-lab —— Datus-Agent 本地机制验证与可观测性实验台

本实验台把 `Datus-agent` 作为 **Data Engineering Agent / `agent-runtime`** 参考实现，基于宿主机 `$HOME/.env` 已配置的 `LLM_*`（`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`、`LLM_TIMEOUT`）OpenAI 兼容接口，在当前 macOS（Apple Silicon）或 Linux 宿主机上按 **四个阶段** 完成零侵入、可复现的验证闭环：

1. **阶段 0（零拷贝环境与凭据最小化注入）**：
   - 复用外部仓库 `$DATUS_REPO`（默认 `$HOME/work/Datus-agent`）的 `uv` 虚拟环境，不复制仓库或重型依赖；全部运行态产物隔离在被 Git 忽略的 `.local/`。
   - 渲染的配置（`.local/conf/agent.yml`）默认以 `target: env_llm` 通过 `${LLM_BASE_URL}` / `${LLM_API_KEY}` / `${LLM_MODEL}` 占位符引用，**绝不落盘明文密钥**。
   - 统一经由 `./scripts/run-datus.sh` 启动 Datus：启动器仅从 `$HOME/.env` **按白名单提取 `LLM_*` 四个变量**注入子进程环境（且把 `LLM_TIMEOUT` 映射为 `OPENAI_TIMEOUT`），不把 `$HOME/.env` 里其他无关凭据暴露给 Agent。
2. **阶段 1（OTLP 全链路观测）**：将 Datus-Agent 的 OpenTelemetry / OpenInference 追踪接入本地 OTLP Receiver（默认 `http://127.0.0.1:4318/v1/traces`，可直接配合 `labs/llm-observability` 的 Jaeger v2 + Prometheus 使用），量化对比“无上下文盲写 vs 上下文增强 / 指标优先”的轮次、耗时与工具调用链。
3. **阶段 2（四大核心机制确定性实测，零 LLM Token 消耗）**：不依赖外部云端数据库或模型，直接对 Datus-Agent 的真实模块执行反例与边界核验，并落盘 JSON/Markdown 证据报告到 `.local/evidence/`：
   - **SQL EXPLAIN 成本熔断**（`datus.tools.sql_guard` + DuckDB 真实执行计划：合法聚合放行 vs 无条件笛卡尔积 `CROSS JOIN` 拦截）
   - **大结果集三维自适应压缩**（`datus.utils.compress_utils.DataCompressor`：行采样、列裁剪与 Token 预算控制）
   - **OS 级 Bash 沙箱与环境变量白名单**（`datus.tools.func_tool.bash_sandbox`：macOS `sandbox-exec` Seatbelt / Linux `bwrap` 拦截工作区外读写 + `strict_env` 过滤凭据）
   - **Subagent 作用域交集隔离**（`datus.agent.node.configurable_scope`：父子 `ScopedContext` 只允许交集收窄、拒绝越权数据源）
   - **向量 vs 全文双路径检索对照**（`kb.search.mode: vector` vs `fts` 切换方案，详见 [PLAN.md](PLAN.md)）
4. **阶段 3（Cygnus 双向联动 & 可选 MCP 接入 `codex`/`agy`）**：
   - **方向 A（本地文件 → DuckDB 懒视图 → 离线可视化报告）**：由于 `$HOME/.env` 的 `LLM_BASE_URL` 为远端 HTTPS API，导出器默认对 `$CYGNUS_REPO/catalog/collections.json` **强制仅保留 9 个脱敏治理字段白名单**（剔除正文、路径与笔记）落盘到 `.local/data/cygnus_catalog.csv`（或使用 `--synthetic` 生成合成数据），再演练 `load_file_as_table` + `gen_visual_report`。
   - **方向 B（实证反哺研究台账）**：将实测代码锚点与 Jaeger Trace 证据对应整理到 Cygnus 的 `agent-runtime` 主线与 `CARD-001` / `CARD-002`（完整映射见 [PLAN.md](PLAN.md)）。
   - **可选 MCP 反向模式**：通过 `./scripts/run-mcp.sh` 启动 `datus-mcp --transport stdio`，让本机已安装的 `codex` / `agy` 直接调用 Datus 的数据库、检索与 Dosi 语义工具。

## 前置条件

- **本实验台自身**：Python 3.12+，纯标准库实现，无需单独创建虚拟环境即可运行诊断、配置渲染、脱敏导出与离线单测。
- **LLM 凭据来源（阶段 1 / 阶段 3A）**：默认从 `$HOME/.env`（可用 `DATUS_ENV_FILE` 覆盖）按白名单读取 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`（及可选 `LLM_TIMEOUT`）；也支持 `--local-model-url` 切换本机离线模型，或在 Datus REPL 中通过 `/model` 使用 `codex` OAuth / `claude_subscription`。
- **Datus-Agent 运行与机制实测**：需要本机存在外部源码检出（默认 `$HOME/work/Datus-agent`，可用 `DATUS_REPO` 覆盖）与 `uv`。`scripts/setup-datus.sh` 默认锁定 **Python 3.12**（因上游锁定 `sqlalchemy==2.0.23`，在 CPython 3.13 导入时会触发 `TypingOnly` 崩溃；详见 [RESULTS.md](RESULTS.md)）。
- **平台说明**：macOS（Apple Silicon，macOS 14+，原生 `sandbox-exec`）和 Linux（含 `bwrap`）均适用。`labs/daft` 依赖 Linux 用户命名空间，不纳入本 lab 的 macOS 联调路径。

## 目录结构

```text
labs/datus-lab/
├── README.md                  # 概览、前置条件与快速命令
├── AGENTS.md                  # 本 lab 的局部协作与安全隔离约定
├── PLAN.md                    # 详尽四阶段验证方案、LLM_* 接入设计、反例矩阵与 Cygnus 映射
├── RESULTS.md                 # 测试设计与全链路 E2E 实测报告（含 4 项真实工程发现）
├── Makefile                   # 轻量命令调度入口
├── configs/
│   ├── agent.otlp.yml.tmpl    # 默认 env_llm (${LLM_*}) + OTLP + vector/fts + 可选本地模型模板
│   └── prompts.json           # 四阶段标准验证问题与反例提示集
├── scripts/
│   ├── setup-datus.sh         # 阶段 0：在 $DATUS_REPO 零拷贝同步 uv 环境并验证入口
│   ├── run-datus.sh           # 白名单注入 ~/.env LLM_* 并以隔离配置启动 datus
│   ├── run-otlp-smoke.sh      # 阶段 1：检查 OTLP/LLM 就绪并运行一次单轮跟踪查询
│   └── run-mcp.sh             # 可选：以 stdio MCP Server 暴露 Datus 工具给本机 codex/agy
├── src/datus_lab/
│   ├── cli.py                 # 统一 CLI（doctor / render-config / run-datus / verify-mechanisms / run-e2e / prepare-cygnus / prompts）
│   ├── config_render.py       # 渲染隔离配置到 .local/conf/agent.yml（含 local_files，绝不写入明文密钥）
│   ├── env_loader.py          # 白名单解析 ~/.env 中 LLM_*（只向子进程注入，绝不打印值）
│   ├── otlp_sink.py           # 纯标准库 127.0.0.1 临时 OTLP HTTP Receiver（供 E2E 捕获 Trace 批次）
│   ├── e2e.py                 # 阶段 1–3 全链路 E2E 执行器（DB / FTS KB / MCP / 实测 LLM+OTLP / Cygnus CSV / 可视化报告）
│   ├── cygnus_export.py       # 9 字段白名单脱敏导出器（支持 --synthetic 离线合成数据）
│   └── mechanisms.py          # 阶段 2 确定性机制核验器（含 DuckDB 1.5.2 正则漂移探针）
└── tests/
    └── test_datus_lab.py      # 离线单元测试（纯标准库 unittest）
```

所有运行时生成的配置、工作区、知识库、报告、导出 CSV 与实测证据全部写入被 Git 忽略的 `.local/`，不污染 `xlab`、`$DATUS_REPO` 或 `$CYGNUS_REPO`。

## 快速开始

在 `labs/datus-lab/` 目录下执行（或从仓库根使用 `make -C labs/datus-lab <target>`）：

```sh
# 0. 运行本 lab 离线自测（无需同步 Datus 或联网）
make test

# 1. 环境体检：检查 Python / uv / $DATUS_REPO / ~/.env LLM_* 可用性（不打印密钥值）/ OTLP / sandbox-exec
make doctor

# 2. 阶段 0：在 $DATUS_REPO 零拷贝同步依赖并校验 datus 入口
make setup-datus

# 3. 渲染隔离配置到 .local/conf/agent.yml（默认 target=env_llm 绑定 ~/.env 的 LLM_*）
make render-config
# 如需切换元数据全文检索或指定本机离线模型：
# PYTHONPATH=src python3 -m datus_lab.cli render-config --kb-mode fts
# PYTHONPATH=src python3 -m datus_lab.cli render-config --local-model-url http://127.0.0.1:8000/v1 --local-model-name local-qwen

# 4. 阶段 2（零 Token 消耗）：离线运行四大核心机制实测并输出证据报告到 .local/evidence/
make verify-mechanisms

# 5. 启动交互式 Datus REPL（自动按白名单注入 ~/.env 的 LLM_*）
./scripts/run-datus.sh --datasource california_schools

# 6. 阶段 1 联调：另开终端按 labs/llm-observability 启动本地 Jaeger (:4318 / :16686)，再执行
./scripts/run-otlp-smoke.sh

# 7. 阶段 3A：导出脱敏治理元数据 CSV 并查看内置提示词
make prepare-cygnus
make prompts

# 8. 全链路 E2E 一键验证（DB / FTS 建库 / MCP 握手 / 实测 LLM+OTLP / Cygnus CSV / 离线可视化报告）
make run-e2e

# 9. 可选 MCP 模式：供本机 codex / agy 挂载 Datus 数据与语义工具
./scripts/run-mcp.sh california_schools
```

详细操作流程、模型接入方案与反例验收口径见 [PLAN.md](PLAN.md)；完整实测数据、Token/OTLP 画像与上游工程发现见 [RESULTS.md](RESULTS.md)。
