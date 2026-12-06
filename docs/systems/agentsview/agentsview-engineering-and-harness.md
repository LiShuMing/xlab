# AgentsView 工程治理、性能门禁与 Agent 可观测性经验沉淀

> 源码锚定基线：`kenn-io/agentsview` `main`（`44606e49`，`v0.48.0+`，2026-12-02）。
> 配套架构与存储笔记：[agentsview-architecture-and-storage.md](agentsview-architecture-and-storage.md)。

AgentsView 在高强度人机协同开发下（单月 700+ commits、80+ 个 `internal/` 子包、530+ 个解析器文件）仍能维持低回归率和清晰的边界，很大程度上源于一套可迁移到任意软件项目的**工程治理（Harness Engineering）与可观测性方法论**。

---

## 1. AI-Native 仓库治理：让规范可路由、可验证、无歧义

### 1.1 路由式 `AGENTS.md` 而非巨型说明书

- **问题**：把所有规则塞进单个 `AGENTS.md` / `CLAUDE.md` 会膨胀上下文、稀释注意力，导致 Agent 忽略关键约束。
- **做法**（`AGENTS.md`）：主文件只保留全局底线与一张**任务路由表（Task Routes）**，按修改路径或任务类型强制路由到对应专项指南：
  - 存储/数据库/同步优化 → `docs/agents/storage.md`
  - 监听/轮询/后台内存 → `docs/agents/background-work.md`
  - 构建/CI/依赖 → `docs/agents/build.md`
  - 测试与测试工具 → `docs/agents/testing.md`
  - 前端控件与样式 → `frontend/AGENTS.md` + `DESIGN.md`
- **文档所有权（Single Owner）**：每条事实只由一个权威文档维护，其余位置只写链接，杜绝“同一条规则在 4 份文档里逐渐漂移”。

### 1.2 统一领域语言（`CONTEXT.md`）与禁用词表

在 `CONTEXT.md` 中显式给出核心概念的精确定义与 `_Avoid_` 禁用同义词，例如：
- 定义 `Source Agents View`（`_Avoid_: Writable archive`）、`Folder suggestion`（`_Avoid_: Candidate, suggested folder`）、`Project correction`（`_Avoid_: Add folder, move folder`）。
- **工程收益**：在多人 + 多 Agent 并行开发同一代码库时，统一 API 字段名、UI 文案、日志术语和设计文档措辞，显著减少概念错配。

### 1.3 用硬机器门禁替代“口头规范”

凡是重要约束，几乎都配上了自动化检查：

| 风险类别 | 机器门禁机制 | 仓库锚点 |
| --- | --- | --- |
| 空指针与 Context 泄漏 | 自定义 `golangci-lint` 插件集成 **NilAway** + `noctx` / `fatcontext` / `lostcancel` | `.custom-gcl.yml`、`Makefile` |
| API 契约静默破坏 | Huma OpenAPI 生成 + API 版本基线对比门禁（`test-api-version`） | `openapi.yaml`、`Makefile` |
| 历史数据解析静默回归 | 语料解析输出摘要（data-version output digests）快照校验 | `internal/parser/testdata/` |
| SQL Schema 风格漂移 | 固定工具链 `tools/go.mod` 运行 `kennlint sql` / `kennlint config` | `tools/go.mod` |
| 前端类型与无障碍退化 | Vite+ 类型感知 lint 禁用 `any` + Playwright `axe` WCAG 2.2 AA 路由检查 | `PRODUCT.md`、`frontend/e2e/` |
| PR 范围膨胀与死代码 | 明确要求“先在真实数据跑过、无调用者的选项/开关一律不加” | `AGENTS.md` |

---

## 2. 性能工程方法论：用“确定性工作量不变量”守住复杂度

来自 `docs/internal/performance-gates.md` 与 `docs/agents/background-work.md` 的三条高价值经验：

### 2.1 断言“工作量次数”，而非在 CI 里拼墙钟时间

CI 机器负载波动大，基于耗时的性能回归门禁要么误报频发、要么被迫放宽阈值失去意义。AgentsView 的解法是把每次踩过的复杂度退化写成**确定性工作量计数测试**（纳入常规 `make test`）：

- **零重复写入不变量**：`TestWarmFullSyncDoesNoBulkWriteWork`（`internal/sync/perf_invariant_test.go`）通过 `Engine.PhaseStats()` 断言对未变归档做二次全量同步时，bulk write 批次数必须为 `0`。
- **零误触发索引不变量**：`TestDialogueFTSTriggerSync`（`internal/db/dialogue_test.go`）断言更新元数据不产生任何 FTS 索引写入。
- **防抖与增量缩放不变量**：`TestWriteIncrementalDebouncesSignalRecompute` 验证流式追加不会每行都触发 `O(history)` 的全量信号重算；基数缩放测试对比小归档与大归档，验证单事件开销不随总归档增长。
- **SQL 复用不变量**：`TestRepositoryProjectImportsReuseSQL` 直接统计热导入期间 SQLite 语句编译准备次数。

### 2.2 独立合成压测器 + 统计学对比工具

- **`cmd/perfsim`**：可复现的大规模合成数据生成器与压测驱动（支持冷导入、稳态同步、9 万级会话追加增长），避免拿开发者个人真实数据做基准。
- **`cmd/benchgate`**：固定样本数（`count >= 5`）与固定迭代次数（避免随时间增长改变 fixture 规模），用统计显著性检定对比优化前后的 benchmark 文本。

### 2.3 常驻服务内存诊断纪律

- 明确区分 **RSS** 与 **Live Heap / Dirty Memory**：仅凭 RSS 无法证明内存泄漏（包含可回收的干净文件映射页）；诊断需结合 Go alloc/CPU profile、强制 GC 后堆大小以及操作系统脏页指标（Linux/Windows 堆与分配指标、macOS `vmmap` physical footprint）。
- 对单进程内存目标设清晰基线（被动常驻保持在几百 MB 量级，持续上涨即视作回归）。

---

## 3. 测试质量：反“同义反复测试”（Testing Without Tautologies）

仓库内置技能 `.agents/skills/testing-without-tautologies/SKILL.md` 总结了一套专门治理 AI 生成“水测试”的硬规则，非常适合直接移植到其他项目：

1. **第一准入问题**：写或改任何测试前必须回答——*“哪一种真实的生产代码改动会让这条测试失败？”*答不上来就重写。
2. **只断言可观测外部效果**：优先验证 HTTP 响应、SSE 事件、落盘 DB 行、解析结果、CLI 输出与渲染 DOM，避免锁定私有内部字段。
3. **手写预期，禁止用被测代码生成预期**：解析器/转换器测试必须手工编写输入 fixture 和字面量预期输出，禁止运行解析器把输出直接存成 golden。
4. **禁止 Mock 被测主体，优先进程内真实协作者**：SQLite 用真实 `testDB(t)`，HTTP 用 `httptest`，文件用 `t.TempDir()`；只在外部网络、慢依赖或不确定边界处使用 Fake/Mock。
5. **每个失败/边界分支独立构造 Double**：不用一个万能 Fake 同时覆盖成功、超时、格式损坏路径，防止分支写错仍误绿；且断言 Fake 实际收到的参数、调用次数与顺序。

---

## 4. Agent 可观测性、确定性诊断与可信记忆设计

除了传统软件工程，AgentsView 在“如何观测和增强 AI Agent”上也沉淀了很务实的研究与产品范式：

### 4.1 零 LLM 成本的确定性行为信号 + 统计校准

- **确定性摩擦检测（`internal/signals/`、Friction Log）**：不依赖昂贵且不稳定的 LLM-as-a-Judge，而是直接从工具调用序列与对话结构中提取可复现信号：工具重试循环（同参重复执行）、编辑震荡（`edit_churn`）、无用户输入的长循环失控（`iteration_runaway`）、任务中途上下文压缩（`mid_task_compaction`）、开局无结构/短句追问等。
- **用结果指标反向校准信号权重**：通过 `/api/v1/analytics/signals` 的 `calibration` 输出，对比“触发该信号的会话”与“基线会话”的未完成率倍数（`incomplete_lift`）和健康分差值（`avg_score_delta`），用真实历史数据证明哪些行为模式最伤成功率，而不是拍脑袋定规则。

### 4.2 证据可溯源、可重建的记忆架构（Recall）

针对 Agent 长期记忆普遍存在的“幻觉污染、难以纠错、越积越脏”痛点，`docs/recall.md` 与 `docs/internal/recall-extraction.md` 采用了非常克制的工程模型：

- **原始归档是唯一真相源，记忆只是可重建的衍生语料**：允许随算法演进清空并重跑记忆抽取表，绝不污染原始会话归档。
- **每条记忆强制绑定证据与版本代际**：记录 `source_run_id`、来源消息证据链接、不确定性标记与审阅状态（自动抽取需可审核/归档），支持词法 + 向量混合检索并打包成带信任边界的任务简报（`recall brief`）。
- **增量游标与一致性冲突显式暴露**：API/MCP 列表查询支持 `updated_since` 游标遍历；若分页期间发生写入直接返回 `HTTP 409`，由客户端从头安全重试，避免静默漏数。

### 4.3 外部代码借鉴的“决策溯源文档”范式

在 `docs/internal/` 中对 `jilog`、`pando`、`episodic-memory` 的适配文档（如 `jilog-adaptation.md`、`pando-adaptation.md`）统一固定了四段式结构：**Kept（保留了什么） / Changed（改了什么） / Dropped（砍了什么及原因） / Additions（新增了什么） + 原项目 Commit 与 License 声明**。这让后续维护者一眼看懂每一处差异的设计意图，极易复用于自己的研发文档体系。

---

## 5. 迁移到自建项目的最小落地清单

如果你希望在自己的项目（含多 Agent 协作研发仓库）中直接复用这套经验，可以按收益从高到低分三步落地：

1. **治理与测试底线（1 天可落地）**
   - 建立精简的根 `AGENTS.md`（任务路由表 + 提交/安全底线）+ 1 页 `CONTEXT.md` 统一核心术语与禁用词；
   - 引入“反同义反复测试”规则到评审检查单或项目 Skill 中，禁止用被测逻辑生成预期；
   - 把格式、静态分析、OpenAPI/Schema 契约检查固化到单一 `Makefile` 入口与 CI 门禁。
2. **性能与可靠性防线（核心路径补齐）**
   - 识别系统中可能从 `O(delta)` 退化成 `O(total)` 的路径（同步、索引、缓存刷新、定时轮询），各补 1 条**统计工作量次数的确定性测试**；
   - 只要涉及本地数据库或文件监听，补上读写车道隔离与崩溃/截断恢复测试。
3. **AI 工作流可观测闭环（研发提效）**
   - 结合 `agentsview` + `Friction Log` 定期回顾高频工具失败、上下文压缩与重试循环；
   - 把复发环境摩擦（如缺失 CLI 工具、过长命令输出、闲置 Skill 膨胀）直接转化为项目脚本或规范改进。
