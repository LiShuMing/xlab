# QMD 本地部署、低资源调优与多 Agent（Codex / Agy / Claude）协同指南

> 适用环境：WSL2 Ubuntu + NVIDIA RTX 5070 Ti（16 GiB VRAM）+ 15 GiB WSL2 RAM + Bun `1.3.x` / Node `24.x`。
> 源码仓库：`~/work/qmd`（`@tobilu/qmd v2.9.0`）。

## 1. 架构与选型结论

QMD（Query Markup Documents）是纯本地混合检索引擎，核心由四层组成：

1. **入口层**：`bin/qmd` 跨运行时启动器 → CLI（`src/cli/qmd.ts`）、SDK（`src/index.ts`）、MCP / HTTP Server（`src/mcp/server.ts`）。
2. **检索编排层**：BM25（SQLite FTS5）+ 向量（`sqlite-vec` 按整数 `collection_id` 分区的 `vec0` 表）→ RRF 融合 + Top-Rank 加权 → 可选本地 LLM 重排。支持 Tree-sitter WASM 代码 AST 切分（`--chunk-strategy auto`）、`qmd.metadata` 类型化元数据过滤、树状路径 Context 与 Collection Processors。
3. **推理层**：`node-llama-cpp` 驱动本地 GGUF 模型（支持按需懒加载与空闲 5 分钟释放上下文），也支持 OpenAI 兼容远程 Embedding。
4. **存储层**：单文件 SQLite（`~/.cache/qmd/index.sqlite`，WAL 模式 + `120s` `busy_timeout`），在 Bun 下直接使用 `bun:sqlite`，无需每次升级 Node 重编原生驱动。

### 本机低资源设计原则

本机特点是 **VRAM 充裕（16 GB），WSL2 主机内存偏紧（15 GB）**，且同时运行 Codex / Antigravity（agy）/ Claude Code 多套 Agent。因此采用 **“零常驻 + 单模型 + 分级检索”** 策略：

| 策略项 | 做法 | 节省的资源与收益 |
|---|---|---|
| **默认接入方式** | 统一 **CLI + Skill**（`~/.agents/skills/qmd/SKILL.md`） | 空闲 **0 MB RAM / 0 MB VRAM / 0 后台进程** |
| **Embedding 模型** | 选用 `Qwen3-Embedding-0.6B-Q8_0.gguf`（610 MB）替代英文偏重的 `embeddinggemma-300M` | 中英文技术文档语义召回显著提升，显存占用低 |
| **跳过 1.2 GB 扩展模型与 640 MB 重排模型** | Agent 自己构造结构化 `intent:` / `lex:` / `vec:` + `--no-rerank` | 仅下载 1 个 610 MB 模型（总缓存 ~633 MB，而非 2.4+ GB），且上层大模型扩写比本地 1.7B 质量更高 |
| **重度检索按需共享** | 多轮密集语义检索时临时启动单例 `qmd mcp --http --daemon`，用完即 `qmd mcp stop` | 避免 Codex/Agy/Claude 各自启动 stdio 子进程重复加载多份模型 |

---

## 2. 源码安装与常见坑位

### 2.1 推荐用 Bun 从源码构建并全局链接

> **注意**：`CLAUDE.md` 明确禁止运行 `bun build --compile`（会覆盖 `bin/qmd` 启动脚本并破坏 `sqlite-vec` 加载）。

```bash
cd ~/work/qmd

# 若遇到 better-sqlite3 调用系统旧版 /usr/bin/node-gyp 与 pyenv 冲突（ModuleNotFoundError / gyp metadata 报错），
# 显式指定 nvm 自带 node-gyp 与系统 /usr/bin/python3：
NODE_GYP=$(find ~/.nvm/versions/node/$(node -v) -name "node-gyp.js" | head -n 1)
npm_config_node_gyp="$NODE_GYP" PYTHON=/usr/bin/python3 bun install

bun run build
bun link

# 同时软链到 ~/.local/bin，确保非交互式 Shell / Agent 子进程也能解析到 qmd
ln -sf ~/.bun/bin/qmd ~/.local/bin/qmd
```

### 2.2 运行时与 GPU 诊断

```bash
qmd --version
qmd doctor
```

本机预期健康输出：
- `Runtime: bun:sqlite`（SQLite `3.51+`）
- `sqlite-vec: v0.1.9`
- `device probe: GPU cuda; offloading enabled; devices: NVIDIA GeForce RTX 5070 Ti`

> **WSL2 GPU 提示**：本机默认 `auto` 已能正确命中 CUDA；如遇异常回退 CPU 或误探 Mesa 软渲染 Vulkan，可显式设置 `export QMD_LLAMA_GPU=cuda`（排查崩溃可用 `QMD_FORCE_CPU=1`）。

---

## 3. 个人知识库配置与索引（以 `xlab/docs` 为例）

### 3.1 配置文件 `~/.config/qmd/index.yml`

```yaml
global_context: "本地个人知识库与工程文档（中英文混合）"
models:
  embed: "hf:Qwen/Qwen3-Embedding-0.6B-GGUF/Qwen3-Embedding-0.6B-Q8_0.gguf"
collections:
  xlab:
    path: /home/lism/work/xlab/docs
    pattern: "**/*.md"
    ignore:
      - ".obsidian/**"
    includeByDefault: true
    context:
      "/": "xlab Markdown 个人知识库（系统源码剖析、工程方法论、设计方案与学习笔记）"
      "/systems": "开源数据库与分布式系统架构剖析及源码阅读笔记"
      "/playbooks": "工程方法论、本地工具箱、性能分析与面试/评审手册"
      "/design": "自建系统设计方案、选型取舍与验证记录"
      "/notes": "AI 与计算系统学习计划、LLM/RAG 笔记"
      "/archive": "历史归档与只读快照"
```

> **树状 Context 很关键**：检索结果会自动带上匹配路径的层级描述，帮助 Agent 在不打开整文件的前提下快速判断文档定位。

### 3.2 建立全文索引与低内存向量化

```bash
# 1. 仅更新文件与 FTS5 BM25 索引（毫秒级，0 GPU）
qmd update

# 2. 低内存占用的 GPU 增量向量化（限制并行上下文与批大小，保护 WSL2 15 GB RAM）
QMD_EMBED_PARALLELISM=2 qmd embed --max-batch-mb 64 --max-docs-per-batch 50

# 3. 检查索引与 AST 切分状态
qmd status
```

本机实测基线（`xlab/docs` 109 篇 Markdown / 1,167 chunks）：
- SQLite 索引体积：~23 MB（BM25 阶段仅 5.6 MB）
- 模型缓存体积：`~/.cache/qmd/models/` 仅 610 MB（总 `~/.cache/qmd` 约 633 MB）
- 首次下载 + 全量向量化耗时：约 2 分钟（后续 `qmd update && qmd embed` 仅增量处理变更文档）

---

## 4. 分级检索与日常使用（避坑重点）

> **重要避坑**：直接执行自由文本 `qmd vsearch "问题"` 或 `qmd query "问题"`，会触发 QMD 自动下载并加载 **1.2 GB 的 `qmd-query-expansion-1.7B`**（以及 `query` 时的 640 MB reranker）。在低资源模式下，**语义检索请改用结构化 `qmd query --no-rerank`**。

### Tier 1：纯 BM25 关键词检索（推荐首选，~0.3s，0 GPU）

```bash
qmd search "优化器 CBO" -n 5
qmd search "roborev" -c xlab --format json -n 5
```

### Tier 2：单模型结构化混合检索（BM25 + Vector RRF，不下载扩展/重排模型）

```bash
# 混合检索（仅调用 610 MB Qwen3-Embedding-0.6B）
qmd query --no-rerank -n 5 $'intent: 查找本地 Agent 工具链、源码检索与代码评审工作流
lex: roborev agentsview zoekt
vec: 本地优先研发工具箱与多 Agent 协作工作流'

# 纯语义检索（同样不触发 1.2 GB 查询扩展模型）
qmd query --no-rerank -n 5 $'vec: 数据库查询优化器的代价估算与执行计划枚举'
```

### Tier 3：按 docid 与行号范围精准取文（省 Token）

```bash
qmd get "#ce4b24:1:80"                   # 按 docid 取 1~80 行（默认带行号）
qmd multi-get "#ce4b24,#7c82e5" -l 60 --format md
```

### 扩展场景：检索代码仓库 & 项目级隔离索引

- **代码仓 AST 切分**：对 TS/JS/Python/Go/Rust 代码仓建集合后，执行 `qmd embed --chunk-strategy auto` 与 `qmd query --chunk-strategy auto`。
- **单仓库独立索引**：在项目根执行 `qmd init`，配置与索引存入项目 `.qmd/`，避免污染全局知识库（协作仓库的 `.qmd/index.yml` 需通过 `qmd trust` 显式授权外部路径/钩子/自定义模型）。
- **新增其他知识库集合**：
  ```bash
  qmd collection add ~/work/personal-knowledge-lab --name pkl
  qmd context add qmd://pkl "个人知识实验与研究沉淀"
  qmd update && QMD_EMBED_PARALLELISM=2 qmd embed --max-batch-mb 64 --max-docs-per-batch 50
  ```

---

## 5. 与 Codex / Antigravity（agy）/ Claude Code 协同

### 5.1 推荐方案：统一 Skill + CLI（零后台常驻）

通过统一 Skill 目录 `~/.agents/skills/qmd/SKILL.md`（已落地）联动三套 Agent：

| Agent | 生效路径 | 说明 |
|---|---|---|
| **Antigravity (`agy`)** | `~/.agents/skills/qmd/SKILL.md` | 原生渐进式发现（Progressive Disclosure），按需激活 |
| **Claude Code** | `~/.claude/skills/qmd` → `~/.agents/skills/qmd` | 软链共享同一份规范 |
| **Codex** | `~/.codex/skills/qmd` → `~/.agents/skills/qmd` | 软链共享同一份规范 |

协同优势：
1. **零常驻资源**：平时不占任何内存/显存，符合多 Agent 宿主机卫生约束。
2. **更聪明的检索质量**：Skill 引导 Codex / Agy / Claude 优先走 `qmd search`，需要语义召回时由大模型自己写 `intent:` + `lex:` + `vec:` 并加 `--no-rerank`，再用 `qmd get "#id:from:count"` 局部拉取证据，既省 Token 又避免加载 1.7B 扩展模型。

### 5.2 可选方案：重度研究时的单例共享 HTTP MCP Daemon

当你需要在多个 Agent 间连续执行几十次语义检索、希望消除每次 CLI 约 4~5 秒的模型冷启动开销时，可**临时**启动一个共享 HTTP MCP 守护进程（切忌给三个 Agent 各自配 stdio `qmd mcp` 导致显存/内存三倍占用）：

```bash
# 启动共享守护进程（模型常驻显存，空闲 5 分钟自动释放 KV Context）
qmd mcp --http --daemon
curl -s http://127.0.0.1:8181/health

# 也可免 MCP 协议直接通过 HTTP JSON 调用
curl -s -X POST http://127.0.0.1:8181/query \
  -H "Content-Type: application/json" \
  -d '{"searches":[{"type":"lex","query":"roborev"}],"limit":3,"rerank":false}'

# 研究会话结束后及时关闭，归还常驻资源
qmd mcp stop
```

如需临时把三端 MCP 客户端指向该共享守护进程（仅在 daemon 启动期间使用，避免平时报连接拒绝）：

- **Antigravity (`~/.gemini/config/mcp_config.json`)**：
  ```json
  {
    "mcpServers": {
      "qmd": {
        "url": "http://127.0.0.1:8181/mcp"
      }
    }
  }
  ```
- **Claude Code**：
  ```bash
  claude mcp add --transport http qmd http://127.0.0.1:8181/mcp
  ```
- **Codex (`~/.codex/config.toml`)**：
  ```toml
  [mcp_servers.qmd]
  url = "http://127.0.0.1:8181/mcp"
  ```

---

## 6. 维护与排障速查

| 场景 | 命令 |
|---|---|
| 知识库有新增/修改文件后增量同步 | `qmd update && QMD_EMBED_PARALLELISM=2 qmd embed --max-batch-mb 64 --max-docs-per-batch 50` |
| 清理孤儿向量、LLM 缓存并压缩 SQLite | `qmd cleanup` |
| 检查 SQLite / sqlite-vec / GPU / 向量指纹一致性 | `qmd doctor` |
| 切换 Embedding 模型后重建向量 | `QMD_EMBED_PARALLELISM=2 qmd embed -f --max-batch-mb 64 --max-docs-per-batch 50` |
| 排查 GPU 异常（强制 CPU 验证） | `QMD_FORCE_CPU=1 qmd doctor` |
| 确认无残留后台 MCP 进程 | `qmd status` / `qmd mcp stop` |
