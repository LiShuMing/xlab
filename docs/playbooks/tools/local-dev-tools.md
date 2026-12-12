# 本地优先工程效率与深度学习工具箱

记录一批**纯本地运行、数据自主可控、可从源码构建**的开源工程工具，按研发与学习闭环分类整理，配合本机已有的 `roborev`（持续评审）+ `agentsview`（会话与成本回溯）+ `agentops`（工作区与进程治理）使用。

所有项目均已 clone 主干分支至 `~/work/<项目名>`，便于阅读源码、二次改造及从源码编译安装。

> **说明**：其中 `beads`、`ast-grep`、`jj`、`difftastic`、`atuin` 采用 `--single-branch --depth 1` 浅克隆以加快下载；如需完整提交历史，可在对应目录执行 `git fetch --unshallow`。

---

## 总览清单

| 类别 | 项目 | 本地路径 | 主干分支 | 语言 / 构建 | 核心价值 |
| --- | --- | --- | --- | --- | --- |
| 源码检索与理解 | [sourcegraph/zoekt](https://github.com/sourcegraph/zoekt) | `~/work/zoekt` | `main` | Go | 跨多巨型仓库的毫秒级 Trigram 代码搜索引擎 |
| 源码检索与理解 | [ast-grep/ast-grep](https://github.com/ast-grep/ast-grep) | `~/work/ast-grep` | `main` | Rust | Tree-sitter 语法树搜索、重构与自定义静态规则 |
| 源码检索与理解 | [oraios/serena](https://github.com/oraios/serena) | `~/work/serena` | `main` | Python | LSP 语义级代码检索与编辑 MCP（给 Agent 装 IDE 跳转） |
| 知识库与沉淀 | [tobi/qmd](https://github.com/tobi/qmd) | `~/work/qmd` | `main` | TypeScript / Node | 本地 Markdown 混合检索（BM25 + 向量 + 本地 Rerank + MCP） |
| 知识库与沉淀 | [Graphify-Labs/graphify](https://github.com/Graphify-Labs/graphify) | `~/work/graphify` | `v8` | Python | 将代码、文档、Schema、PDF 构建为确定性知识图谱 |
| 任务与记忆闭环 | [kenn-io/kata](https://github.com/kenn-io/kata) | `~/work/kata` | `main` | Go + Web | 本地优先 Agent 任务账本，与 `roborev` 同生态原生联动 |
| 任务与记忆闭环 | [steveyegge/beads](https://github.com/steveyegge/beads) | `~/work/beads` | `main` | Go | Git 原生分布式 Issue 依赖图（SQLite + `.beads/issues.jsonl`） |
| 版本控制与日常流 | [jj-vcs/jj](https://github.com/jj-vcs/jj) | `~/work/jj` | `main` | Rust | 兼容 Git 的新一代 VCS，极适合多 Agent 并行试错与回溯 |
| 版本控制与日常流 | [Wilfred/difftastic](https://github.com/Wilfred/difftastic) | `~/work/difftastic` | `master` | Rust | 语法树语义 Diff，过滤格式噪音，适合复核 AI 重构代码 |
| 版本控制与日常流 | [atuinsh/atuin](https://github.com/atuinsh/atuin) | `~/work/atuin` | `main` | Rust | SQLite 驱动的本地 Shell 历史库（目录/耗时/退出码检索） |
| 性能剖析与实证 | [mstange/samply](https://github.com/mstange/samply) | `~/work/samply` | `main` | Rust | 命令行采样 Profiler，一键在浏览器打开 Firefox Profiler 火焰图 |
| 性能剖析与实证 | [sharkdp/hyperfine](https://github.com/sharkdp/hyperfine) | `~/work/hyperfine` | `master` | Rust | 统计学严谨的命令行 Benchmark 工具（warmup / 显著性 / 导出表格） |

### 本机编译前置检查

- **Go (`1.27.4`)**：可直接编译 `zoekt`、`kata`、`beads`。
- **Node (`>=22`) / Bun**：可直接构建 `qmd`（含原生 `better-sqlite3`、`node-llama-cpp`、`sqlite-vec`）。
- **Python (`3.12`) + `uv`**：可直接以 `uv tool install -e .` 安装 `serena`、`graphify`。
- **Rust（当前若为 `1.94.x`）**：
  - 可直接编译：`ast-grep`（MSRV `1.90`）、`difftastic`（MSRV `1.85`）、`samply`。
  - 需先 `rustup update stable` 后编译：`atuin`（MSRV `1.95`）、`hyperfine`（MSRV `1.97`）、`jj`（MSRV `1.97.1`）。

---

## 一、源码检索与深度理解（优先推荐）

### 1. `zoekt` — 跨数十个系统源码的毫秒级本地搜索引擎
- **源码**：`~/work/zoekt`（`https://github.com/sourcegraph/zoekt`）
- **核心价值**：基于 trigram 倒排索引，为本地 `~/work` 下的 ClickHouse、StarRocks、Doris、DuckDB、DataFusion、Linux、JDK、vLLM 等巨型仓库建立统一索引后，可毫秒级跨库做正则/文件/语言/符号搜索，极适合**横向对比不同内核的同一机制实现**（如 HashJoin、Planner、Memory Pool）。
- **源码构建与快速试用**：
  ```bash
  cd ~/work/zoekt
  go install ./cmd/zoekt-git-index ./cmd/zoekt-webserver ./cmd/zoekt

  # 为指定仓库建索引（索引默认写入 ~/.zoekt）
  zoekt-git-index ~/work/duckdb
  zoekt-git-index ~/work/datafusion

  # 启动本地 Web 检索服务
  zoekt-webserver -listen 127.0.0.1:6070
  ```

### 2. `ast-grep` — 语法树级代码搜索、重构与静态规则
- **源码**：`~/work/ast-grep`（`https://github.com/ast-grep/ast-grep`）
- **核心价值**：用代码模式而非脆弱的正则去匹配 AST，能精准定位锁顺序、错误吞没、特定 API 调用模式，并把排查经验沉淀成 `.yml` 规则供日常开发或 CI 自动检查。
- **源码构建**：
  ```bash
  cd ~/work/ast-grep
  cargo install --path crates/cli --locked
  ```
- **注意**：Linux 系统自带 `/usr/bin/sg`（切换用户组命令），调用时建议显式使用 `ast-grep` 或确认 `~/.cargo/bin` 在 `/usr/bin` 之前。

### 3. `serena` — 基于 LSP 的语义级代码理解 MCP
- **源码**：`~/work/serena`（`https://github.com/oraios/serena`）
- **核心价值**：通过 Language Server 给 Claude Code / Codex 提供符号级定义、引用、调用链检索和精确局部编辑，避免在百万行仓库里反复 `grep` 与整文件读取，大幅提升理解准确率并节省 token。
- **源码安装**：
  ```bash
  cd ~/work/serena
  uv tool install -e .
  ```

---

## 二、个人知识库与技术沉淀（优先推荐）

### 4. `qmd` — 纯本地 Markdown 混合检索引擎（BM25 + 向量 + Rerank）
- **源码**：`~/work/qmd`（`https://github.com/tobi/qmd`）
- **完整部署与多 Agent 协同手册**：见 [qmd-setup-and-agent-integration.md](qmd-setup-and-agent-integration.md)（含 WSL2 + RTX 5070 Ti 低资源调优、`better-sqlite3` 构建避坑、`Qwen3-Embedding-0.6B` 配置及 Codex / Agy / Claude 集成）。
- **核心价值**：完全离线运行（SQLite FTS5 + `sqlite-vec` + `node-llama-cpp` 本地 GGUF 模型），为 `xlab/docs`、`personal-knowledge-lab`、架构文档与复盘笔记提供高质量混合检索，并通过统一 Skill（零常驻）或按需共享 HTTP MCP 让 Coding Agent 查阅历史沉淀。
- **源码构建与安装**（优先 Bun）：
  ```bash
  cd ~/work/qmd
  NODE_GYP=$(find ~/.nvm/versions/node/$(node -v) -name "node-gyp.js" | head -n 1)
  npm_config_node_gyp="$NODE_GYP" PYTHON=/usr/bin/python3 bun install
  bun run build && bun link
  ln -sf ~/.bun/bin/qmd ~/.local/bin/qmd
  ```
- **低资源典型用法**：
  ```bash
  qmd update
  QMD_EMBED_PARALLELISM=2 qmd embed --max-batch-mb 64 --max-docs-per-batch 50
  qmd search "优化器 CBO" -n 5
  qmd query --no-rerank -n 5 $'intent: 查找 CBO 优化器分析\nlex: CBO Nereids\nvec: 数据库查询优化器代价估算与执行计划枚举'
  ```

### 5. `graphify` — 代码 + 文档 + Schema + PDF 的本地知识图谱
- **源码**：`~/work/graphify`（`https://github.com/Graphify-Labs/graphify`）
- **核心价值**：通过确定性 AST 解析将仓库代码与文档/PDF/SQL Schema 构造成图结构，保留模块与概念之间的拓扑依赖，可作为 MCP（`graphify-mcp`）或 Agent Skill 使用，适合系统级源码啃读。
- **源码安装**：
  ```bash
  cd ~/work/graphify
  uv tool install -e .
  ```

---

## 三、任务账本与 Agent 记忆闭环

### 6. `kata` — 本地优先的 Agent 任务账本（与 `roborev` 同生态）
- **源码**：`~/work/kata`（`https://github.com/kenn-io/kata`）
- **核心价值**：本地守护进程 + Unix Socket（毫秒级延迟），专为 Agent 内循环设计的任务状态机与证据账本。与 `roborev` 原生集成：评审失败可自动生成 `kata` 任务，评审时也可通过 `kata_context` 读取任务背景。
- **源码构建**：
  ```bash
  cd ~/work/kata
  make install   # 构建内嵌 Web UI 并安装 kata
  # 如仅需纯 CLI/TUI：go install ./cmd/kata
  ```

### 7. `beads`（`bd`）— Git 原生分布式 Issue 依赖图
- **源码**：`~/work/beads`（`https://github.com/steveyegge/beads`）
- **核心价值**：将结构化任务和 DAG 依赖存在本地 SQLite，并导出可被 Git 追踪的 `.beads/issues.jsonl`，让长周期、多会话的复杂重构任务始终保持清晰上下文；同样支持作为 `roborev` 的评审事件钩子目标。
- **源码构建**：
  ```bash
  cd ~/work/beads
  go install ./cmd/bd
  ```

---

## 四、版本控制、语义 Diff 与 Shell 经验沉淀

### 8. `difftastic`（`difft`）— 语法树级语义 Diff
- **源码**：`~/work/difftastic`（`https://github.com/Wilfred/difftastic`）
- **核心价值**：按 Tree-sitter AST 比对代码变更，忽略纯格式化/重排噪音；配合 `roborev` 复核 AI 生成的大段修改时，一眼看出真正的逻辑变更。
- **源码构建与配置**：
  ```bash
  cd ~/work/difftastic
  cargo install --path . --locked

  # 临时使用：GIT_EXTERNAL_DIFF=difft git diff
  # 或配置别名：git config --global alias.dft "-c diff.external=difft diff"
  ```

### 9. `jj`（Jujutsu）— 兼容 Git 的下一代版本控制
- **源码**：`~/work/jj`（`https://github.com/jj-vcs/jj`）
- **核心价值**：无需 `git stash`，工作区改动天然是一个匿名提交，支持对多分支/多方案并行试验、随时 `split`/`squash`/`rebase`，并自带完整操作日志（`jj op log` / `jj undo`），非常适合多 Agent 探索式开发。
- **源码构建**（需 Rust `>= 1.97.1`）：
  ```bash
  rustup update stable
  cd ~/work/jj
  cargo install --path cli --locked
  ```

### 10. `atuin` — SQLite 驱动的本地 Shell 历史引擎
- **源码**：`~/work/atuin`（`https://github.com/atuinsh/atuin`）
- **核心价值**：记录每条命令的执行目录、耗时、退出码和主机环境，支持模糊搜索与按项目过滤；长期积累下来就是个人编译/压测/排障命令知识库（可纯本地离线使用，无需开启云同步）。
- **源码构建**（需 Rust `>= 1.95.0`）：
  ```bash
  rustup update stable
  cd ~/work/atuin
  cargo install --path crates/atuin --locked
  ```

---

## 五、系统级性能剖析与量化实证

### 11. `samply` — 一键浏览器火焰图采样 Profiler
- **源码**：`~/work/samply`（`https://github.com/mstange/samply`）
- **核心价值**：一条命令 `samply record ./binary [args]` 采集性能数据并直接启动本地 Firefox Profiler 界面，查看火焰图、调用树与源码行级热点；对 C++/Rust/Go 系统调优极顺手。
- **源码构建**：
  ```bash
  cd ~/work/samply
  cargo install --path samply --locked
  ```

### 12. `hyperfine` — 统计学严谨的命令行 Benchmark 工具
- **源码**：`~/work/hyperfine`（`https://github.com/sharkdp/hyperfine`）
- **核心价值**：支持 warmup、异常值检测、参数扫描（`--parameter-scan`）与一键导出 Markdown 对比表，配合 `samply` 构成“改代码 → 统计验证 → 看火焰图”的硬核性能闭环。
- **源码构建**（需 Rust `>= 1.97.0`）：
  ```bash
  rustup update stable
  cd ~/work/hyperfine
  cargo install --path . --locked
  ```

---

## 推荐分阶段试用路线

避免一次性引入过多工具造成维护负担，建议按价值密度分 3 批逐步接入：

1. **第一批（立竿见影）**：`zoekt`（跨大库源码搜索）+ `qmd`（索引 `xlab/docs` 并接入 Agent MCP）+ `difftastic`（配合 `roborev` 做语义代码审阅）。
2. **第二批（工程闭环深化）**：`ast-grep`（沉淀静态规则）+ `samply` / `hyperfine`（性能实证闭环）+ `kata` 或 `beads`（接通 `roborev` 任务流）。
3. **第三批（工作流升级）**：`serena`（LSP MCP 辅助大仓库改造）+ `jj`（多方案并行实验）+ `atuin`（Shell 历史沉淀）+ `graphify`（跨文档/代码图谱）。

---

## 工具效果论证框架（基线对照 + 7 天淘汰制）

避免凭“刚装完的新鲜感”判断工具好坏。遵循 **控制变量（每次只引入 1~2 个）→ 最小对照实验 → 7 天硬指标淘汰** 的闭环，并以本机已有的 `agentsview`（会话轮次 / Token / 耗时）和 `roborev report`（评审统计与成本）作为客观数据源。

### 1. 分品类对照实验与量化指标

| 工具品类 | 代表工具 | 最小对照实验（Baseline vs Treatment） | 核心量化指标 |
| --- | --- | --- | --- |
| **源码检索** | `zoekt`、`ast-grep`、`serena` | 选 5 个真实跨库/大库定位题（如对比 DuckDB / StarRocks / DataFusion 同类算子），对比 `rg`/盲搜 vs 新工具 | ① 首命中耗时（可用 `hyperfine` 测）<br>② `agentsview` 同类任务 Input Tokens 与 tool-call 轮次降幅<br>③ 误匹配噪音率 |
| **知识检索** | `qmd`、`graphify` | 从 `xlab/docs` 挑 10 个已沉淀过结论的历史问题，对比不挂 vs 挂 MCP 检索 | ① Top-3 原笔记召回率（目标 ≥ 80%）<br>② 零手工粘贴即可复用历史结论的比例<br>③ 离线检索延迟 |
| **评审与 Diff** | `roborev`、`difftastic` | 连续 20~30 个真实 commit 标注 `high/medium` finding（`Fix`/`Decline`/`Invalid`）；3 个重构 commit 对比 `git diff` vs `git dft` | ① 信噪比 `Fix / Total` ≥ 60%（`roborev export reviews`）<br>② 事后 `fix:` 补丁提交占比变化<br>③ `roborev report cost` vs 拦截真缺陷 ROI |
| **任务与性能** | `kata`、`beads`、`samply`、`hyperfine` | 跨 2 天以上的多会话功能测上下文恢复；性能改动对比“凭直觉优化” vs “先看火焰图再优化” | ① 新会话恢复上下文轮数与漏项次数<br>② `hyperfine` 统计加速比与方差（是否砍掉了伪优化） |

### 2. “学习深度”是否提升的 3 个可核查代理指标

1. **一手源码引用密度**：新写的系统剖析笔记（`xlab/docs/systems/`）中，能实际核对并引用 2~3 个主流系统源码路径与数据结构差异的比例是否显著上升。
2. **实证数据占比**：新写的设计方案（`xlab/docs/design/`）中，结论附带火焰图热点或 `hyperfine` 均值/标准差实测数据的比例是否提升。
3. **经验资产固化率**：踩过的坑转化为可执行防线的数量——写入 `REVIEW.md`（由 `roborev` 拦截）、写成 `ast-grep` 静态规则，或在 `xlab/docs` 沉淀后被 `qmd` 实际检出复用 ≥ 1 次。

### 3. 7 天去留评估标准

| 检验维度 | 保留标准 | 淘汰 / 降级为按需信号 |
| --- | --- | --- |
| **自然使用频次** | 7 天内主动调用 **≥ 3 次**（查 shell 历史 / `agentsview`） | 仅安装当天跑过 demo，之后再未触发 |
| **净时间 / Token 收益** | 省下的时间与 Token > 建索引 + 配规则 + 清误报开销 | 维护工具本身或处理误报的耗时反向消耗心流 |
| **缺失感测试** | 停用 1 天明显觉得“少了件顺手兵器” | 停用一周毫无察觉 |

### 4. 实测评估记录表

> EL7 / glibc 2.17 Linux 开发环境上的 16 项工具完整安装、避坑与自动化 7 天频次监控见 [el7-llm-dev-tools-setup-and-ops-monitoring.md](el7-llm-dev-tools-setup-and-ops-monitoring.md)。

| 工具 | 启用日期 | 7 天调用次数 | 对照实验结果（耗时 / Token / 命中率） | 维护成本（RAM / 磁盘 / 误报） | 结论（保留 / 按需 / 淘汰） | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `roborev` | 2026-12-05 | 接入本地 `dev-ops` 实时统计 | 待统计（`make tools-status` & `roborev report summary`） | ~75 MiB daemon | 试用中 | 已覆盖主仓及全部 linked worktree |
| `zoekt` + `zk` | 2026-12-06 | 接入本地 `dev-ops` 实时统计 | 符号查询 `0.0ms`（2,635 文件 / 26,117 符号） | ~62 MiB / 42 MiB 分片 | 试用中 | `127.0.0.1:6070`，`ionice/nice` 低优常驻 |
| `qmd` | 2026-12-06 | 接入本地 `dev-ops` 实时统计 | BM25 索引 `xlab` + `ops`（120 篇，8.1 MiB） | 0 MiB 常驻 | 试用中 | `bun:sqlite` 零常驻 |
| `difftastic` + `difft-json` | 2026-12-06 | 接入本地 `dev-ops` 实时统计 | `--summary` / `--check-only` 实测通过 | 0 MiB 常驻 | 试用中 | 已配安全别名 `git dft`/`dshow`/`dlog` |
| `ast-grep` / `yq` / `fd` / `kata` | 2026-12-07 | 接入本地 `dev-ops` 实时统计 | 待观察（7 天 `make tools-status` 复盘） | 0 MiB 常驻 | 试用中 | 第一梯队（EL7 / glibc 2.17 源码编译通过） |
| `hyperfine` / `serena` / `scc` / `fzf` | 2026-12-07 | 接入本地 `dev-ops` 实时统计 | 待观察（7 天 `make tools-status` 复盘） | 0 MiB 常驻（`serena` 按需单仓） | 试用中 | 第二梯队（`serena` 借 conda `libjpeg-turbo` 编译） |
