# EL7 / glibc 2.17 多 Agent 研发效率工具栈安装、使用与量化监控手册

> **适用环境**：EL7 兼容 Linux 开发环境（`glibc 2.17`、多核大内存、`$HOME` 位于 HDD、无 GPU、无 `systemd --user`、`perf_event_paranoid = 2`），协同 `codex` / `agy`（Antigravity）/ `claude` 多 Coding Agent 与本地 `dev-ops` 巡检体系。
> **关联文档**：[local-dev-tools.md](local-dev-tools.md) · [zoekt-local-code-search.md](zoekt-local-code-search.md) · [qmd-setup-and-agent-integration.md](qmd-setup-and-agent-integration.md) · [difftastic-structural-diff-and-agent-integration.md](difftastic-structural-diff-and-agent-integration.md)

---

## 一、宿主机约束与工具栈总览

在老内核/低 glibc 容器 + 机械盘（HDD）环境下引入研发工具，必须遵循三条硬约束：
1. **零常驻优先**：除 `zoekt-webserver`（单实例 ~60 MiB）与按需启用的 `roborev` daemon（~75 MiB）外，其余工具均 **0 MiB 常驻内存**，严禁在多个 Agent 里重复起常驻 stdio MCP。
2. **保护 HDD 随机 IOPS**：后台索引/常驻服务一律 `ionice -c 3 nice -n 10/19` 并纳入低优先级巡检护栏；文件查找/搜索遵守有界子目录原则。
3. **可量化闭环**：所有工具通过薄包装器记录零阻塞调用埋点，按 **7 天留存线（`>= 3 次/7d`）** 评估真实 ROI。

### 已落地 16 项工具总览

| 分层 | 工具 | 已验证版本 | 构建/来源 | 常驻内存 | 核心职责 |
| --- | --- | --- | --- | --- | --- |
| **核心底座** | `bun` / `bunx` | `1.4.5` | `npmmirror` + `glibc228` sysroot | `0 MiB` | 高速 JS/TS 运行时、`bun:sqlite`（驱动 `qmd`） |
| **核心底座** | `universal-ctags` | `6.2.0(bb57df7)` | 官方静态版（`+interactive +json`） | `0 MiB` | 多语言符号提取，解锁 Zoekt `sym:` 索引 |
| **核心底座** | `zoekt` + `zk` | `2026-12-02` | Go `goproxy.cn` + `setsid` daemon | `~62 MiB` | 跨仓毫秒级代码与符号搜索（`127.0.0.1:6070`） |
| **核心底座** | `qmd` | `2.9.0` | `bun` + `npmmirror` | `0 MiB` | 本地 Markdown 知识库 BM25 检索（`xlab` + `ops`） |
| **核心底座** | `difft` + `difft-json` | `0.72.0` | Rust `rsproxy.cn` + Python 封装 | `0 MiB` | Tree-sitter 结构化 Diff 与 Agent 零语法变更闸门 |
| **核心底座** | `roborev` | `v0.77.0` | Go `goproxy.cn`（自动切 Go 1.27.4） | `~75 MiB` | Git commit 自动 AI 评审（支持主仓及全部 linked worktree） |
| **第一梯队** | `ast-grep` | `0.51.3` | Rust `rsproxy.cn` | `0 MiB` | Tree-sitter AST 语法树搜索、批量重构与 `.yml` 静态规则 |
| **第一梯队** | `yq` | `v4.54.3` | Go `goproxy.cn` | `0 MiB` | YAML / TOML / JSON 结构化精确读写（补齐 `jq` 盲区） |
| **第一梯队** | `fd` | `10.5.2` | Rust `rsproxy.cn` | `0 MiB` | `.gitignore` 感知的高速文件发现（自动跳过 `.git`/`bazel-*`） |
| **第一梯队** | `kata` | `v0.25.0` | Go `CGO_ENABLED=0` 静态编译 | `0 MiB`（按需 daemon） | 与 `roborev` 同生态的本地优先 Agent 任务状态机 |
| **第二梯队** | `hyperfine` | `1.20.0` | Rust `rsproxy.cn`（兼容 `rustc 1.94`） | `0 MiB` | 统计学严谨的 CLI Benchmark（warmup / 方差 / Markdown 导出） |
| **第二梯队** | `serena` | `2.1.1.dev0` | `uv tool` + 本地 `libjpeg-turbo` | `0 MiB`（按需单仓 MCP） | LSP 语义引用/调用链/重命名（复用本机 `clangd`/`gopls`/`pyright`） |
| **第二梯队** | `scc` | `3.7.0` | Go `goproxy.cn` | `0 MiB` | 毫秒级多语言代码行数与复杂度统计 |
| **第二梯队** | `fzf` | `0.75.0` | Go `goproxy.cn` | `0 MiB` | 交互式/管道模糊过滤（配合 `wt`/`zk`/`roborev`） |

> **主动避坑（暂不安装）**：`samply` / `flamegraph`（容器 `perf_event_paranoid=2` 且无 `perf`）、`jj`（与现有 `wt`/`roborev` Git hooks 重叠且 MSRV `1.97.1 > 1.94`）、`atuin`（MSRV `1.95` 且偏人工历史）、`dust`（递归扫盘易触发 HDD 抖动）。

---

## 二、EL7 / glibc 2.17 可复现安装手册与踩坑汇总

> **统一目录约定**：实体程序安装在 `~/.local/opt/`，`~/.local/bin/` 下放置接入 `dev-tool-exec` 的薄包装器，既保持 PATH 干净，又自动打通使用频率监控。若宿主机配置了全局代理，访问公共国内镜像时可临时取消代理环境变量（如 `env -u http_proxy -u https_proxy`）。

### 2.1 Go 工具链（`goproxy.cn` / 公共 Go 镜像 + `sum.golang.google.cn`）

```bash
mkdir -p ~/.local/opt/go-tools/bin

# 1. yq / scc / fzf / zoekt（注意：带 @version 时每个 module 需单独执行一次 go install）
for pkg in \
  "github.com/mikefarah/yq/v4@v4.54.3" \
  "github.com/boyter/scc/v3@v3.7.0" \
  "github.com/junegunn/fzf@v0.75.0"; do
  GOPROXY="https://goproxy.cn,https://mirrors.aliyun.com/goproxy/,direct" \
    GOSUMDB="sum.golang.google.cn" GOTOOLCHAIN=auto GOBIN=~/.local/opt/go-tools/bin \
    go install "$pkg"
done

# 2. roborev v0.77.0（依赖 go >= 1.27.4，必须开 GOTOOLCHAIN=auto 与 GOSUMDB=sum.golang.google.cn）
GOPROXY="https://goproxy.cn,https://mirrors.aliyun.com/goproxy/,direct" \
  GOSUMDB="sum.golang.google.cn" GOTOOLCHAIN=auto GOBIN=~/.local/opt/roborev-v0.77.0 \
  go install go.kenn.io/roborev/cmd/roborev@v0.77.0

# 3. kata v0.25.0（关键踩坑：必须设 CGO_ENABLED=0 走纯 Go modernc.org/sqlite，
#    否则 EL7 旧版系统 sqlite3 头文件会报 unknown type name 'sqlite3_api_routines'）
CGO_ENABLED=0 \
  GOPROXY="https://mirrors.aliyun.com/goproxy/,https://goproxy.cn,direct" \
  GOSUMDB="sum.golang.google.cn" GOTOOLCHAIN=auto GOBIN=~/.local/opt/go-tools/bin \
  go install go.kenn.io/kata/cmd/kata@v0.25.0

# 4. zoekt 全套 5 个二进制
ZVER="v0.0.0-20261202210104-d3b208e5cdb0"
GOPROXY="https://goproxy.cn,https://mirrors.aliyun.com/goproxy/,direct" \
  GOSUMDB="sum.golang.google.cn" GOTOOLCHAIN=auto GOBIN=~/.local/bin \
  go install \
    github.com/sourcegraph/zoekt/cmd/zoekt@${ZVER} \
    github.com/sourcegraph/zoekt/cmd/zoekt-git-index@${ZVER} \
    github.com/sourcegraph/zoekt/cmd/zoekt-local-sync@${ZVER} \
    github.com/sourcegraph/zoekt/cmd/zoekt-webserver@${ZVER} \
    github.com/sourcegraph/zoekt/cmd/zoekt-merge-index@${ZVER}
```

### 2.2 Rust 工具链（`rsproxy.cn` + `rustc 1.94.0`）

```bash
# difftastic（v0.72.0，MSRV 1.85）
CARGO_INSTALL_ROOT=~/.local/opt/difftastic-v0.72.0 \
  cargo install difftastic --locked

# ast-grep（0.51.3）、fd-find（10.5.2）、hyperfine（锁定 1.20.0：MSRV 1.88；2.0.0 需 rustc 1.97）
CARGO_INSTALL_ROOT=~/.local/opt/rust-tools \
  cargo install --locked ast-grep fd-find hyperfine@1.20.0
```

> **避坑**：Linux 系统自带 `/usr/bin/sg`（切换用户组），不要在 `~/.local/bin` 覆盖 `sg`，Agent 与脚本统一调用 `ast-grep`。

### 2.3 Bun + QMD + Universal Ctags + Serena（glibc 2.17 专项适配）

1. **`bun 1.4.5`（EL7 无 glibc 2.25+，使用 `glibc228` sysroot 封装）**：
   - 不要下载 `bun-linux-x64-musl`（动态依赖 `/lib/ld-musl-x86_64.so.1`）；从 `registry.npmmirror.com/@oven/bun-linux-x64/-/bun-linux-x64-1.4.5.tgz` 解压至 `~/.local/opt/bun-v1.4.5`，包装器使用 conda `glibc228` 环境的 sysroot 加载器（`$HOME/miniconda3/envs/glibc228/x86_64-conda-linux-gnu/sysroot/lib64/ld-linux-x86-64.so.2`）即可原生跑 `bun:sqlite`。
2. **`qmd 2.9.0`（0 常驻 BM25）**：
   - `bun add @tobilu/qmd@2.9.0`（走 `registry.npmmirror.com`），配置 `~/.config/qmd/index.yml` 索引 `xlab/docs` 与运维笔记目录，运行 `qmd update` 即可毫秒级 FTS5 检索（容器无 GPU，默认不跑本地 GGUF 向量）。
3. **`universal-ctags 6.2.0`（静态版 `+interactive +json`）**：
   - 从 `universal-ctags/ctags-nightly-build` 下载 `uctags-*-linux-x86_64.release.tar.xz`（1.7 MB，零依赖静态 ELF），在 `~/.local/bin/` **同时链接 `universal-ctags` 与 `ctags`**（Zoekt `checkCTags()` 强制找 `universal-ctags`）。
4. **`serena 2.1.1.dev0`（`oraios/serena`，注意 PyPI 的 `serena` 是无关 AMQP 库！）**：
   - 浅克隆 `https://github.com/oraios/serena.git` 至 `~/.local/opt/serena-src`。
   - **关键踩坑**：`serena-agent` 依赖 `pillow==13.0.0`，EL7 无法直接命中 `manylinux_2_28` wheel，编译源码又缺系统 `jpeglib.h`。直接复用本机 miniconda 缓存的 `libjpeg-turbo` 即可一次编译通过：
     ```bash
     JPEG_ROOT="$HOME/miniconda3/pkgs/libjpeg-turbo-3.2.0"
     CFLAGS="-I$JPEG_ROOT/include" CPPFLAGS="-I$JPEG_ROOT/include" \
       LDFLAGS="-L$JPEG_ROOT/lib -Wl,-rpath,$JPEG_ROOT/lib" \
       UV_DEFAULT_INDEX="https://mirrors.aliyun.com/pypi/simple/" \
       UV_TOOL_BIN_DIR="$HOME/.local/opt/serena-bin" \
       uv tool install --force --python ~/.local/bin/python3.13 \
         --index-url "https://mirrors.aliyun.com/pypi/simple/" \
         ~/.local/opt/serena-src
     ```

---

## 三、核心配置与多 Agent（Codex / AGY / Claude）实战工作流

### 3.1 完整研发提效闭环

```text
跨仓定位 (zk) ──▶ 文件/配置/AST 精确查改 (fd / yq / ast-grep / serena)
                       │
                       ▼
结构化验收与实证 (difft-json --summary/--check-only · hyperfine · scc)
                       │
                       ▼
自动评审与任务闭环 (roborev post-commit + kata) ──▶ 知识库沉淀检索 (qmd)
```

### 3.2 高频命令速查

```bash
# 1. 跨仓毫秒级代码与符号搜索（Zoekt 单常驻服务 127.0.0.1:6070，setsid + ionice/nice）
zoekt-daemon status                      # 检查状态与 RSS（~62 MiB）
zoekt-sync-local --apply                 # 按 ~/.config/zoekt/repos.txt 增量建索引
zk --repos                               # 查看已索引仓库
zk -s 'handle_request'                   # 毫秒级精确符号定义定位
zk --bm25 -n 5 -C 1 'trigram or posting' # 稀疏语义召回

# 2. AST 语法树搜索与批量重构（严禁对 ~ 或 ~/work 盲扫，限定单仓子目录）
ast-grep --lang java -p 'Objects.requireNonNull($X)' sql-module/
ast-grep --lang python --json -p 'except Exception:' src/

# 3. YAML / TOML 精确读写 & .gitignore 感知文件定位
yq '.agent_env.session_reap_days' ~/dev-ops/config/default.toml
yq '.profiles.core.skills' ~/dev-ops/config/skills-manifest.toml
fd -e java 'HashJoin' sql-module/

# 4. 结构化 Diff（人类彩色别名 + Agent JSON，不改全局 diff.external）
git dft                                  # 人类终端彩色结构化 diff
difft-json --git --summary               # Agent 大 PR 降噪摸底
difft-json --check-only --exit-code --git # 重构/格式化“零语法变更”闸门

# 5. 知识库检索（0 常驻 RAM）& 代码画像 & 统计基准
qmd search "roborev" -n 5                # BM25 检索本地知识库
qmd update                               # 新增/修改文档后增量更新
scc src/                                 # 0.1s 统计语言/行数/复杂度
hyperfine --warmup 2 --export-markdown bench.md 'cmd_old' 'cmd_new'

# 6. Agent 任务账本（kata）& LSP 语义 MCP（serena，仅按需单仓启用）
kata init && kata create "任务标题" --agent
serena start-mcp-server --project /path/to/single-repo  # 复用本机 clangd/gopls/pyright，用完即停
```

### 3.3 `roborev` 在大型 Monorepo 与 Linked Worktree 的关键配置

1. **自定义 Provider 必配项**：如果本机 Codex 通过 `~/.codex/config.toml` 配置了自定义 provider/模型，则 `~/.roborev/config.toml` **必须设置** `[agent.codex] ignore_review_user_config = false`（`roborev` 默认 `true` 会忽略用户配置导致评审失败），同时保持 `disable_review_skills = true` 控制 Token 开销。
2. **Linked Worktree 自动继承**：在主仓（`~/work/<repo>`）执行 `roborev init --no-daemon`（不要用 `--binary` 指向 wrapper，以免 `roborev doctor` 报 stale binary 警告），写入 `.roborev.toml` 并加入各自 `.git/info/exclude` 防污染 `git status`。所有从主仓派生的 linked worktree 会**自动共享 hooks、daemon 注册与主仓 `.roborev.toml`**。
3. **Agent 集成**：执行 `roborev agent setup --agent claude --agent codex`（Claude Code 4 条 hooks 自动就绪；Codex 需在首次打开 Codex 时执行一次 `/hooks` 审批信任）。

---

## 四、工具使用频率与效果量化监控闭环

所有 16 项工具可统一接入本地 `dev-ops` 可观测体系，直接支撑 [local-dev-tools.md](local-dev-tools.md) 的 **7 天留存淘汰制**：

1. **零开销调用埋点**：薄包装器（`dev-tool-exec`、`difft-json`、`zk`）以原子单行 `O_APPEND` 追加调用日志至 `~/dev-ops/var/metrics/dev-tools-usage.jsonl`（`<0.5ms`，无锁无常驻；设 `DEV_TOOLS_LOG=0` 可随时关闭）。
2. **实时查看、前后对照与定时巡检**：
   ```bash
   cd ~/dev-ops && make tools-status   # ~25ms 查看全部 16 项工具状态、RSS 与 24h/7d 调用频次
   cd ~/dev-ops && make tools-roi      # 联合 dev-tools 埋点 + roborev + agentsview(前7天vs后7天) + 宿主机 I/O 输出 ROI 对照报表（落盘 var/reports/tools-roi.md）
   ```
   - 在多端 Agent（AGY / Codex / Claude Code / `.agents`）的全局规则中补充优先工具路由表（0 Skill 槽位消耗），确保新会话主动调用 `zk` / `ast-grep` / `fd` / `yq` / `difft-json` / `qmd`，避免「装完不调导致假阴性」。
   - 每 30 分钟定时巡检可将 `## Dev Tools Health & Usage (7d)` 与 `### Roborev Effectiveness (7d)` 自动写入 `var/reports/latest.md`：
     - **7 天留存评级**：`>= 3 次/7d` 标 `active`，`1–2 次` 标 `low`，`0 次` 标 `idle`；
     - **`roborev` 效果闭环**：直接只读解析 `~/.roborev/reviews.db`，持续统计各主仓的 7d 吞吐、问题检出率（`hit_rate%`）、闭环率（`closure%`）、待处理 `open_findings`、失败任务数、平均耗时与实际调用模型分布；
     - **自动健康告警**：`zoekt-webserver:6070` 或 `roborev:7373` 意外宕机、存在失败任务或未处置 findings 时自动在 `## Warnings` 提醒，且 `zoekt-webserver` 纳入 `ionice` 定时低优先级保护。
