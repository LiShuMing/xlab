# datus-lab 测试设计与 E2E 实测报告（RESULTS）

本报告记录 `labs/datus-lab` 的测试架构设计、全链路 E2E 实测证据，以及在 Apple Silicon macOS 宿主机上对 `Datus-agent` 执行真实运行验证时暴露的工程发现。所有原始证据文件生成在被 Git 忽略的 `.local/evidence/` 中，本文仅沉淀脱敏后的可复现结论与实测指标（不含任何凭据、远端 URL 或私有正文）。

---

## 1. 测试锚点与环境快照

| 维度 | 实测基线 |
| --- | --- |
| 实测日期 (UTC) | `2026-12-13` |
| 宿主机平台 | macOS `14.8.9`（Apple Silicon `arm64`） |
| 被测仓库锚点 | `Datus-agent` `v0.4.7` @ `b3cfce5df` |
| 运行时 Python | 宿主机 `3.13.5`（运行 `datus-lab` 纯标准库测试台）；`$DATUS_REPO/.venv` 锁定 **`CPython 3.12.16`**（见发现 1） |
| 核心二进制依赖 | `dosi-engine==0.2.3`、`duckdb==1.5.2`、`lancedb==0.34.0`、`tantivy==0.25.0`、`pyarrow==25.0.1`、`onnxruntime==1.19.2`、`sqlalchemy==2.0.23`（全部为 macOS ARM64 预编译 wheel） |
| 模型接入方式 | `target: env_llm`（`type: openai`），仅按白名单从 `$HOME/.env` 注入 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_TIMEOUT` 到子进程内存，配置文件仅保留 `${LLM_*}` 占位符 |
| 隐私与隔离边界 | 全部运行态落盘至 `.local/`；因 `LLM_BASE_URL` 属远端 HTTPS 端点，Cygnus 输入强制限制为 **9 字段脱敏治理 CSV**（零正文、零路径、零笔记），OTLP 设置 `capture_content: false` |

---

## 2. 测试架构与设计决策

为了既能验证 Datus 的核心工程机制，又不污染 `xlab`、`Datus-agent` 与 `cygnus` 三个仓库，本实验台采用 **四层解耦设计**：

1. **零拷贝复用外部被测仓库（Stage 0）**
   - [scripts/setup-datus.sh](scripts/setup-datus.sh) 直接在 `$DATUS_REPO` 原地执行 `uv sync --python 3.12 --locked`（复用 `$HOME/.cache/uv` 硬链接缓存），绝不深拷贝源码或新建第二套重型虚拟环境；同步后强制执行 `sqlalchemy` 与 `DBManager` 实导入探针，提前阻断解释器不兼容问题。
2. **最小凭据面白名单注入（Security Boundary）**
   - Datus 默认仅向上查找工作目录 `.env` 而不会读取 `$HOME/.env`。
   - [src/datus_lab/env_loader.py](src/datus_lab/env_loader.py) 替代粗暴的全局 `source ~/.env`，仅按 `LLM_ENV_ALLOWLIST`（4 个键）解析并注入子进程，同时把 `LLM_TIMEOUT` 映射为 `OPENAI_TIMEOUT`；`doctor` 只输出键名列表、就绪布尔值与端点作用域（`loopback` / `remote`）。
3. **无副作用自包含 OTLP 回环接收器（Stage 1 观测闭环）**
   - [src/datus_lab/otlp_sink.py](src/datus_lab/otlp_sink.py) 用纯标准库在 `127.0.0.1:0`（临时端口）起回环 HTTP Receiver，接收真实 OpenTelemetry `/v1/traces` Protobuf/Gzip 批次，校验 `datus-agent-lab` 服务标识与字节数；既不干扰外部 `labs/llm-observability`（Jaeger），测试结束也自动回收、不遗留后台常驻进程。
   - 同时保留标准 OTLP 配置模板，可随时指向 `http://127.0.0.1:4318/v1/traces` 在 Jaeger UI 中做可视化钻取。
4. **“确定性反例 + 外部真值对拍”双层验收（Stage 2 & Stage 3）**
   - **机制层（0 Token）**：[src/datus_lab/mechanisms.py](src/datus_lab/mechanisms.py) 直接调用 `$DATUS_REPO/.venv` 验证 `sql_guard`、`DataCompressor`、`bash_sandbox`、`ConfigurableScope` 四个关键护栏，且特意把沙箱越界探针放在 `.local/probes/sandbox_outside/`（避开沙箱默认放行的 `/tmp`），避免假阳性测试。
   - **端到端层（实机 E2E）**：[src/datus_lab/e2e.py](src/datus_lab/e2e.py) 覆盖 DB 连通性、Tantivy FTS 建库、MCP `stdio` 协议握手、真实 SQLite 取数 + OTLP 链路、Cygnus 9 字段治理 CSV → DuckDB 懒视图（与 `.local/data/cygnus_catalog.summary.json` 精确整数对拍）、以及 `@Agent gen_visual_report` 离线交互式报告生成。

---

## 3. 全链路实测结果汇总

### 3.1 离线单元测试与被测仓库护栏测试

| 套件 | 命令 | 结果 | 耗时 |
| --- | --- | --- | --- |
| `datus-lab` 纯标准库单测 | `make -C labs/datus-lab test` | **`14 / 14 PASS`** | `0.55s` |
| `Datus-agent` SQL Guard + Permission 单测 | `uv --directory $DATUS_REPO run pytest tests/unit_tests/tools/test_sql_guard.py tests/unit_tests/tools/permission/ -q` | **`749 / 749 PASS`** | `2.91s` |
| `xlab` 全仓隔离 / 导航 / 入口守卫 | `python3 -m unittest tools/test_lab_isolation.py tools/test_navigation.py tools/test_entrypoints.py` | **`10 / 10 PASS`** | `1.58s` |

### 3.2 Stage 2：LLM ↔ Data 四大核心机制实测（零 LLM Token）

执行 `make verify-mechanisms`（证据落盘：`.local/evidence/mechanisms-report.json` / `.md`）：

| 机制 | 状态 | 实测关键指标与反例结果 |
| --- | --- | --- |
| **EXPLAIN 成本熔断**（`datus.tools.sql_guard`） | `PASS`（契约） / **上游漂移检出** | PG=`80,000,000`、StarRocks=`9,000,000,000`、MySQL=`10,000,000,000`、Legacy DuckDB=`100,000,000` 均高于上限 `50,000,000` 并产出可操作拒绝提示；**但实测 `duckdb==1.5.2` 返回 `None`**（见发现 2） |
| **大结果集三维压缩**（`DataCompressor`） | **`PASS`** | 小结果（5×3）直出（`compression_type=none`）；大结果（500×22，阈值 180 tokens）触发 `rows_and_columns` 压缩，裁剪 20 列，输出压至 `377` 字符 |
| **OS 级 Bash 沙箱**（`bash_sandbox`） | **`PASS`** | macOS `seatbelt`（`sandbox-exec`）生效：工作区内读写通过（`True`）、工作区外读拦截（`True`）、工作区外写拦截（`True`）、`strict_env` 剥离模拟 API Key（`True`） |
| **Subagent 作用域隔离**（`ConfigurableScope`） | **`PASS`** | 父子交集收窄表范围至 `orders,customers`；子代理声明未授权数据源 `finance_db` 立即抛出 `DatusException (error_code=100006)` |

### 3.3 Stage 1 & Stage 3：实机 E2E 端到端实测结果

在补齐 `local_files` 数据源与 `call-tool` / `usage` 解析后执行核心 5 项 E2E（`55s` 全绿）及完整 `--with-visual-report` 实测（`204.23s` 通过）：

| E2E 用例 | 状态 | 耗时 | 工具调用 / 协议细节 | Token 用量（含缓存命中） | OTLP Trace 实测 | 真值核对 |
| --- | --- | --- | --- | --- | --- | --- |
| **E2E-1：DB 连通性** (`check-db`) | **`PASS`** | `7.45s` | `california_schools` (SQLite) & `duckdb_demo` (DuckDB) | 0 | — | 均 `rc=0` |
| **E2E-2：FTS 元数据建库与校验** (`bootstrap-kb`) | **`PASS`** | `3.79s` 建库 + `3.48s` 校验 | `kb.search.mode=fts`（Tantivy，免 Embedding） | 0 | — | `build_rc=0`, `check_rc=0` |
| **E2E-3：MCP stdio 握手** (`datus-mcp`) | **`PASS`** | `3.83s` | JSON-RPC `initialize` → `tools/list`，server=`datus` | 0 | — | 暴露 **27 个工具**（含 `list_tables`、`describe_table`、`execute_sql`、`list_metrics`、`attribute_metrics` 等），可直挂 `codex`/`agy` |
| **E2E-4：实测 SQL 取数 + OTLP** (`california_schools`) | **`PASS`** | `17.95s` | `3` 轮 LLM，`2` 次工具（`search_table`、`execute_sql`） | `88,941`（输入 `88,165` / 缓存命中 `61,184` ≈ **69.4%** / 输出 `776`） | **3 批** `application/x-protobuf`，`12,809 B`，服务标识命中 | 命中 `Lynbrook High (698)` 等高分学校与精确整数分（并发现口径差异，见发现 4） |
| **E2E-5：Cygnus 脱敏 CSV → DuckDB 懒视图** | **`PASS`** | `18.23s` | `3` 轮 LLM，`3` 次工具（`load_file_as_table` + `execute_sql` ×2） | `84,851`（输入 `84,169` / 缓存命中 `58,368` ≈ **69.3%** / 输出 `682`） | **3 批** `application/x-protobuf`，`13,040 B`，服务标识命中 | 精确命中总数 **`37`**、未核验 **`35`**、`research=20 / book=14 / notes=3` |
| **E2E-6：离线交互式可视化报告** (`@Agent gen_visual_report`) | **`PASS`** | `204.23s` | `95` 条 `MessagePayload` 事件，`--permission-mode auto` | 见 OTLP Span | **27 批** `application/x-protobuf`，`113,316 B`，服务标识命中 | 在 `.local/workspace/reports/cygnus_governance_audit/` 产出 **37 个文件**（含 `57 KB` 离线 `index.html`、`manifest.json`、5 组带注释 SQL/JSON 查询包），通过 `ValidationHook` 零告警校验 |

---

## 4. 实测暴露的 4 项真实工程发现

这些发现均来自真实宿主机与真实数据执行，是纯读代码或仅跑 Mock 单测无法暴露的问题：

### 发现 1（上游环境缺陷）：`sqlalchemy==2.0.23` 导致 `Datus-agent@b3cfce5df` 在 CPython 3.13 无法运行
- **现象**：`pyproject.toml` 声明 `requires-python = ">=3.12"` 并为 Python 3.13 专门分叉了 `pandas`/`pyarrow`，在本机默认 Python `3.13.5` 下 `uv sync --locked` 也能成功安装；但一旦导入 `DBManager` 或运行 `permission` 单测，立即抛出：
  `AssertionError: Class <class 'sqlalchemy.sql.elements.SQLCoreOperations'> directly inherits TypingOnly but has additional attributes {'__firstlineno__', '__static_attributes__'}.`
- **根因**：Python 3.13 新增了 `__firstlineno__` / `__static_attributes__` 类属性，而 Datus 锁死的 `sqlalchemy==2.0.23` 尚未适配 Python 3.13。
- **工程对策**：[scripts/setup-datus.sh](scripts/setup-datus.sh) 已固定 `DATUS_PYTHON=3.12`（`uv sync --python 3.12 --locked`），并在安装末尾增加 `import sqlalchemy; from datus.tools.db_tools.db_manager import DBManager` 探针，彻底规避静默坏环境。

### 发现 2（上游安全护栏漂移）：`sql_guard.py` 在真实 `duckdb==1.5.2` 下因 EXPLAIN 格式演进静默失效
- **现象**：Datus 自带单测 `test_sql_guard.py` 全部通过（因为用的是硬编码字符串 `"EC: 9000000000"`），但对 Datus 自己安装的真实 **`duckdb==1.5.2`** 执行 `EXPLAIN SELECT ... CROSS JOIN ... GROUP BY 1` 时，`estimate_rows_from_explain("duckdb", rows)` 返回 **`None`**。
- **根因**：`datus/tools/sql_guard.py` 的 `_DUCKDB_EC_RE = r"\bEC:\s*([0-9]+)"` 仅匹配旧版 DuckDB 格式，而 DuckDB `1.5.2` 已改为输出 **`~100,000,000 rows`**（带 `~`、千分位逗号和 `rows`）；由于 `sql_guard` 采用 fail-open 设计（解析不到则放行），DuckDB 1.5.2 的执行前 OOM 熔断实际上退化为空操作。
- **额外内核观察**：对于 `CROSS JOIN ... LIMIT 5`，DuckDB `1.5.2` 的 `CROSS_PRODUCT` 算子框内甚至不打印基数估算（仅底层 `SEQ_SCAN` 印 `~10,000 rows`），而 `GROUP BY` 上方的 `PROJECTION` 框才会打印 `~100,000,000 rows`。
- **工程价值**：[mechanisms.py](src/datus_lab/mechanisms.py) 已把该探针固化为回归检测项（`live_duckdb_parsed`），未来上游修复 `sql_guard.py` 后可自动观测到从 `False` 转为 `True`。

### 发现 3（工具挂载隐式前提）：`load_file_as_table` 强依赖显式声明 `local_files` 数据源
- **现象**：首轮 E2E 未在 `agent.yml` 配置 `services.datasources.local_files` 时，`load_file_as_table` 根本不会挂载给 LLM；Agent 识别到缺失后优雅降级，直接在 `duckdb_demo` 上用只读 `read_csv('cygnus_catalog.csv')` 算出了准确结果（`37` / `35`）。
- **根因**：`datus/tools/func_tool/database.py` 第 1730 行明确门控：`if allow_writes and LOCAL_FILES_DATASOURCE in self._datasources:`。
- **修复验证**：在 [configs/agent.otlp.yml.tmpl](configs/agent.otlp.yml.tmpl) 补齐 `local_files`（指向 `.local/datus_home/local_files.duckdb`）后复跑，E2E-5 立刻按预期调用 `load_file_as_table` 注册懒视图并在 `local_files` 上完成两次受控只读 SQL。

### 发现 4（上下文口径分叉实证 & Token/延迟成本画像）
- **口径分叉实证**：同样问 `california_schools` 的“SAT 数学均分 Top 5 学校”，无语义层/指标约束时：
  - 首轮走 `satscores INNER JOIN schools` 排第 1 的是 `Lynbrook High (698)`；
  - 次轮在 FTS 建库后先 `search_table` 读到 `satscores` 样例与字段 `rtype='S'`，直接查 `satscores` 排第 1 的是 `Mission San Jose High (699)`（因为该校记录与 `schools` 表内连接存在键/缺失差异）。
  - 这直观证明了 **仅靠 DDL + SQL 生成无法保证业务口径唯一**，必须靠 Datus 的 **语义模型（Dosi）+ 指标优先 + 反馈沉淀** 锁定口径。
- **实测开销画像**：
  - 一次 2–3 次工具调用的简单分析问答约消耗 **85K–89K total tokens**，耗时 **18s**；但多轮工具调用之间 Prompt Cache 命中率高达 **~69%**（58K–61K cached tokens），实际有效计费输入显著低于表观总量。
  - 一次端到端 `@Agent gen_visual_report`（探数 + 5 组 SQL 校验落盘 + JSX 渲染 + 离线 HTML 编译 + `ValidationHook` 自动审查）耗时约 **204s**、产出 **37 个文件**（57 KB 自包含 `index.html`），适合专题分析/经营复盘，不适合秒级交互问答。

---

## 5. 与 `cygnus` `agent-runtime` 知识闭环的沉淀映射

本次实测可直接反哺 `$HOME/work/cygnus` 以下研究与面试条目（按 Cygnus 私有与证据规范手工落盘，本实验台不自动写入 `$CYGNUS_REPO`）：

- **`CARD-001`（长运行 Agent 状态机、断点续跑、SSE）**：可引用本报告的 `gen_visual_report`（95 条 `MessagePayload` 事件、27 批 OTLP Protobuf、204s 长链路）与 `MidTurnCompactor`（`call_model_input_filter`）+ `datus/api/README.md` 快照游标分页作为一手工业界参考。
- **`CARD-002`（多租户 RAG 混合召回与 ACL 边界）**：可引用本报告的 `ConfigurableScope` 交集收窄（越权即抛 `100006`）+ Tantivy FTS 建库（`3.79s` 免 Embedding）+ `PolicyRuntime` fail-closed SQL 改写。
- **系统拆解卡 / `docs/reviews/`**：直接附带发现 1（CPython 3.13 + `sqlalchemy==2.0.23`）与发现 2（DuckDB `1.5.2` `EXPLAIN` 正则漂移）两项可 10 分钟复现的反例记录。

---

## 6. 一键复现与后续演进

```sh
cd labs/datus-lab
make test                 # 14 项纯标准库离线单测
make doctor               # 检查本机 Python / Datus .venv / ~/.env LLM_* / Seatbelt / OTLP
make setup-datus          # 原地零拷贝同步 ~/work/Datus-agent/.venv (Python 3.12)
make verify-mechanisms    # Stage 2：四大核心机制确定性反例验证（0 Token）
make run-e2e              # Stage 1+3：全量 6 项实机 E2E（含 OTLP 捕获与可视化报告）
make run-mcp              # 可选：以 stdio MCP Server 挂载到本机 codex / agy
```

### 后续值得继续推进的实验

1. **Vector vs FTS 定量对比实验**：在预缓存 FastEmbed 模型（`HF_ENDPOINT=https://hf-mirror.com ./build_scripts/prefetch_model.sh`）后，增加 10 条“精确列名 vs 口语改写”查询集的召回率与延迟对比脚本。
2. **Dosi 语义模型 + `ask_metrics` 归因 E2E**：用 `@Agent semantic_modeling` 对 `california_schools` 落盘 OSI YAML 后，验证 `ask_metrics` 是否能消除发现 4 中的口径分叉并稳定输出公式/维度归因。
3. **对接 `labs/llm-observability` 持久 Jaeger**：在需要对比跨轮次 Span 瀑布图时，将 `--otlp-endpoint` 指向 `http://127.0.0.1:4318/v1/traces` 开展深度耗时分析。
