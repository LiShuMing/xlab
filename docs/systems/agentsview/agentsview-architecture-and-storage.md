# AgentsView 架构剖析：Local-First SQLite、增量同步与多后端检索

> 源码锚定基线：`kenn-io/agentsview` `main`（`44606e49`，`v0.48.0+`，2026-12-02）。
> 配套工程治理与研究笔记：[agentsview-engineering-and-harness.md](agentsview-engineering-and-harness.md)。

## 1. 核心定位与设计取舍

AgentsView 是面向多 AI Coding Agent 场景的 **Local-First（本地优先）会话归档、全文/语义检索与成本观测系统**。其架构演进中最核心的工程取舍可以概括为三条：

1. **SQLite 是权威持久化档案，而非可丢弃缓存**：允许原始 Agent 日志文件被清理或轮转，归档库不得因版本升级被删库重建（`docs/agents/storage.md`）。
2. **单进程 Daemon 统一写路径**：Web UI、REST/SSE API、文件监听、周期同步与后台索引共享同一守护进程，从根源消除多进程并发写 SQLite 的锁竞争与状态撕裂。
3. **收敛复制后端，保持读模型契约统一**：远端镜像聚焦 PostgreSQL/CockroachDB 与 ClickHouse（`v0.48.0` 移除 DuckDB 镜像以控制维护面），通过 `internal/readbase` 与 `internal/backendcontract` 约束三套引擎的行为一致性。

---

## 2. 生产级 SQLite 架构实践

在几十 GB 到上百 GB 级单机归档下，AgentsView 对 SQLite 做了大量脱离“玩具用法”的系统级调优（见 `internal/db/` 与 `docs/agents/storage.md`）：

### 2.1 读写隔离与 Bulk Read Lane（`acquireBulkRead`）

- **问题**：Dashboard 聚合、跨月成本统计与全文扫描可能持续数秒，若与侧边栏列表/单会话详情共享连接池，会迅速耗尽读连接并拖垮交互响应。
- **做法**：在 `internal/db/analytics.go` 等重查询入口引入 `acquireBulkRead(ctx)` 信号量车道，最多只允许占用 `readerMaxOpenConns - 1` 条读连接，**硬性为交互式快读保留至少 1 条空闲连接**。
- **使用纪律**：必须在校验输入之后再获取许可；进入外部 I/O（如调用宿主机 git / GitHub 查询）或等待其他批量读之前必须释放许可，防止死锁与车道长期被占。

### 2.2 消除全局内存统计锁与连接级语句缓存

- **关闭 SQLite 全局 `memstatus`**：`internal/db` 在进程初始化打开 SQLite 前全局禁用 SQLite 内存统计。SQLite 默认用**一把全局互斥锁**保护内存统计计数器，所有连接的每次内存分配都会争抢该锁，在高并发读场景下形成显著隐形瓶颈。代价是 `sqlite3_memory_used` 与 `PRAGMA soft_heap_limit` 失效，换取无锁并发分配。
- **每连接 64 条 Prepared Statement 缓存**：写入连接、服务读池（保留最多 4 条连接）、对账临时库与可写向量索引均缓存最多 64 条编译后 SQL，消除高频导入与会话查询的重复 SQL 编译开销；冷只读探测连接保持不缓存。

### 2.3 零丢数据升级与“最新会话优先”的定向重解析

- **全量重建流程**：当解析器或 Schema 需要全量重同步时，不在原库上做破坏性操作，而是：新建临时库 → 同步现有源文件 → **从旧库拷贝源文件已消失的孤儿会话** → 原子替换文件；替换期间暂停新读，重建期间旧库继续可读、写请求返回可重试 `HTTP 503`。
- **定向升级（Scoped Upgrade）不中断可读与倒序重解析**（`internal/sync/engine.go`、`internal/sync/first_import.go`）：
  - 仅影响单一 Agent 解析器的升级，不再阻塞导出与离线报表读取（读取既有行并显式附带 freshness 提示）。
  - 同步引擎按文件修改时间**倒序**重解析，并每提交一个批次即刷新已打开会话，同时跳过版本已对齐的数据库型源二次指纹计算。在 9 万级会话合成压测中，最新会话可见延迟从约 90 分钟降至 ~2 秒。

### 2.4 守卫式索引维护、大对象外置与在线压缩

- **守卫式 FTS5 触发器**：仅当消息文本真正变更时才触发 FTS5 写入；回填 token/cost 元数据或修复覆盖状态时**零 FTS 写入**，避免大文本消息被反复重分词拉长写锁。
- **原生 CJK 分词扩展热插拔与指纹校验**：通过独立的 `simple`/cppjieba 原生动态库提供中文分词与 CJK 字符/短语检索（`scripts/build-simple-fts.sh`），对动态库与全部词典文件做指纹校验；指纹变更时后台原子重建衍生索引 `messages_cjk_fts`，缺失时优雅回退标准 Porter FTS5。
- **内联大对象外置 + 流式在线压缩**：针对工具返回的截图/图片把 SQLite 撑爆的问题，提供预览与外置到同级 `assets/` 目录的能力（`agentsview db migrate --images` 与 Settings UI）；`POST /api/v1/data/compact` 支持 SSE 流式进度推送，通过将压缩副本校验精简为 `quick_check` + 行数核对、安装后跳过重复 `quick_check` 并优先使用 Unix 硬链接，将 25GB+ 大库压缩停写窗口缩短约 2.9 倍。

---

## 3. 增量同步、流式 Checkpoint 与后台调度边界

### 3.1 避免工作量随历史规模退化（`O(delta)` 而非 `O(archive)`）

流式写入的 Coding Agent 日志（如 JSONL）极易在增量监听中退化为 `O(session_history)` 或 `O(archive_size)`（见 `docs/agents/background-work.md` 与 `docs/internal/codex-incremental-streaming-design.md`）：

- **持久化解析 Checkpoint**：全量解析后持久化 `(offset, ordinal, prefix_hash)` 锚点；后续追加仅从 checkpoint 续读增量并原子推进；若检测到文件截断、inode 改写或锚点不匹配，自动放弃 checkpoint 回退到权威全量解析。
- **元数据新鲜度跳过 + 审计兜底**：常规路径按 `stat` 元数据跳过未变文件（append-trust），同时由独立审计路径捕获“尺寸/时间戳未变但内容被原地改写”的极端情况；文件设备号（device number）跨重启变化不得导致无意义的整库重写。
- **事件风暴抑制**：对流式追加的信号重算做防抖（debounce），并避免每次 watcher flush 都向前端广播 SSE 引发仪表盘每秒重拉。

### 3.2 统一调度与降级轮询协调器

- **统一周期调度器（`internal/poller`）**：对外接口与共享资源的定时任务统一建模为 `poller.Job`，启动时静态注册，由调度器统一接管 jitter、尝试前记录 cooldown、封顶退避、`RetryAfterError` 与上下文取消。
- **单所有权降级轮询（`cmd/agentsview/unwatched_poll.go`）**：将无 watcher 覆盖的目录统一收口到单一协调器，按 provider 声明的能力位（`PollMetadataScan`）决定是增量对比元数据还是走目录对账；同时显式区分“归档内恢复（如从回收站还原）”与“文件变更”，调用 `ForgetPollScans` 防止轮询误判文件已应用。

---

## 4. 组合检索与多后端一致性

### 4.1 面向真实查询形态的分层索引

AgentsView 没有押注单一检索手段，而是针对不同查询形态逐层剪枝（`internal/db/search_content.go`、`internal/postgres/search_content.go`）：

| 查询类型 | SQLite 路径 | PostgreSQL / ClickHouse 路径 | 核心收益 |
| --- | --- | --- | --- |
| 英文/词序自由查询 | Porter FTS5 + 精确/全词/部分词分级排序 | 原生 FTS / 跳表索引 | 兼顾自然词序与精确短语优先级 |
| 中文/日韩文查询 | 可选 `simple`/cppjieba `messages_cjk_fts` | 保持后端原生搜索 | 中文按词切分，日韩假名/谚文保序相邻 |
| 工具输入/输出子串 | 专用工具内容子串索引（支持多词） | PostgreSQL Trigram 索引 | 稀有工具输出查询从 ~14s 降至 ~40ms |
| 正则表达式搜索 | 提取正则必现字面量先缩窄候选集再匹配 | 同构必现文本预过滤 | 避免全表逐行跑正则引擎 |
| 语义检索 | `sqlite-vec` 本地/远端向量混合检索 | pgvector `>= 0.8` 混合检索 | 语义召回与关键词检索互为兜底 |

### 4.2 托管原始同步与租户强隔离（`internal/raw*`）

面向团队/托管场景，AgentsView 没有直接把本地 SQLite 同步上云，而是设计了一套**解耦采集与派生**的管线（`docs/hosted-raw-sync.md`）：

```text
原始 Agent 文件 -> 客户端断点续传 (本地 checkpoint + commit receipt)
  -> 服务端保留原始文件 -> 隔离解析进程 -> 单租户 PostgreSQL 投影 -> 服务端向量化
```

关键安全与数据工程设计：
- **单租户单 Schema 永久绑定 + 强制 RLS**：运行时连接启动前强制核验 Schema-Tenant 绑定、行级安全策略、约束与受保护目录，不接受请求动态切换租户。
- **Owner / Runtime 角色硬拆分**：Schema 建表与升级必须走受保护的 owner 连接；日常服务与后台 worker 仅持有最小权限 runtime 角色。
- **不把多维身份揉成一个全局 ID**：在离线换机归档设计（`docs/internal/local-session-archive.md`）中，明确区分 `Source installation ID`、`Artifact origin`、`Hosted tenant/device ID`、`Configured root ID` 与 `Archive ID`，命名空间冲突直接拒绝而非静默合并，杜绝跨机数据污染。

---

## 5. 可直接复用到个人项目的架构 Checklist

- [ ] **本地数据库按“权威档案”而非“缓存”设计**：不删库重建；大升级走临时库构建 + 孤儿数据保留 + 原子切换。
- [ ] **为重分析查询隔离连接车道**：至少预留 1 条连接给交互读，避免大查询拖死 UI/API。
- [ ] **用守卫触发器避免无意义重索引**：元数据更新绝不触发大文本 FTS 重分词。
- [ ] **流式文件同步必带持久化 Checkpoint + 截断回退**：确保常驻守护进程的 CPU/IO 始终是 `O(delta)`。
- [ ] **大二进制/图片尽早外置对象存储或文件目录**：SQLite 只保留元信息与引用，配套在线迁移与压缩通道。
- [ ] **任何正则或子串搜索先做必现字面量 / Trigram 预过滤**：把昂贵匹配限制在极小候选集内。
- [ ] **多源/多机合并时保持身份维度正交**：宁可冲突报错，也不做静默覆盖合并。
