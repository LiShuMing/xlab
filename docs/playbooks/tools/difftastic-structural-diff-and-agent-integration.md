# Difftastic 原理剖析、本机安装与多 Agent（agy/codex/claude）协同指南

> 适用环境：本机 Linux / WSL2（24C / 15 GiB RAM），源码位于 `~/work/difftastic`（v0.73.0），与 `agy`、`claude`、`codex` 三端 Coding Agent 协同使用。
> 关联文档：[local-dev-tools.md](local-dev-tools.md) · [zoekt-local-code-search.md](zoekt-local-code-search.md) · [qmd-setup-and-agent-integration.md](qmd-setup-and-agent-integration.md)

---

## 1. 定位与工具分工边界

Difftastic（`Wilfred/difftastic`，CLI 名 `difft`）是一款基于 **Tree-sitter + 简化语法树 + DAG Dijkstra 最短路径** 的结构化代码 Diff 工具。它把 Diff 从“行文本 LCS”提升到“语法树结构对比”，天然免疫缩进、换行、括号排版等纯格式噪音。

在本机工程与多 Agent 工具链中的分工如下：

| 场景 / 层级 | 推荐工具 | 最佳职责 | 边界 / 注意 |
| --- | --- | --- | --- |
| **补丁与精确行变更** | `git diff` | 生成可 `git apply` 的 Unified Diff、小改动逐行审阅、配合 `roborev` 等审查钩子 | 重缩进/包裹 `if/try`/格式化会产生海量 `-`/`+` 噪音 |
| **人类终端结构化审阅** | `git dft` / `git dshow` / `git dlog` | 终端彩色并排（side-by-side）结构化代码评审 | 依赖 ANSI 颜色突出 token 级差异，不适合非 TTY 管道给 LLM |
| **Agent 结构化 Diff 与闸门** | **`difft-json`**（封装 `difft`） | 大 PR 降噪 Triage（`--summary`）、精确 AST token 变更提取、格式化/重构零语法变更验证（`--check-only --exit-code`）、Merge 冲突解析 | 不做跨函数代码移动检测（move detection），也不做语义等价推理（如变量重命名仍算语法变更） |
| **跨仓搜索 / 模式重构** | `zk`（Zoekt）/ `ast-grep` / `qmd` | 跨仓符号与全文定位（`zk`）、AST 模式匹配批量改写（`ast-grep`）、文档知识库检索（`qmd`） | 与 `difft` 互补：先查改，再审阅验证 |

---

## 2. 核心原理剖析（基于 `~/work/difftastic` 源码）

Difftastic 的完整执行流水线定义在 `src/main.rs`（`diff_file_content`），可分为 5 个阶段：

```text
源码 (LHS, RHS)
  │
  ▼ [1] 语言检测 + Tree-sitter 解析 (src/parse/guess_language.rs, tree_sitter_parser.rs)
具体语法树 CST (含单层子语言嵌套，如 HTML <script>)
  │
  ▼ [2] 降维成 Lossy 简化语法树 (src/parse/syntax.rs)
Syntax::List(open, children, close) / Syntax::Atom(content, kind) + ContentId
  │
  ▼ [3] 预处理剪枝 (src/diff/unchanged.rs + imara-diff Histogram)
拆分出若干小规模 possibly_changed 子树区间
  │
  ▼ [4] DAG 懒展开 + Dijkstra 最短路径 (src/diff/graph.rs, shortest_path.rs)
最小代价语法匹配路径 (触发 byte/parse-error/graph 熔断则降级到 line_parser.rs)
  │
  ▼ [5] 滑块后处理 + 渲染 (src/diff/sliders.rs, src/display/{side_by_side,inline,json}.rs)
Side-by-Side / Inline / JSON 输出
```

### 2.1 Tree-sitter 解析与 Lossy 简化语法树

- **多语言与子语言**：`Cargo.toml` + `build.rs` 静态打包了 60+ Tree-sitter 解析器（124 条语言/扩展名规则），并支持通过 `TreeSitterSubLanguage` 做单层嵌入式子语言解析（例如 HTML 内的 JS/CSS）。
- **统一规约为 `List` 与 `Atom`**（`src/parse/syntax.rs`）：
  - `Syntax::Atom`：叶子 token（标识符、字面量、注释等）。对于字符串插值等容易产生复杂/缺失子节点的语法，通过各语言配置的 `atom_nodes` 强制压平为单个 `Atom`，保证 diff 正确性。
  - `Syntax::List`：把开闭分隔符（`open_content` / `close_content`，如 `(` `)`、`[` `]`、`{` `}`）绑定到列表容器上，而不是当作独立原子节点——避免不同层级的左括号被错误配对。
- **有损（Lossy）等价表示**：`Syntax` 树不保存节点间空白和缩进（仅保留源码 `SingleLineSpan` 用于最终定位展示），并为每个节点预分配全局唯一 `SyntaxId` 与内容顺序编号 `ContentId`（无哈希碰撞）。因此只要 AST 等价，重缩进和重换行在比较阶段完全等价。

### 2.2 预处理剪枝（`src/diff/unchanged.rs`）

直接在整文件语法树上跑图搜索状态空间过大，Difftastic 在构图前先做多轮线性时间剪枝：
1. `shrink_unchanged_at_ends`：剥离首尾完全一致的节点；
2. `split_mostly_unchanged_toplevel` / `split_unchanged`：使用 `imara-diff` 的 **Histogram** 算法（`src/diff/lcs_diff.rs`）按顶层节点 `ContentId` 做锚点切分，将整棵树拆成多个互不干扰的局部 `possibly_changed` 片段分别做最短路。

### 2.3 DAG 图模型与 Dijkstra 最短路径（`src/diff/graph.rs`, `shortest_path.rs`）

- **顶点 `Vertex`**：由 `(lhs_syntax, rhs_syntax, parents)` 构成，其中 `parents` 是用 `bumpalo` arena 分配的持久化分隔符栈 `Stack<EnteredDelimiter>`：
  - `PopBoth((lhs, rhs))`：左右同步进入一对匹配分隔符后，必须同步弹出（防止 `(a b c)` 与 `(a b) c` 被误判为无变更）；
  - `PopEither((lhs_stack, rhs_stack))`：单侧进入新增/删除的嵌套分隔符，允许各自独立弹出；
  - 为防止深度嵌套导致状态爆炸，`allocate_if_new` 对同一 `(lhs, rhs)` 节点对最多保留 2 种括号嵌套状态。
- **边类型与代价权重 `Edge::cost()`**：

| 边类型 | 代价公式 | 设计意图 |
| --- | --- | --- |
| `UnchangedNode` | `1 + min(40, depth_diff) + (200 if 标点)` | 匹配相同节点代价最低；对纯标点（逗号、分号）惩罚 `+200`，确保优先匹配变量名而非标点 |
| `EnterUnchangedDelimiter` | `10 + min(40, depth_diff)` | 鼓励同步进入相同括号/代码块 |
| `NovelAtomLHS/RHS`、`EnterNovelDelimiterLHS/RHS` | `300` | 标记单侧新增/删除节点或单侧进入新分隔符 |
| `ReplacedComment` / `ReplacedString` | `500 + (100 - levenshtein_pct)` | 落在 `[500, 600]`，低于两侧各自 Novel 之和（`600`），从而触发注释/字符串的词级替换对齐 |

- **为何采用 Dijkstra + `RadixHeapMap` 而非 A\***：源码注释（`src/diff/shortest_path.rs`）指出，匹配整棵子树会以极低代价实现网格上的“长距离跃迁”，难以设计既紧致又可采纳（admissible）的启发函数；配合预处理剪枝与按需懒展开，基于基数堆的 Dijkstra 在实践中更稳健且易于推理。

### 2.4 三重熔断与文本降级

为保证最坏情况下的时延与内存可控，Difftastic 内置 3 道硬上限（`src/options.rs`），任一触发即退化为 `src/line_parser.rs`（`imara-diff` 行+词级文本 diff）：

| 参数 / 环境变量 | 默认值 | 触发后果 |
| --- | --- | --- |
| `--byte-limit` / `DFT_BYTE_LIMIT` | `1,000,000` (1 MB) | 输出 `Text (... exceeded DFT_BYTE_LIMIT)` |
| `--parse-error-limit` / `DFT_PARSE_ERROR_LIMIT` | `0`（零容忍） | 任意一处语法错误即退化为 `Text (N <Lang> parse error, exceeded DFT_PARSE_ERROR_LIMIT...)` |
| `--graph-limit` / `DFT_GRAPH_LIMIT` | `2,000,000` 顶点 | 防止极端病理输入 OOM/超时，退化为 `Text (exceeded DFT_GRAPH_LIMIT)` |

### 2.5 后处理、冲突解析与 JSON 输出

- **滑块修正（`src/diff/sliders.rs`）**：修正等价最小变更跨行分散的“锯齿”问题；并对 Lisp/JSON/TOML/HCL/SQL 优先保留外层分隔符，对 C/Rust/JS/Python 等类函数调用语法优先保留内层分隔符。
- **单文件 Merge 冲突解析（`src/conflicts.rs`）**：直接向 `difft` 传入包含 `<<<<<<<` / `|||||||` / `=======` / `>>>>>>>` 的单个冲突文件时，自动拆成左右两份完整源码做结构化 diff。
- **JSON 渲染（`src/display/json.rs`）**：需设置 `DFT_UNSTABLE=yes`，输出包含 `path`、`language`、`status`、`aligned_lines` 与 `chunks`（每条 change 带 `start`/`end`/`content`/`highlight`）。

---

## 3. 本机构建与安装架构

### 3.1 源码编译安装

```bash
cd ~/work/difftastic
cargo install --path . --locked
```

- 仓库内 `rust-toolchain.toml` 锁定 Rust `1.85.0`（MSRV），本机 `g++ 13.3.0` 编译 Tree-sitter C/C++ 解析器，Release + thin LTO 编译耗时约 2.5 分钟。
- 产物安装至 `~/.cargo/bin/difft`（已在 `$PATH` 中）。

### 3.2 本机多 Agent 组件布局

| 组件 | 路径 | 职责 |
| --- | --- | --- |
| Difftastic 主程序 | `~/.cargo/bin/difft` | Rust Release 二进制（v0.73.0） |
| Agent JSON 封装器 | `~/.local/bin/difft-json` | 统一屏蔽非 TTY 陷阱、剔除 `aligned_lines`、聚合 `git diff` 多文件 NDJSON、修正 `--check-only` 行为、标出 fallback 降级 |
| 人类 Git 别名 | `~/.gitconfig`（`alias.dft` / `dshow` / `dlog`） | 仅按需启用，**不覆盖**全局 `diff.external`，保证 `git diff` 生态零破坏 |
| 共享 Skill（真源） | `~/.agents/skills/difftastic/SKILL.md` | `agy` 原生自动发现 |
| Claude / Codex Skill 软链 | `~/.claude/skills/difftastic`、`~/.codex/skills/difftastic` | 软链指向 `~/.agents/skills/difftastic` |
| 全局路由规则 | `~/.agents/AGENTS.md` | 已软链至 `~/.codex/AGENTS.md`、`~/.claude/CLAUDE.md`、`~/.gemini/GEMINI.md`、`~/.gemini/config/GEMINI.md` |

---

## 4. 关键踩坑与设计决策（实测验证）

在将 Difftastic 接入 Coding Agent 前，实测发现以下 5 个关键陷阱——`~/.local/bin/difft-json` 已全部封装规避：

1. **不要全局设置 `git config --global diff.external difft`**
   - 会破坏 `git diff` 的 Unified Diff 输出格式，导致依赖标准 diff 的脚本、`git apply` 以及 `claude`/`codex` 钩子上的 `roborev` 异常。
   - 正确做法：人类用 `git dft` / `git dshow` / `git dlog`；Agent 用 `difft-json --git`。
2. **不要让 Agent 消费非 TTY 下的默认 `difft` 文本输出**
   - 非 TTY 管道下 `--color auto` 自动关闭颜色；`side-by-side` 80 列折行极耗 token，而 `--display inline --color never` 甚至没有 `+`/`-` 前缀且丢失 token 高亮，LLM 极易误判变更内容。
   - 正确做法：Agent 一律使用 `difft-json` 结构化 JSON 输出。
3. **`aligned_lines` 会导致大文件 Token 爆炸**
   - `difft --display json` 默认把文件每一行的左右对齐映射 `[[0,0],[1,1],...]` 全部吐出；2000 行文件即使只改 1 个 token 也会浪费数千 token。
   - `difft-json` 默认剔除 `aligned_lines`（仅在显式传 `--keep-aligned` 时保留）。
4. **上游 `--check-only` + `--display json` 组合缺陷 & Git 外部 Diff 非零退出中断**
   - 实测 v0.73.0 中 `DFT_UNSTABLE=yes difft --display json --check-only a b` 即使存在语法变更也会误报 `{"status":"unchanged"}`（因为 `check_only` 早退未填充 `lhs_positions`，而 `json.rs` 仅凭空 positions 重算 hunks）。
   - 同时，若在 `git -c diff.external=difft diff` 下开启 `DFT_EXIT_CODE=true`，Git 遇到第一个有变更的文件就会因外部命令返回 1 而报错 `fatal: external diff died` 并中止后续文件。
   - `difft-json --check-only` 绕过 `--display json`，以无 exit-code 的文本 `--check-only` 跑完全部文件再归一化成结构化 JSON，最后由 `difft-json --exit-code` 统一决定返回码。
5. **单文件冲突标记 + `--display json` 的上游 Panic 缺陷**
   - 实测 v0.73.0 对单个含 `<<<<<<< / ======= / >>>>>>>` 的冲突文件启用 `--display json` 会直接触发 `src/main.rs:990` 的 `DisplayMode::Json => unreachable!()` panic。
   - `difft-json` 在检测到单文件冲突标记时，会自动拆分为保留原后缀的临时 LHS/RHS 文件调用 `difft --display json` 并还原原始 `path`，避免 panic。
6. **Clap 布尔环境变量与静默 Fallback**
   - `DFT_SKIP_UNCHANGED` / `DFT_IGNORE_COMMENTS` / `DFT_CHECK_ONLY` 必须传 `true`/`false`（传 `1` 会报错）。
   - 编辑中途文件有语法错误时，`DFT_PARSE_ERROR_LIMIT=0` 会静默退化为 `Text (<reason>)`（`src/summary.rs`）；`difft-json` 通过识别 `Text (` 前缀为每个文件附加 `"fallback": true/false` 并在顶层输出 `"warnings"` 提醒 Agent。

---

## 5. 日常使用速查

### 5.1 人类终端（Git 别名）

```bash
git dft                      # 当前工作区彩色结构化 diff
git dft --staged             # 暂存区结构化 diff
git dshow HEAD               # 查看最近一次提交的结构化变更
git dlog -n 5                # 查看最近 5 次提交的结构化补丁
difft file_with_conflict.rs  # 直接对含冲突标记的单文件做结构化对比
```

### 5.2 多 Agent（`agy / codex / claude`）标准工作流

```bash
# 1) 大改动先做低 Token 摸底（仅输出文件级统计，过滤纯格式化文件）
difft-json --git --summary
difft-json --git --summary -- main..HEAD
difft-json --git-show --summary -- HEAD

# 2) 按需下钻单文件/目录的精确 AST token 变更
difft-json --git -- src/main.rs
difft-json --ignore-comments --git -- src/

# 3) 格式化或机械重构后的“零语法变更”自动化闸门（无变更返回 0，有语法变更返回 1）
difft-json --check-only --exit-code --git
difft-json --check-only --exit-code --ignore-comments old.rs new.rs

# 4) 结构化分析 Merge 冲突文件
difft-json path/to/conflicted_file.ts

# 5) 跨 Worktree / 目录并行结构化对比
difft-json --summary ~/work/repo/src ~/worktree/repo/<wt>/src

# 6) 临时查看任意支持语言的 Tree-sitter AST / Difftastic 简化语法树
difft --dump-ts path/to/file.rs | head -n 60
difft --dump-syntax path/to/file.rs | head -n 60
```

### 5.3 返回 JSON 结构说明

- **默认模式（`difft-json`）**：`{ "mode": "json", "changed_files": N, "fallback_files": M, "files": [ { "path", "language", "status", "fallback", "chunks": [...] } ], "warnings": [...] }`
- **摘要模式（`--summary`）**：每个文件仅保留 `path`、`language`、`status`、`fallback`、`chunk_count`、`change_count`
- **等价检查模式（`--check-only`）**：`{ "mode": "check_only", "has_changes": bool, "changed_files": N, "fallback_files": M, "files": [ { "path", "language", "fallback", "status", "detail" } ] }`
