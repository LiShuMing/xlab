# xlab 多语言学习与工程架构演进路线图（ROADMAP）

本文件记录 `xlab` 非 `labs/` 语言目录的架构升级计划、验收标准与实测状态。
主题机制实验室总览见 [labs/README.md](labs/README.md)；仓库级规范见 [AGENTS.md](AGENTS.md) 与 [RULES.md](RULES.md)。

## 核心目标

1. **快速搭建与零阻力运行**：每个活跃语言目录均具备一致的最小入口（`README.md`、`AGENTS.md`、`Makefile` 中的 `doctor` / `test` / `fmt`），离线可复现，零外部运行时依赖。
2. **可持续的语言特性学习路径**：以「惯用法（`idioms/`）+ 测试即文档 + 三组跨语言对照小作业（#1 表达式 AST 常量折叠、#2 可注入时钟的 TTL-aware LRU Cache、#3 **8 语言统一零依赖 Mini-WAL MVCC Key-Value 引擎**，含 Lean 4 压缩等价性定理证明）」为主线，将现代 Go / TypeScript / Python / Rust / Java 21 / C++20 / OCaml / Lean 4 串成统一实验台。
3. **统一治理与依赖自检**：通过 [tools/check_toolchains.py](tools/check_toolchains.py) 与 [tools/setup_tools.sh](tools/setup_tools.sh) 统一检测/安装跨语言编译器、Linter、Formatter、Temurin JDK 21 与固定子模块，并在 [tools/modules.toml](tools/modules.toml) 与 [tools/lab.py](tools/lab.py) 中提供统一调度入口。

## 里程碑总览

| 阶段 | 范围 | 目标状态 | 状态 |
| --- | --- | --- | --- |
| **M1** | `cc/` 活跃三件套（`cclab` + `algo` + `ccbench`）与归档边界 | `cc/Makefile`、`cc/AGENTS.md`、`cc/algo`（含 `algo_rosetta_walkv`）、`cc/ccbench` 去 `glog`/`gtest` + 7 项全编 | 已完成 |
| **M2** | `go/golab/` 现代 Go 1.26 单模块与惯用法套件 | `go.mod`、`.golangci.yml`、`idioms/{types,iterators,concurrency,expr,lru,walkv}`、`-race` + `golangci-lint v2` 零告警 | 已完成 |
| **M3** | `typescript/` 零依赖语言实验台（新增顶层树） | Node 22 原生执行 + `tsc --noEmit`、`idioms/`（类型体操+`expr`、异步资源、边界校验、`lru`、`walkv`） | 已完成 |
| **M4** | `python/` 顶层规范与 `python/idioms/` 现代特性套件 | `python/{README,AGENTS,Makefile}`、`python/idioms/`（数据模型、Protocol/`match` `expr`、上下文、TaskGroup、`memoryview`、`lru_cache`、`wal_kv`） | 已完成 |
| **M5** | `rust/` 顶层导航、`rlab/Makefile` 与 `lib/idioms` crate | `rust/README.md`、`rust/rlab/Makefile`、零依赖 `idioms` crate（所有权/Pin、Typestate/GAT、迭代器、原子序、手写 Future、`expr`、零 `unsafe` 链表 `lru`、`wal_kv`） | 已完成 |
| **M6** | `ocaml/`、`lean4/`、`shell/`、`java/idioms/` 全面补齐 | `ocaml`/`lean4` 自动激活 `learning-env.sh` + `wal_kv`（含 Lean 4 压缩证明）；`shell/` 过 `shellcheck`；零依赖 Java 21 LTS `java/idioms/` 落地实测 | 已完成 |
| **M7** | 仓级集成：`tools/modules.toml`、`tools/lab.py`、文档索引与守卫 | `lab.py` 支持 `[trees.*]` 与 `env`、`PROJECTS.md`/`README.md`/`AGENTS.md` 与 `tools/test_*.py` 全绿 | 已完成 |
| **M8** | 统一依赖检测/安装、全工具代码规范 Review 与 8 语言统一作业 | [tools/check_toolchains.py](tools/check_toolchains.py)、[tools/setup_tools.sh](tools/setup_tools.sh)（含 `jdk`）、[docs/notes/rosetta-wal-kv.md](docs/notes/rosetta-wal-kv.md) 对照学习指南 | 已完成 |

## 实测验收记录（2026-12-19）

| 模块 / 守卫 | 命令 | 结果 | 说明 |
| --- | --- | --- | --- |
| 统一依赖体检 | `python3 tools/lab.py env` | **PASS** | `required=0, recommended=0` 缺失；自动发现 `~/.local/opt/jdk-21` 与 `~/.local/share/xlab-learning` |
| 仓库全量单测守卫 | `python3 -B -m unittest discover -s tools -p 'test_*.py' -v` | **PASS** (78/78) | 含 `test_toolchains.py` 及全部治理/导航/卫生守卫 |
| `cc/cclab` | `bash cc/cclab/build.sh RELEASE`（conda GCC 16.2.0） | **PASS** (21/21) | 需 GCC 10+ 支持 C++20 `<ranges>`/`requires`；21/21 GoogleTest 全通过 |
| `cc/algo` | `make -C cc/algo smoke`、`MODE=asan test-oi`、`MODE=asan test-algo` | **PASS** | 含 `algo_rosetta_walkv`（ASan+UBSan），`make -C cc fmt-check` 零告警 |
| `cc/ccbench` | `make -C cc/ccbench build` + `run NAME=bench_string` | **PASS** (7/7) | 无 `glog`/`gtest`，7 个 benchmark 全部编译链接并通过运行验证 |
| `go/golab` | `make -C go/golab fmt lint test leetcode_433` | **PASS** (6 包) | Go 1.26.2 `-race` + `synctest` + `walkv` + `golangci-lint v2.16.0` 0 issues |
| `typescript/` | `make -C typescript check` | **PASS** (17/17) | Node v22.18.0 + `tsc 6.0.3`，含 `05_rosetta_walkv`，零 `node_modules` |
| `python/idioms` | `make -C python test lint` | **PASS** (18/18) | Python 3.12 + `ruff 0.17.3`，含 `wal_kv`（check + format 全通过） |
| `rust/rlab` | `cargo fmt --all -- --check`、`clippy -p idioms -D warnings`、`test -p idioms` | **PASS** (19+1) | Rust 1.94.0，含 `wal_kv`，全 9 crate 零告警 |
| `java/idioms` | `make -C java/idioms doctor test` | **PASS** (7/7) | Temurin JDK 21.0.13.1 LTS，`-Xlint:all -Werror` + `-ea` 零外部 jar |
| `ocaml/` | `make -C ocaml doctor test` | **PASS** | OCaml 5.5.2 + Dune 3.24.2，含持久化 `Wal_kv`（黄金线协议与 MVCC/压缩/篡改校验全过） |
| `lean4/` | `make -C lean4 doctor test` | **PASS** | Lean 4.35.0 + Lake 5.0.0，内核证明 `Xlab.WalKv.compact_preserves_lookup` 与 `foldConstants_correct` 全通过 |
| `shell/` & `tools/*.sh` | `make -C shell lint`、`shellcheck -S warning tools/*.sh` | **PASS** | `bash -n` 与 `shellcheck 0.12.0 -S warning` 全部零告警 |

## CI 集成状态（2026-12-20）

- 已将 `python/idioms/**`、`typescript/**`、`go/golab`（`gofmt` + `go vet` + `go test -race`）、`java/idioms/**`、`cc/algo/**`（ASan）、`cc/ccbench/**`（pinned Google Benchmark）、`shell/**/*.sh`（`shellcheck`）以及 Wave 2 零依赖离线套件与 `labs/{ROADMAP,CHANGELOG}.html` 新鲜度检查纳入 `.github/workflows/core-quality.yml` 与 `.github/workflows/repository-checks.yml`。
