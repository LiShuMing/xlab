# Datus-Agent 本地测试与四阶段验证方案

本文档沉淀 `Datus-agent` 结合本机 `xlab`、`~/.env`（`LLM_*` API）与 `cygnus` 生态的完整验证路线，采用“固定版本锚点 + 最小凭据面 + 可复现反例 + 证据落盘”的方法论。

## 1. 定位、模型接入与安全边界

| 组件 | 角色 | 在本方案中的职责 | 明确不做什么 |
| --- | --- | --- | --- |
| `$DATUS_REPO`（`Datus-agent`） | 被测系统（SUT） | 提供 Context Engine、Dosi 语义编译、SQL Guard、Bash 沙箱、Scoped Subagent 与 OTLP Tracing | 不直接在其工作树内堆积临时实验产物，也不复制到 `xlab` |
| `$HOME/.env`（`LLM_*`） | 默认 LLM 后端 | 通过白名单加载器 `datus_lab.env_loader` 仅注入 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_TIMEOUT` 到子进程 | 绝不 `cat ~/.env`、绝不把密钥写入 YAML/日志、绝不转发其他无关凭据 |
| `labs/llm-observability` | 观测基础设施（可选联调） | 在 `http://127.0.0.1:4318/v1/traces` 接收 OTLP Span，通过 Jaeger UI（`:16686`）与 Prometheus（`:9090`）可视化推理与工具调用链 | 本 lab 不直接跨目录引用其源码，仅通过标准 OTLP HTTP 接口对接 |
| `$CYGNUS_REPO`（`cygnus`） | 元数据源 & 研究归档库 | ① 提供结构化治理台账 `catalog/collections.json`（脱敏导出后用于本地 DuckDB/报告验证）；② 承接 `agent-runtime` 实证记录 | 远端 `LLM_BASE_URL` 模式下严禁上传私有书稿/面试原文；不把私有正文复制到本 lab |
| `labs/datus-lab`（本目录） | 验证编排与证据台 | 统一体检、渲染隔离配置、白名单注入启动、执行确定性机制反例测试、落盘 JSON/Markdown 证据到 `.local/evidence/` | 不维护第二套重型虚拟环境，不做生产部署 |

### 为什么调整为 `env_llm`（`~/.env` `LLM_*`）+ 白名单子进程注入？

1. **Datus 协议约束**：Datus 的模型层走 HTTP LLM API 协议（不支持通过子进程调用本机 `codex`/`agy` CLI 当模型），而 `ModelConfig` 的 `base_url`、`api_key`、`model` 均原生支持 `${ENV_VAR}` 展开（见 `datus/configuration/agent_config.py`）。
2. **Datus 不会自动加载 `$HOME/.env`**：Datus 仅调用 `load_dotenv()` 向上查找当前工作目录的 `.env`。因此通过 `datus_lab.env_loader` + `scripts/run-datus.sh` 在内存中精确解析并只转发 `LLM_*` 四个键，既做到开箱即用，又比全局 `source ~/.env` 更安全（避免把其他云账号/数据库密钥泄漏进 Agent 进程）。
3. **三条可选替代路径**（按需切换，互不冲突）：
   - **默认路径（本方案推荐）**：`target: env_llm` + `./scripts/run-datus.sh`（使用 `$HOME/.env` 的 `LLM_*` OpenAI 兼容接口，`type: openai` 兼容 Qwen/DashScope、DeepSeek、OpenAI、OpenRouter 等）。
   - **全离线隐私路径**：`render-config --local-model-url http://127.0.0.1:8000/v1 --local-model-name <model>`，数据完全不出本机。
   - **反向 MCP 路径**：`./scripts/run-mcp.sh california_schools`，把 Datus 的数据与 Dosi 语义工具以 `stdio` MCP Server 挂载给本机 `codex` / `agy`。

> 注：`labs/daft` 依赖 Linux 用户命名空间与 glibc rootfs，在 macOS 宿主机上不纳入联调；涉及 SQL/列式引擎对照时优先使用 Datus 内置的 DuckDB + SQLite 样本。

---

## 2. 阶段 0：零拷贝环境同步与基线确认

**目标**：确认当前 macOS ARM64 / Linux 宿主机可直接复用 `$DATUS_REPO/.venv`，核验 `$HOME/.env` 中 `LLM_*` 键齐备（不回显值），并隔离运行时目录。

### 步骤与命令

```sh
cd labs/datus-lab
make doctor
make setup-datus
make render-config
```

`scripts/setup-datus.sh` 会在 `$DATUS_REPO` 内执行：
- `UV_CACHE_DIR="${UV_CACHE_DIR:-$HOME/.cache/uv}" UV_LINK_MODE=hardlink uv sync --locked`
- 验证 `$DATUS_REPO/.venv/bin/datus --help` 与 `import datus`
- 不创建重复仓库副本，不污染本机全局 Python 环境。

### 验收标准

- `make doctor` 输出：
  - `datus_repo_exists: True`、`datus_venv_ready: True`、`sample_data_ready: True`
  - `env_llm_ready: True`、`env_llm_keys_present: ['LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL', 'LLM_TIMEOUT']`
  - `sandbox_mechanism: seatbelt`（macOS）或 `bwrap`（Linux）
- 验证启动器注入边界（dry-run 不触发真实请求，不打印密钥值）：
  ```sh
  PYTHONPATH=src python3 -m datus_lab.cli run-datus --dry-run -- --datasource california_schools -p "ping"
  ```
- 在 `$DATUS_REPO` 执行无外部依赖的核心单测通过：
  ```sh
  uv --directory "${DATUS_REPO:-$HOME/work/Datus-agent}" run pytest \
    tests/unit_tests/tools/test_sql_guard.py \
    tests/unit_tests/tools/permission/ -q
  ```

---

## 3. 阶段 1：OTLP 全链路观测（`~/.env` `LLM_*` + 本地 Jaeger）

**目标**：将一次基于 `env_llm` 的真实 Data Agent 问答拆解为可观测的 Span 树，定量比较“无上下文盲写”与“Bootstrap 知识库 + Dosi 语义层”的差异。

### 步骤

1. **启动本地 OTLP Receiver**（在单独终端，例如使用 `labs/llm-observability`）：
   ```sh
   # 在仓库根另开终端：
   cd labs/llm-observability
   ./scripts/bootstrap.sh && ./scripts/download.sh && ./scripts/check.sh && ./scripts/start.sh
   # 端口冲突可加 --port-offset 1000（OTLP HTTP 变为 127.0.0.1:5318，Jaeger UI 变为 17686）
   ```
2. **渲染隔离配置**：
   ```sh
   cd labs/datus-lab
   make render-config
   # 若 OTLP 使用了端口偏移：
   # PYTHONPATH=src python3 -m datus_lab.cli render-config --otlp-endpoint http://127.0.0.1:5318/v1/traces
   ```
   生成的 `.local/conf/agent.yml` 默认启用 `observability.tracing`（`type: otlp`、`capture_content: false`）、绑定 `env_llm`（`${LLM_*}`），并把 `california_schools` / `duckdb_demo` 指向 `$DATUS_REPO/datus/sample_data/`。
3. **运行基线 vs 上下文增强对照**：
   - 先执行一次最小 OTLP 烟雾查询（自动白名单注入 `LLM_*`）：`./scripts/run-otlp-smoke.sh`；
   - 再通过 `./scripts/run-datus.sh --datasource california_schools` 进入交互 REPL，完成 `/bootstrap` 与 `@Agent semantic_modeling` 建模，重跑 `configs/prompts.json` 中 `stage1_baseline_vs_context` 问题集。
4. **在 Jaeger UI（`http://127.0.0.1:16686`）中核验**：
   - Service `datus-agent-lab` 下能看到完整 Trace Tree；
   - 对比两组实验的：① LLM 调用轮次、② 上下文检索耗时、③ SQL 重试/纠错次数、④ 总耗时与 Token 用量。
5. **结束后回收监控进程**：在 `labs/llm-observability` 执行 `./scripts/stop.sh`。

---

## 4. 阶段 2：LLM ↔ Data 四大核心机制确定性核验（离线零 Token 消耗）

**目标**：用最小反例与边界输入验证 Datus 处理 LLM 与 Data 关系的关键工程护栏，不依赖云端 API，全量产出结构化证据报告（`.local/evidence/mechanisms-report.json` 与 `.local/evidence/mechanisms-report.md`）。

### 自动化执行

```sh
cd labs/datus-lab
make verify-mechanisms
```

### 核验项与反例矩阵

| 机制 | 被测模块 | 正例（应放行/生效） | 反例（应拦截/裁剪） | 关键观测指标 |
| --- | --- | --- | --- | --- |
| **1. EXPLAIN 成本熔断** | `datus.tools.sql_guard` + DuckDB | 两张 10,000 行表带主键等值 `JOIN` 聚合，估算基数远低于 `50,000,000` | 同两张表无 `ON` 条件 `CROSS JOIN`（`10,000 × 10,000 = 100,000,000 > 50,000,000`），且外层套 `LIMIT 5` 仍必须在规划期拦截 | `estimate_rows_from_explain("duckdb", ...)` 返回值与 `build_oversize_message` 提示 |
| **2. 结果三维压缩** | `datus.utils.compress_utils.DataCompressor` | 5 行 × 3 列小结果完整直出（`is_compressed=False`） | 500 行 × 24 列大结果集在低 Token 阈值下同时触发行采样（首尾各 10 行 + `...`）与列裁剪 | `compression_type`（`rows_and_columns`）、`removed_columns`、`original_rows` |
| **3. OS 级 Bash 沙箱** | `datus.tools.func_tool.bash_sandbox` | 允许在临时工作区内写/读文件；`strict_env` 保留 `PATH`/`HOME`/`LANG` | 试图读取工作区外探针文件或往工作区外写文件被内核拒绝（非零退出码）；`strict_env` 剔除模拟凭据变量 | `detect_mechanism()`、`outside_read_blocked`、`outside_write_blocked`、`secret_stripped` |
| **4. Subagent 作用域隔离** | `datus.agent.node.configurable_scope` | 父子均允许 `sales_db`，子作用域从 `orders,customers,payments` 交集收窄到 `orders,customers` | 子作用域试图声明父配置不存在的 `finance_db` 时立即抛出 `DatusException` | 交集后的 `tables_by_datasource` 与越权拒绝异常 |

### 附加手工实验：向量检索（`vector`）vs 全文检索（`fts`）对照

```sh
# 1. 渲染 FTS 模式配置
PYTHONPATH=src python3 -m datus_lab.cli render-config --kb-mode fts

# 2. 用 FTS 重建 metadata 索引并执行只读校验（经由 run-datus 白名单启动）
DATUS_BINARY=datus-agent ./scripts/run-datus.sh bootstrap-kb \
  --datasource california_schools \
  --components metadata \
  --kb_update_strategy overwrite

DATUS_BINARY=datus-agent ./scripts/run-datus.sh bootstrap-kb \
  --datasource california_schools \
  --components metadata \
  --kb_update_strategy check
```

记录精确字段名查询（如 `CDSCode`、`AvgScrMath`）与口语改写查询（如“哪几个学区数学均分最高”）在 `vector` 与 `fts` 两种模式下的召回差异。

---

## 5. 阶段 3：与 `cygnus` 的双向验证

> **隐私边界强约束**：当 `make doctor` 显示 `env_llm_endpoint_scope: remote`（远端 HTTPS API）时，**仅允许向 Datus 提供脱敏后的治理状态表 `cygnus_catalog.csv`（9 个状态字段，无正文、无路径、无笔记）或 `--synthetic` 合成数据**；严禁把 Cygnus 书稿、源码笔记或面试题卡原文挂载给远端模型。

### 方向 A：Cygnus 治理元数据 → 本地 DuckDB 懒视图 → 离线可视化报告

1. **安全导出脱敏治理 CSV**：
   ```sh
   cd labs/datus-lab
   make prepare-cygnus
   # 无 $HOME/work/cygnus 或需纯合成演练时：
   # PYTHONPATH=src python3 -m datus_lab.cli prepare-cygnus --synthetic
   ```
   导出器严格只保留 **9 个治理字段白名单**：`id`、`kind`、`topic`、`status`、`source_review`、`technical_verification`、`rights_review`、`as_of`、`last_source_check`，自动丢弃自由文本笔记、文件路径与未公开细节，并输出摘要统计到 `.local/data/cygnus_catalog.summary.json`。
2. **用 Datus 演练文件挂载与可视化报告**：
   - 执行 `./scripts/run-datus.sh --datasource duckdb_demo`（当前目录自动切入 `.local/workspace`，内含 `cygnus_catalog.csv`）；
   - 按 `configs/prompts.json` 中 `stage3_cygnus_governance` 提问，验证 `load_file_as_table`（DuckDB 视图）→ 聚合分析 → `@Agent gen_visual_report` 生成自包含离线 HTML 报告。

### 方向 B：将实证结果反哺至 Cygnus `agent-runtime` 主线

完成阶段 1–3 后，可按 Cygnus 的证据绑定流程沉淀（**本 lab 仅提供映射清单，不自动修改 `$CYGNUS_REPO`**）：

| Cygnus 看板条目 | 对应 Datus 实测锚点 | 建议归档位置 |
| --- | --- | --- |
| `CARD-001`（长运行 Agentic 查询：状态机、断点续跑、SSE） | `datus/agent/node/context_rewriter.py`（`MidTurnCompactor` + `call_model_input_filter`）、`datus/api/README.md`（快照游标分页 + 大结果外置引用）、阶段 1 Jaeger Trace 耗时拆解 | `cygnus/interview/questions/` + `cygnus/docs/reviews/` |
| `CARD-002`（多租户 RAG：混合召回与 ACL 前/后过滤边界） | `datus/agent/node/configurable_scope.py`（父子作用域交集）、`datus/storage/kb_retrieval/store.py`（LanceDB Vector vs Tantivy FTS 前过滤）、`datus/tools/policy_runtime.py`（fail-closed SQL 读改写） | `cygnus/interview/questions/` + `cygnus/docs/reviews/` |
| `agent-runtime` 系统拆解卡 | `Datus-agent` 固定提交锚点 + 阶段 2 `.local/evidence/mechanisms-report.md` 四大反例实证 | `cygnus/research/systems/` + `cygnus/docs/reviews/` |

写入 Cygnus 后务必遵循其 `RULES.md`（提交身份、私有边界）并执行 `python3 tools/catalog.py --write && python3 tools/validate.py`。
