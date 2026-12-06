# Zoekt 本地低资源部署与 LLM/Agent 协同指南

> 适用环境：本机 Linux / WSL2（24C / **15 GiB RAM** / 749 GiB SSD），`~/work` 下维护数十个跨语言开源/自研仓库，并与 `agy`、`claude`、`codex` 等多 Coding Agent 协同。
> 关联文档：[local-dev-tools.md](local-dev-tools.md)

---

## 1. 定位与工具分工边界

Zoekt（`github.com/sourcegraph/zoekt`）是基于 **Positional Trigram 倒排索引 + Universal Ctags 符号提取 + `mmap` 零拷贝** 的本地代码搜索引擎。在日常开发与 LLM 工作流中，它与本机其他工具形成互补分工：

| 层级 | 工具 | 最佳职责 | 边界 / 注意 |
| --- | --- | --- | --- |
| **L1 跨仓宏观定位** | **Zoekt (`zk`)** | 跨多仓毫秒级全文/正则/符号定义（`sym:`）定位、多引擎源码对照、BM25 召回、写前找内部范例 | 索引 Git 已提交快照，不反映未 commit 的脏改动 |
| **L2 当前仓实时搜索** | `rg` / `git grep` | 当前活跃 repo 或 `~/worktree/...` 的未提交修改实时检索 | 跨多个百万行大仓较慢，无符号排序 |
| **L3 语法树结构匹配** | `ast-grep` | Zoekt 缩窄候选文件后，按 AST 模式精确匹配与批量重构 | 不适合海量跨仓盲扫 |
| **L4 精确语义/知识库** | `serena` / `gopls` / `qmd` | 类型级引用、调用链、精准重命名（LSP）；Markdown 知识库检索（`qmd`） | 启动与内存开销大，聚焦单仓使用 |

---

## 2. 本机低资源部署架构（总览）

为兼顾 **毫秒级响应** 与 **15 GiB 内存不挤压 Agent/常驻服务**，本机落地采用以下组件布局：

| 组件 | 路径 | 职责与资源约束 |
| --- | --- | --- |
| Zoekt 核心二进制 | `~/go/bin/zoekt*` | `zoekt`、`zoekt-git-index`、`zoekt-local-sync`、`zoekt-webserver`、`zoekt-merge-index` |
| 符号解析器软链 | `~/.local/bin/universal-ctags` | 指向 `~/.local/bin/ctags`（Universal Ctags 5.9.0，含 `+interactive/+json/+sandbox`） |
| 索引仓库清单 | `~/.config/zoekt/repos.txt` | 白名单管理要索引的 Git 仓库，避免误扫 `~/work/go` 和 `~/worktree` |
| 增量同步脚本 | `~/.local/bin/zoekt-sync-local` | `nice -n 10 ionice -c 3` + `-parallelism 2` + `-submodules=false` + `-require_ctags` |
| 索引分片目录 | `~/.zoekt/*.zoekt` | 不可变分片文件（约 3× 源码体积），`zoekt-webserver` 通过 `fsnotify` 自动热加载 |
| 常驻检索服务 | `~/.config/systemd/user/zoekt-webserver.service` | 仅监听 `127.0.0.1:6070`，`-rpc -print`，`GOGC=50`、`GOMEMLIMIT=400MiB`、`MemoryHigh=512M`、`MemoryMax=1G`、`CPUQuota=100%` |
| LLM/人机统一 CLI | `~/.local/bin/zk` | 直连 `/api/search`，默认 `ChunkMatches` + 行号 + 上下文行 + 超长行截断，支持 `--bm25` / `--json` / 离线回退 |
| 多 Agent 共享 Skill | `~/.agents/skills/zoekt-search/SKILL.md` | 单一真相源，软链到 `~/.claude/skills/zoekt-search` 和 `~/.codex/skills/zoekt-search` |

---

## 3. 从零复现的安装流程

### 3.1 编译安装 Zoekt 工具集

`~/work/zoekt/go.mod` 指定了 `go 1.26.0` 和 `toolchain go1.27.3`。使用 `GOTOOLCHAIN=local` 可直接复用本机 `~/work/go/bin/go`（Go 1.26.2），避免额外下载工具链：

```bash
cd ~/work/zoekt
GOTOOLCHAIN=local go install \
  ./cmd/zoekt \
  ./cmd/zoekt-git-index \
  ./cmd/zoekt-local-sync \
  ./cmd/zoekt-webserver \
  ./cmd/zoekt-merge-index
```

### 3.2 修复 Universal Ctags 发现路径（关键踩坑点）

> **踩坑记录**：Zoekt 源码（`index/builder.go` `checkCTags()`）只查找 `CTAGS_COMMAND` 环境变量或名为 **`universal-ctags`** 的可执行文件，不会自动查找 `ctags`；如果不加 `-require_ctags`，缺失时会**静默跳过符号索引**，导致所有 `sym:` 查询返回 0 条结果。

本机 `~/.local/bin/ctags` 本身已是编译了 `+interactive +json +sandbox` 的 Universal Ctags 5.9.0，补一条软链即可解锁完整符号索引：

```bash
ln -sfn ~/.local/bin/ctags ~/.local/bin/universal-ctags
universal-ctags --list-features | grep -E 'interactive|json'
```

### 3.3 配置仓库白名单并执行低资源增量索引

1. 维护仓库白名单 `~/.config/zoekt/repos.txt`（一行一个 Git 仓库绝对路径，`#` 注释）。
   - **不要**直接把整个 `~/work` 传给 `zoekt-local-sync`：`~/work/go` 是非 Git 工具链目录会被整树遍历；
   - **不要**把 `~/worktree` 加入索引：临时 Agent worktree 会制造大量重复噪音。
2. 预览与执行增量同步（脚本内置 `nice -n 10 ionice -c 3`、`-parallelism 2`、`-submodules=false`、`-require_ctags`）：

```bash
zoekt-sync-local            # 默认 dry-run 预览，不写磁盘
zoekt-sync-local --apply    # 执行增量索引（未变更 commit 自动跳过）
zoekt-sync-local --list     # 查看当前已索引仓库
```

> **说明（Git 2.43 日志提示）**：建索引时可能看到 `WARN git cat-file does not support --filter, using go-git`，原因是本机 Git 2.43.0 尚不支持 `cat-file --filter`，Zoekt 会自动安全回退到 `go-git` 读取 blob，不影响索引正确性。

### 3.4 启用带 cgroup 内存护栏的 `systemd --user` 服务

服务单元位于 `~/.config/systemd/user/zoekt-webserver.service`：

```ini
[Unit]
Description=Zoekt Local Code Search Webserver (Low-Resource)
After=default.target

[Service]
Type=simple
Environment="PATH=%h/.local/bin:%h/go/bin:%h/work/go/bin:/usr/local/bin:/usr/bin:/bin"
Environment="GOGC=50"
Environment="GOMEMLIMIT=400MiB"
ExecStart=%h/go/bin/zoekt-webserver -listen 127.0.0.1:6070 -index %h/.zoekt -rpc -print
Restart=on-failure
RestartSec=3

Nice=10
IOSchedulingClass=idle
CPUQuota=100%
MemoryHigh=512M
MemoryMax=1G

[Install]
WantedBy=default.target
```

启停与状态检查：

```bash
systemctl --user daemon-reload
systemctl --user enable --now zoekt-webserver.service
systemctl --user status zoekt-webserver.service --no-pager
```

- 浏览器 Web UI：`http://127.0.0.1:6070`（因启用 `-print` 支持直接点击查看本地源码）
- JSON RPC API：`POST http://127.0.0.1:6070/api/search` 与 `/api/list`
- 索引更新后**无需重启**，`zoekt-webserver` 通过 `fsnotify` 自动热加载新分片并释放旧分片。

---

## 4. 与 LLM / Agent（`codex` / `agy` / `claude`）协同方案

### 4.1 统一入口 `~/.local/bin/zk`

直接调冷启动 `zoekt` CLI 每次都要重新 `open + mmap` 全部分片；`zk` 直连常驻的 `127.0.0.1:6070/api/search`，并专门针对 LLM 上下文窗口做了优化：

- **默认启用 `ChunkMatches: true`**：把相邻命中和上下文行合并为**不重叠的连续代码块**，附带精确 `L<start>-L<end>` 行号和符号类型（如 `sym=[NewSearcher(func)]`），Agent 可直接按行号局部 `read_file`。
- **支持 `--bm25`**：开启 Zoekt 的 `UseBM25Scoring`，把多关键词 `OR` 查询变成毫秒级稀疏 RAG 召回。
- **默认输出护栏**：限制返回文件数（`-n 10`）、单文件块数（`--max-chunks 4`）与超长行截断（`--max-line-len 220`），避免压缩 JS/JSON 撑爆 Agent 上下文。
- **离线回退**：如果 `zoekt-webserver` 未启动，自动回退到冷启动 `zoekt` CLI。

常用命令速查：

```bash
# 查看已索引仓库、文档数与体积
zk --repos

# 精确查符号定义（跨所有已索引仓库）
zk -s 'NewSearcher'

# 跨仓符号横向对比（Partial Evaluation 会直接跳过无关分片）
zk -r '(ast-grep|serena|zoekt)' -s -n 4 -C 1 'Index|Symbol|Matcher'

# 自然语言/多词 OR 语义扩展召回（BM25 排序）
zk --bm25 -n 5 -C 1 'trigram or posting or mmap'

# 极低 Token 探测：只列匹配文件路径与得分
zk -r zoekt -l 'ChunkMatch'

# 供脚本/工具解析的紧凑 JSON
zk --json -n 3 'sym:SearchOptions'
```

### 4.2 多 Agent 共享 Skill（单一真相源）

Skill 定义在 `~/.agents/skills/zoekt-search/SKILL.md`，并通过软链同时对三套 Agent 生效：

```bash
ls -ld \
  ~/.agents/skills/zoekt-search \
  ~/.claude/skills/zoekt-search \
  ~/.codex/skills/zoekt-search
```

- **agy**：原生加载 `~/.agents/skills/zoekt-search`
- **claude**：通过 `~/.claude/skills/zoekt-search -> ~/.agents/skills/zoekt-search` 加载
- **codex**：通过 `~/.codex/skills/zoekt-search -> ~/.agents/skills/zoekt-search` 加载

同时已在 [~/.agents/AGENTS.md](file:///home/lism/.agents/AGENTS.md) 的 `agentops:global-policy:end` 块之外追加了全局检索路由规则（同步生效于 `~/.claude/CLAUDE.md`、`~/.codex/AGENTS.md` 和 `~/work/AGENTS.md`），避免 `agentops` 更新策略时被覆盖。

Skill 约束了 Agent 的高频省 Token 范式：
1. 跨仓探索/架构对比/写前找内部范例/报错定根因时，优先用 `zk --repos` 确认覆盖后执行 `zk -s` / `zk -l` / `zk --bm25`；
2. 拿到 `L<start>-L<end>` 后只做有界范围读取，禁止整文件通读；
3. 涉及当前 worktree 未提交脏代码时切换回 `rg` / `git diff`，涉及精准类型/调用链重构时切换 LSP（`gopls` / `serena`）。

---

## 5. 本机实测数据（2026-12-05 轻量起步集）

首批索引 6 个跨语言仓库（Go / Rust / TypeScript / Python）：`agentops`、`ast-grep`、`orion`、`qmd`、`serena`、`zoekt`：

| 指标 | 实测结果 |
| --- | --- |
| 文件总数 / 提取符号数 | **2,912 文件** / **59,765 符号**（Universal Ctags 全量开启） |
| 全量重建耗时（`-parallelism 2` + `nice/ionice`） | **12.1 秒** |
| 无变更增量同步耗时 | **4.8 秒**（全部跳过） |
| 索引磁盘占用（`~/.zoekt`） | **75 MB**（约 3.0× 原始代码体积） |
| `zoekt-webserver` 常驻内存（systemd cgroup） | **27.4 MiB**（峰值 27.8 MiB；上限 `high=512M / max=1G`） |
| 符号查询延迟（`zk -s 'NewSearcher'`） | **0.4 ms** |
| 跨仓多符号正则延迟（`r:(ast-grep\|serena\|zoekt) sym:...`） | **20.4 ms**（仅扫描 3/6 分片） |

---

## 6. 按需扩容与运维建议

### 6.1 逐步加入大型仓库（DuckDB / DataFusion / ClickHouse / StarRocks / vLLM / Linux）

1. 编辑 `~/.config/zoekt/repos.txt`，每次取消注释 1~3 个仓库；
2. 先 `zoekt-sync-local` 预览，再 `zoekt-sync-local --apply` 增量同步（建议大仓保持 `-parallelism 2`，必要时 `ZOEKT_PARALLELISM=1`）；
3. 当已索引源码总量超过 1 GiB（如同时纳入 ClickHouse / Doris / StarRocks / Linux / JDK）时，按需放宽 `zoekt-webserver.service` 护栏：
   - 将 `MemoryHigh=512M` / `MemoryMax=1G` 调整为 `MemoryHigh=2G` / `MemoryMax=4G`；
   - 查询时养成带 `r:` 前缀的习惯，借助分片级 Partial Evaluation 避免把无关大仓的 `mmap` 页换入内存。
4. 若某仓库不再需要，从 `repos.txt` 注释/删除后重新运行 `zoekt-sync-local --apply`，旧分片会自动清理。

### 6.2 多小仓分片合并（可选）

若后续纳入几十个小型仓库、导致 `~/.zoekt` 出现大量小 `.zoekt` 文件，可用 `zoekt-merge-index` 合并为 Compound Shard，降低文件描述符与 `mmap` 映射开销。

### 6.3 常用排障命令

```bash
# 查看服务实时日志
journalctl --user -u zoekt-webserver.service -n 50 --no-pager

# 检查服务实际内存与进程优先级
systemctl --user status zoekt-webserver.service --no-pager
ps -o pid,rss,vsz,ni,cmd -p "$(systemctl --user show -p MainPID --value zoekt-webserver.service)"

# 强制重建单个仓库（例如切换 branches 或修复 ctags 后）
rm -f ~/.zoekt/<repo>_v16.*.zoekt && zoekt-sync-local --apply
```
