# Specular 形式化缺陷挖掘构建与执行指南

本指南记录在 `xlab/labs/` 中构建、集成并运行 [Specular](https://github.com/specular-org/Specular)（TLA+ 模型检验 + Trace 校验 + 代码级复现）的标准流程，工具链版本与目录约定对齐 `norma/standards/versions.toml`（Python 3.13 / Java 21 LTS）。

> **仓库边界约定**：所有 Specular 运行产物、隔离目标副本、Trace 与报告一律落在外部 `SPECULAR_ROOT/runs/` 或对应实验的 `.local/` 目录，**严禁提交入库**。

---

## 1. 适用范围与目标分层

`xlab` 已有单测、`go test -race`、ASan/TSan/UBSan 以及 Lean 4 静态代数证明（如 [WalKv.lean](../lean4/Xlab/WalKv.lean)）。Specular 专注补齐中间最难覆盖的一层：**并发交错、独立控制循环、崩溃恢复窗口与协议状态机中的深层逻辑缺陷**。

| 优先级 | 类别 | 推荐目标 | 重点关注机制 |
| --- | --- | --- | --- |
| **P0** | Category A（控制面/状态机） | [labs/k8s-lab/](k8s-lab/) | MVCC Store Watch 驱逐与关闭、Informer Relist、Workqueue 排空、ReplicaSet Expectations、Gang Scheduler 非原子提交与 Kubelet 竞态 |
| **P0** | Category B（并发/无锁） | [labs/runtime/pool/](runtime/pool/) | Chase-Lev 无锁双端队列内存序与扩容、`ThreadPool::Stop` 关闭 TOCTOU 与唤醒丢失 |
| **P0** | Category A（崩溃恢复） | [labs/tinykv/](tinykv/) | WAL / MemTable / SSTable / MANIFEST 非原子持久化窗口与 Compaction 墓碑回收 |
| **P0** | Category B（信号/内存序） | [labs/counting/](counting/)、[labs/linux/rcu/](linux/rcu/) | 4 状态信号窃取与 `membarrier(2)` 非对称屏障、RCU 宽限期与嵌套读锁/信号竞态 |
| **P1** | 状态机 / 存算分离 | [labs/llm-system/engine/](llm-system/engine/)、[labs/slatedb-oss/](slatedb-oss/)、[labs/async-io/](async-io/) | Paged KV 引用计数与尾块 COW Fork/抢占、对象存储 CAS Fencing、异步 I/O 生命周期 |
| **跳过** | 第三方薄封装 / 纯算法 | `rust/rlab/tools/lockfree-queue/`、纯 ML/仿真脚本、Tier 4 归档 | 无自研并发状态机或更适合属性测试/静态证明 |

---

## 2. 完整构建与隔离启动逻辑

为避免覆盖宿主机全局默认 Java（如旧工程依赖 JDK 8）或触发系统旧版 Python 在隔离模式（`python3 -I`）下的 SSL 证书链缺失，采用**用户态独立目录 + 薄启动器**隔离：

### 2.1 基础依赖布局（对齐 `norma`）

- **JDK 21 LTS**：`$HOME/.local/opt/jdk-21`（需包含 `java` 与 `javac`，用于 TLC / SANY 与 CFA 编译）
- **Apache Maven 3.9**：`$HOME/.local/opt/maven-3.9`（用于编译 `Specular/tools/cfa`）
- **Python 3.13（`uv` 托管）**：`$HOME/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/bin/python3.13`（原生 SSL 与 `ensurepip` 在 `-I` 下可用，复用 `$HOME/.cache/uv`）
- **GitHub CLI（可选）**：`$HOME/.local/bin/gh`（用于 Phase 1 历史 Issue/PR 考古）

### 2.2 克隆源码与预置 TLA+ JAR

`Specular` 源码放在独立目录（例如 `$HOME/xwork/Specular`）。在 `objects.githubusercontent.com` 直连不稳定环境下，可预先把两个固定版本的 JAR 放到 `$SPECULAR_ROOT/lib/`（`Specular/src/specular/jars.py` 会先校验本地合法性并直接复用，跳过重复下载）：

```bash
export SPECULAR_ROOT="${SPECULAR_ROOT:-$HOME/xwork/Specular}"
mkdir -p "$SPECULAR_ROOT/lib"

# 可选：若 GitHub Release CDN 受限，可设置镜像前缀，例如 GH_RELEASE_MIRROR="https://gh-proxy.com/"
MIRROR="${GH_RELEASE_MIRROR:-}"

curl -4 -fSL --retry 3 \
  "${MIRROR}https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar" \
  -o "$SPECULAR_ROOT/lib/tla2tools.jar"

curl -4 -fSL --retry 3 \
  "${MIRROR}https://github.com/tlaplus/CommunityModules/releases/download/202505152026/CommunityModules-deps.jar" \
  -o "$SPECULAR_ROOT/lib/CommunityModules-deps.jar"
```

### 2.3 隔离启动脚本（`$HOME/.local/bin/specular`）

仅在 `specular` 子进程作用域内注入 JDK 21、Maven 3.9 与 `uv` Python 3.13，不修改全局 shell 环境：

```bash
#!/usr/bin/env bash
set -euo pipefail

SPECULAR_ROOT="${SPECULAR_ROOT:-$HOME/xwork/Specular}"
JDK21_HOME="${SPECULAR_JDK_HOME:-$HOME/.local/opt/jdk-21}"
MAVEN_HOME="${SPECULAR_MAVEN_HOME:-$HOME/.local/opt/maven-3.9}"
UV_PY313="$HOME/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/bin/python3.13"

if [[ -z "${SPECULAR_PYTHON:-}" ]]; then
  if [[ -x "$UV_PY313" ]]; then
    SPECULAR_PYTHON="$UV_PY313"
  else
    SPECULAR_PYTHON="$(command -v python3)"
  fi
fi

[[ -d "$JDK21_HOME/bin" ]] && export JAVA_HOME="$JDK21_HOME" && export PATH="$JDK21_HOME/bin:$PATH"
[[ -d "$MAVEN_HOME/bin" ]] && export MAVEN_HOME && export PATH="$MAVEN_HOME/bin:$PATH"

export SPECULAR_PYTHON
export SPECULAR_PRICING_AUTO_UPDATE="${SPECULAR_PRICING_AUTO_UPDATE:-off}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$HOME/.cache/uv}"
export UV_LINK_MODE="${UV_LINK_MODE:-hardlink}"
# 可选：加速 5 个 MCP 工具虚拟环境的 pip 安装（按需指定公共 PyPI 镜像）
[[ -n "${PIP_INDEX_URL:-}" ]] && export PIP_INDEX_URL

# 默认清理可能干扰 pip/mvn 的外网专用代理；需要保留时设 SPECULAR_KEEP_PROXY=1
if [[ "${SPECULAR_KEEP_PROXY:-0}" != "1" ]]; then
  unset ALL_PROXY HTTPS_PROXY HTTP_PROXY all_proxy https_proxy http_proxy
fi

exec "$SPECULAR_PYTHON" "$SPECULAR_ROOT/src/specular/cli.py" "$@"
```

### 2.4 一键编译工具链与验收

执行构建（自动编译 `tools/cfa`、创建 5 个 MCP 工具 `.venv` 并跑通 TLC + CFA smoke 测试）：

```bash
chmod +x "$HOME/.local/bin/specular"
specular setup --tools-only
specular setup --check
```

验收通过标志：`tla2tools.jar`、`CommunityModules-deps.jar`、`cfa`、`trace_debugger`、`spec_analyzer`、`inv_checking_tool`、`context_control`、`tlc_tools` 全部显示 `ready` 且退出码为 `0`。

---

## 3. Codex 与 Gemini / Antigravity (`agy`) 插件集成

为避免把 11 个 Specular workflow skills 直接灌入全局 Skill 目录造成上下文预算膨胀，采用**独立插件 + 工作区局部 Skill** 策略：

### 3.1 Codex 插件（`specular-codex@specular`）

通过 Specular 官方插件生成器打包 skills 与 3 个 MCP 服务（`tracedebugger`、`spec_analyzer`、`inv_checking_tool`）为命名空间隔离插件：

```bash
"$SPECULAR_PYTHON" -I "$SPECULAR_ROOT/scripts/infra/setup_codex_plugin.py" \
  --project-root "$SPECULAR_ROOT" \
  --plugin-root "$SPECULAR_ROOT/.specular-codex"

# 记录安装状态，使 `specular setup --check` 可持续体检
"$SPECULAR_PYTHON" -I -B "$SPECULAR_ROOT/scripts/infra/runtime_setup.py" plugin "$SPECULAR_ROOT"
```

验证：`codex plugin list` 中可见 `specular-codex@specular`，且可调用 `$specular-codex:code-analysis` 等技能。

### 3.2 Gemini / Antigravity CLI (`agy`) 集成

将 skills 安装在 `$SPECULAR_ROOT/.agents/skills`（仅在 Specular 工作区生效，不污染全局 `~/.gemini/config/skills`），同时向 `agy` 注册 3 个 MCP 服务并将超时提升至 1800s（避免长 TLC 检查触发默认 3 分钟超时）：

```bash
# 1. 工作区局部 skills
"$SPECULAR_PYTHON" -I "$SPECULAR_ROOT/src/specular/skill_install.py" \
  --source "$SPECULAR_ROOT/skills" \
  --target "$SPECULAR_ROOT/.agents/skills"
"$SPECULAR_PYTHON" -I -B "$SPECULAR_ROOT/scripts/infra/runtime_setup.py" \
  skills "$SPECULAR_ROOT" "$SPECULAR_ROOT/.agents/skills"

# 2. 注册 3 个 MCP 服务并调整 timeoutSeconds=1800
for pair in \
  "tracedebugger:tools/trace_debugger" \
  "spec_analyzer:tools/spec_analyzer" \
  "inv_checking_tool:tools/inv_checking_tool"; do
  name="${pair%%:*}"
  rel="${pair#*:}"
  py="$SPECULAR_ROOT/$rel/.venv/bin/python"
  srv="$SPECULAR_ROOT/$rel/mcp_server.py"
  agy mcp add --env "SPECULAR_ROOT=$SPECULAR_ROOT" "$name" "$py" "$srv"
  "$SPECULAR_PYTHON" -I "$SPECULAR_ROOT/scripts/infra/setup_agy_mcp_timeout.py" \
    "$HOME/.gemini/config/mcp_config.json" "$name" "$SPECULAR_ROOT" "$py" "$srv" 1800
done
```

验证：`agy mcp list` 显示 `tracedebugger`、`spec_analyzer`、`inv_checking_tool` 均已启用，且 `cd "$SPECULAR_ROOT" && specular setup --check` 返回 `0`。

---

## 4. 在 `xlab/labs/` 上运行分析的标准工作流

### 4.1 准备干净的独立目标副本

`xlab` 根目录包含 `.gitmodules`，完整版 `specular run --keep-original` 会拒绝含子模块的仓库，且 Harness 插桩会修改源码。因此每次针对单个自包含 lab 运行前，先将其导出到 `.local/` 下的独立 Git 目录（保留原始 `xlab` 工作区干净）：

```bash
TARGET_DIR="$PWD/labs/k8s-lab/.local/specular-target"
rm -rf "$TARGET_DIR"
mkdir -p "$TARGET_DIR"
rsync -a --exclude='.local' --exclude='.git' "$PWD/labs/k8s-lab/" "$TARGET_DIR/"
git -C "$TARGET_DIR" init -q
git -C "$TARGET_DIR" config user.name "specular-runner"
git -C "$TARGET_DIR" config user.email "specular-runner@local"
git -C "$TARGET_DIR" add -A
git -C "$TARGET_DIR" commit -q -m "snapshot: labs/k8s-lab for specular analysis"
```

### 4.2 运行分析或全流水线（附资源护栏）

结合对应 lab 的建模指引（如 [labs/k8s-lab/docs/specular-guidance.md](k8s-lab/docs/specular-guidance.md)），显式限制 TLC 内存与并发度：

```bash
# 阶段 1 快速首跑（代码分析 → modeling-brief.md + analysis-report.md）
specular analyze \
  --agent=codex \
  --artifact="$TARGET_DIR" \
  --guidance="$PWD/labs/k8s-lab/docs/specular-guidance.md" \
  "k8s-lab|LiShuMing/xlab|Go|Kubernetes control plane (MVCC store, informer, workqueue, ReplicaSet, scheduler, kubelet)"

# 完整五阶段自主缺陷挖掘（分析 → TLA+ 建模 → Trace 插桩 → TLC 检验 → 代码级复现 → 分级）
specular run \
  --agent=codex \
  --run-id=k8s-lab-first-run \
  --tlc-memory-limit=32G \
  --tlc-worker-limit=16 \
  --artifact="$TARGET_DIR" \
  --guidance="$PWD/labs/k8s-lab/docs/specular-guidance.md" \
  "k8s-lab|LiShuMing/xlab|Go|Kubernetes control plane (MVCC store, informer, workqueue, ReplicaSet, scheduler, kubelet)"

# 切换 Antigravity CLI 跑同一流程
specular run --agent=agy --tlc-memory-limit=32G --tlc-worker-limit=16 \
  --artifact="$TARGET_DIR" \
  --guidance="$PWD/labs/k8s-lab/docs/specular-guidance.md" \
  "k8s-lab|LiShuMing/xlab|Go|Kubernetes control plane"
```

运行完成后，从 `$SPECULAR_ROOT/runs/<run-id>/pipeline-summary.md` 与 `<target>/.specular-output/confirmed-bugs.md` 审阅确认缺陷与复现测试；若需将复现用例和修复回合 `xlab`，请按各 lab 自己的 `AGENTS.md` 验证（例如 `cd labs/k8s-lab && go test -race -count=1 ./...`）。

### 4.3 轻量模式（`specular-lite`）

若只需单会话快速 TLA+ 建模与 TLC 检查（跳过 Trace 插桩与 MCP 服务），可直接复用同一份 JDK 21：

```bash
SPECULAR_LITE_JAVA="$HOME/.local/opt/jdk-21/bin/java" \
  "$SPECULAR_PYTHON" "$SPECULAR_ROOT/skills/specular-lite/scripts/tlc.py" --help
```
