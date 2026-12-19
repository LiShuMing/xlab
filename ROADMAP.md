# xlab 多语言学习与工程架构演进路线图（ROADMAP）

本文件记录 `xlab` 非 `labs/` 语言目录的架构升级计划、验收标准与实测状态。
主题机制实验室总览见 [labs/README.md](labs/README.md)；仓库级规范见 [AGENTS.md](AGENTS.md) 与 [RULES.md](RULES.md)。

## 核心目标

1. **快速搭建与零阻力运行**：每个活跃语言目录均具备一致的最小入口（`README.md`、`AGENTS.md`、`Makefile` 中的 `doctor` / `test` / `fmt`），离线可复现，零外部运行时依赖。
2. **可持续的语言特性学习路径**：以「惯用法（`idioms/`）+ 测试即文档 + 双跨语言 Rosetta 对照（#1 表达式 AST 常量折叠、#2 可注入时钟的 TTL-aware LRU Cache）」为主线，把现代 Go / TypeScript / Python / Rust 与活跃 C++ 三件套（`cclab` + `algo` + `ccbench`）做成可长期演进的实验台。
3. **统一治理与依赖自检**：通过 [tools/check_toolchains.py](tools/check_toolchains.py) 与 [tools/setup_tools.sh](tools/setup_tools.sh) 统一检测/安装跨语言编译器、Linter、Formatter 与固定子模块，并在 [tools/modules.toml](tools/modules.toml) 与 [tools/lab.py](tools/lab.py) 中提供统一调度入口。

## 里程碑总览

| 阶段 | 范围 | 目标状态 | 状态 |
| --- | --- | --- | --- |
| **M1** | `cc/` 活跃三件套（`cclab` + `algo` + `ccbench`）与归档边界 | `cc/Makefile`、`cc/AGENTS.md`、`cc/algo` 多模式/脚手架/实测冒烟、`cc/ccbench` 去 `glog`/`gtest` + 7 项全编 | 已完成 |
| **M2** | `go/golab/` 现代 Go 1.26 单模块与惯用法套件 | `go.mod`、`.golangci.yml`、`idioms/{types,iterators,concurrency,expr,lru}`、`-race` + `golangci-lint v2` 零告警 | 已完成 |
| **M3** | `typescript/` 零依赖语言实验台（新增顶层树） | Node 22 原生执行 + `tsc --noEmit`、`idioms/`（类型体操+`expr`、异步资源、边界校验、Rosetta `lru`） | 已完成 |
| **M4** | `python/` 顶层规范与 `python/idioms/` 现代特性套件 | `python/{README,AGENTS,Makefile}`、`python/idioms/`（数据模型、Protocol/`match` `expr`、上下文、TaskGroup、`memoryview`、`lru_cache`） | 已完成 |
| **M5** | `rust/` 顶层导航、`rlab/Makefile` 与 `lib/idioms` crate | `rust/README.md`、`rust/rlab/Makefile`、零依赖 `idioms` crate（所有权/Pin、Typestate/GAT、迭代器、原子序、手写 Future、`expr`、零 `unsafe` 索引链表 `lru`） | 已完成 |
| **M6** | `ocaml/`、`lean4/`、`shell/`、`java/` 一致性打磨 | `ocaml`/`lean4` 自动激活 `learning-env.sh` 的 `Makefile` + `AGENTS.md`；`shell/` 补 `README`/`AGENTS`/`Makefile` 且过 `shellcheck`；`java/README.md` 明确归档与扩展位 | 已完成 |
| **M7** | 仓级集成：`tools/modules.toml`、`tools/lab.py`、文档索引与守卫 | `lab.py` 支持 `[trees.*]` 与 `env`、`PROJECTS.md`/`README.md`/`AGENTS.md` 与 `tools/test_*.py` 全绿 | 已完成 |
| **M8** | 统一依赖检测/安装与全工具代码规范 Review | [tools/check_toolchains.py](tools/check_toolchains.py)、[tools/setup_tools.sh](tools/setup_tools.sh)、本机补齐 `shellcheck`/`golangci-lint`/`clang-format` 与双子模块，全语言格式/静态分析收敛 | 已完成 |

## 详细任务清单

### M1–M7: 多语言架构升级与双 Rosetta 对照

- [x] **M1 (`cc/`)**：[cc/AGENTS.md](cc/AGENTS.md)、[cc/Makefile](cc/Makefile)、[cc/README.md](cc/README.md)；[cc/algo/Makefile](cc/algo/Makefile)（`MODE=debug|release|asan`、`STD` 自动探测、`smoke`/`test-oi`/`test-algo`/`new`）与 55 行 [cc/algo/AGENTS.md](cc/algo/AGENTS.md)；[cc/ccbench/CMakeLists.txt](cc/ccbench/CMakeLists.txt) 去 `glog`/`gtest` 并修复 [cc/ccbench/Makefile](cc/ccbench/Makefile) `bench_bench_*` Bug，补齐 [cc/ccbench/README.md](cc/ccbench/README.md) 与 [cc/ccbench/AGENTS.md](cc/ccbench/AGENTS.md)。
- [x] **M2 (`go/golab/`)**：[go/golab/go.mod](go/golab/go.mod)、[go/golab/.golangci.yml](go/golab/.golangci.yml)、[go/golab/README.md](go/golab/README.md)、[go/golab/AGENTS.md](go/golab/AGENTS.md)、[go/golab/Makefile](go/golab/Makefile)，以及 5 个包：`types`、`iterators`、`concurrency`（含 `testing/synctest`）、`expr`、`lru`。
- [x] **M3 (`typescript/`)**：[typescript/package.json](typescript/package.json)、[typescript/tsconfig.json](typescript/tsconfig.json)、[typescript/README.md](typescript/README.md)、[typescript/AGENTS.md](typescript/AGENTS.md)、[typescript/Makefile](typescript/Makefile)，以及 4 组测试套件：`01_type_system`（含 `expr`）、`02_async_resources`、`03_boundary_validation`、`04_rosetta_lru`。
- [x] **M4 (`python/`)**：[python/README.md](python/README.md)、[python/AGENTS.md](python/AGENTS.md)、[python/Makefile](python/Makefile) 与 [python/idioms/](python/idioms/README.md)（`data_model`、`typing_protocols` 含 `expr`、`iterators_context`、`asyncio_concurrency`、`runtime_perf`、`lru_cache`）。
- [x] **M5 (`rust/`)**：[rust/README.md](rust/README.md)、[rust/rlab/Makefile](rust/rlab/Makefile) 与零依赖 workspace crate [rust/rlab/lib/idioms/](rust/rlab/lib/idioms/README.md)（`ownership`、`traits`、`iterators`、`atomics`、`futures`、`expr`、`lru`）。
- [x] **M6 (`ocaml/`, `lean4/`, `shell/`, `java/`)**：`ocaml/` 与 `lean4/` 的 `AGENTS.md` + 自动激活 `learning-env.sh` 的 `Makefile`；`shell/` 的 [README.md](shell/README.md)、[AGENTS.md](shell/AGENTS.md)、[Makefile](shell/Makefile)；[java/README.md](java/README.md) 归档与扩展位说明。
- [x] **M7 (仓级统一治理)**：[tools/modules.toml](tools/modules.toml)、[tools/lab.py](tools/lab.py)、[PROJECTS.md](PROJECTS.md)、[README.md](README.md)、[AGENTS.md](AGENTS.md)、[docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md) 及 `tools/test_*.py`。

### M8: 统一依赖环境检测/安装与全代码规范 Review

- [x] 新增 [tools/check_toolchains.py](tools/check_toolchains.py)（单一真源读取 `tools/modules.toml` + `ocaml/.ocaml-version` + `lean4/lean-toolchain`，支持 `--group`/`--json`/`--strict` 与未激活路径探测）并接入 `python3 tools/lab.py env`。
- [x] 新增 [tools/setup_tools.sh](tools/setup_tools.sh)（零 `sudo` 用户目录安装：`shellcheck`、`golangci-lint` v2、`clang-format`、`ruff`、固定子模块、委托 `setup-learning.sh`，支持 `--dry-run`/`--prefix`/`XLAB_GIT_USE_SSH=1`）及离线单测 [tools/test_toolchains.py](tools/test_toolchains.py)。
- [x] 全工具静态分析与代码 Review 修复：
  - Go：修复 `go/golab/idioms/concurrency/concurrency.go` `SA4011` 标签跳出，`golangci-lint v2.16.0` 零告警。
  - C++：修复 `cc/cclab/src/common/consistent_hash/consistent_hash.cc` 有符号比较、无效 `uint32 < 0` 死代码与空节点 `serverNodes.begin()` 解引用 UB；按根 `.clang-format` 统一格式化 `cc/ccbench/bench/*.cpp` 与 `cc/algo/src/oi/*.{cc,h}`，`make -C cc fmt-check` 零告警。
  - Shell：清理 `shell/bin/{scp,ssh}.sh` 未使用变量、未加引号展开及硬编码私网 IP 注释，`shellcheck 0.12.0 -S warning` 在 `tools/*.sh` 与 `shell/` 全绿。
  - Rust：全 9-crate `rust/rlab` 工作区 `cargo fmt --all -- --check` 零差异、`cargo clippy --workspace --all-targets -- -D warnings` 零告警。
  - Python：`tools/`、`python/idioms/`、`python/projects/strata-review/` 全量 `ruff check` 与 `ruff format --check` 零差异。

## 实测验收记录（2026-12-19）

| 模块 / 守卫 | 命令 | 结果 | 说明 |
| --- | --- | --- | --- |
| 统一依赖体检 | `python3 tools/lab.py env` | **PASS** | `ok=25, activate=4, warn=0, missing(required=0, recommended=0, optional=3)` |
| 仓库全量单测守卫 | `python3 -B -m unittest discover -s tools -p 'test_*.py' -v` | **PASS** (78/78) | 含新增 `test_toolchains.py` 及全部治理/导航/卫生守卫 |
| `cc/cclab` | `bash cc/cclab/build.sh RELEASE`（conda GCC 16.2.0） | **PASS** (21/21) | 需 GCC 10+ 支持 C++20 `<ranges>`/`requires`；21/21 GoogleTest 全通过 |
| `cc/algo` | `make -C cc/algo smoke`、`MODE=asan test-oi`、`MODE=asan test-algo` | **PASS** | GCC 9.2.1 自动回落 `-std=c++2a`，ASan+UBSan 全通过，`make -C cc fmt-check` 零告警 |
| `cc/ccbench` | `make -C cc/ccbench build` + `run NAME=bench_string` | **PASS** (7/7) | 无 `glog`/`gtest`，7 个 benchmark 全部编译链接并通过运行验证 |
| `go/golab` | `make -C go/golab fmt lint test leetcode_433` | **PASS** (5 包) | Go 1.26.2 `-race` + `synctest` + `golangci-lint v2.16.0` 0 issues |
| `typescript/` | `make -C typescript check` | **PASS** (14/14) | Node v22.18.0 + `tsc 6.0.3`，零 `node_modules` |
| `python/idioms` | `make -C python test lint` | **PASS** (15/15) | Python 3.12 + `ruff 0.17.3`（check + format 全通过） |
| `rust/rlab` | `cargo fmt --all -- --check`、`clippy --workspace -D warnings`、`test -p idioms` | **PASS** (16+1) | Rust 1.94.0，全 9 crate 零告警，16 单元 + 1 doctest 全通过 |
| `ocaml/` | `make -C ocaml doctor test` | **PASS** | 自动激活 OCaml 5.5.2 + Dune 3.24.2，测试与演示全通过 |
| `lean4/` | `make -C lean4 doctor test` | **PASS** | 自动激活 Lean 4.35.0 + Lake 5.0.0，64 运行期 + 6 编译期定理检查通过 |
| `shell/` & `tools/*.sh` | `make -C shell lint`、`shellcheck -S warning tools/*.sh` | **PASS** | `bash -n` 与 `shellcheck 0.12.0 -S warning` 全部零告警 |

## 剩余可选演进（需显式环境或授权）

- **CI 接入（需单独授权修改 `.github/workflows/`）**：获授权后可将 `python/idioms/**` 接入 `core-quality.yml`（并启用 `tools/modules.toml` 中 `python-idioms` 的 `ruff_paths`），以及接入 `typescript/`、`go/golab`、`cc/algo smoke`。
- **现代 Java 21+ `java/idioms/`**：当前本机仅装有 JRE 1.8（无 `javac >= 17`），待配置 JDK 17/21+ 后按 [java/README.md](java/README.md) 约定补齐。
