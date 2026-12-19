# xlab 多语言学习与工程架构演进路线图（ROADMAP）

本文件记录 `xlab` 非 `labs/` 语言目录的架构升级计划、验收标准与实测状态。
主题机制实验室总览见 [labs/README.md](labs/README.md)；仓库级规范见 [AGENTS.md](AGENTS.md) 与 [RULES.md](RULES.md)。

## 核心目标

1. **快速搭建与零阻力运行**：每个活跃语言目录均具备一致的最小入口（`README.md`、`AGENTS.md`、`Makefile` 中的 `doctor` / `test` / `fmt`），离线可复现，尽量零第三方外部依赖。
2. **可持续的语言特性学习路径**：以「惯用法（`idioms/`）+ 测试即文档 + 跨语言 Rosetta 对照（表达式 AST 常量折叠，保持错误语义）」为主线，把现代 Go / TypeScript / Python / Rust 与活跃 C++ 三件套（`cclab` + `algo` + `ccbench`）做成可长期演进的实验台。
3. **统一治理与分层边界**：清晰区分活跃树（Tier 1–2）与历史归档（Tier 4），并在 [tools/modules.toml](tools/modules.toml) 与 [tools/lab.py](tools/lab.py) 中提供统一清单与调度入口。

## 里程碑总览

| 阶段 | 范围 | 目标状态 | 状态 |
| --- | --- | --- | --- |
| **M1** | `cc/` 活跃三件套（`cclab` + `algo` + `ccbench`）与归档边界 | `cc/Makefile`、`cc/AGENTS.md`、`cc/algo` 多模式/脚手架/实测冒烟、`cc/ccbench` 去 `glog` + 修 Makefile/CMake | 已完成 |
| **M2** | `go/golab/` 现代 Go 1.26 单模块与惯用法套件 | `go.mod`、`.golangci.yml`、`idioms/`（接口泛型、迭代器、并发+`synctest`、Rosetta `expr`）、`-race` 测试 | 已完成 |
| **M3** | `typescript/` 零依赖语言实验台（新增顶层树） | Node 22 原生类型擦除 + `tsc --noEmit`、`idioms/`（类型体操+`expr`、异步资源、显式边界校验） | 已完成 |
| **M4** | `python/` 顶层规范与 `python/idioms/` 现代特性套件 | `python/{README,AGENTS,Makefile}`、`python/idioms/`（数据模型、Protocol/`match` `expr`、上下文、TaskGroup、`memoryview`） | 已完成 |
| **M5** | `rust/` 顶层导航、`rlab/Makefile` 与 `lib/idioms` crate | `rust/README.md`、`rust/rlab/Makefile`、零依赖 `idioms` crate（所有权/Pin、Typestate/GAT、迭代器、原子序、手写 Future、`expr`） | 已完成 |
| **M6** | `ocaml/`、`lean4/`、`shell/`、`java/` 一致性打磨 | `ocaml`/`lean4` 补 `AGENTS.md` + `Makefile`；`shell/` 补 `README`/`AGENTS`/`Makefile`；`java/README.md` 明确归档与未来扩展位 | 已完成 |
| **M7** | 仓级集成：`tools/modules.toml`、`tools/lab.py`、文档索引与全量验收 | `lab.py` 支持 `[trees.*]`、`PROJECTS.md`/`README.md`/`AGENTS.md` 与 `tools/test_*.py` 全绿 | 已完成 |

## 详细任务清单

### M1: `cc/` 活跃三件套（`cclab` + `algo` + `ccbench`）

- [x] 新增 [cc/AGENTS.md](cc/AGENTS.md) 与 [cc/Makefile](cc/Makefile)（`doctor`、`test`、`fmt-check`、`algo-smoke`、`ccbench-doctor`），更新 [cc/README.md](cc/README.md) 区分活跃三件套与 Tier 4 归档（`srlab/`、`projects/`、`extentions/`、`tools/`）。
- [x] 升级 [cc/algo/Makefile](cc/algo/Makefile)：支持 `MODE=debug|release|asan`、`STD` 自动探测（`c++20` / GCC 9 `c++2a` 兼容）、`bin/$(MODE)` 分离产物、真正编译并执行的 `smoke` / `test-oi` / `test-algo`、以及 `make new TYPE=algo|oi|leetcode|lcr NAME=...` 脚手架；保留 `run_*`、`test`、`help` 兼容。
- [x] 精简 [cc/algo/AGENTS.md](cc/algo/AGENTS.md) 至 55 行（保留数据结构与数据库引擎类比表、命名与不变量）。
- [x] 升级 [cc/ccbench/CMakeLists.txt](cc/ccbench/CMakeLists.txt) 与 [cc/ccbench/bench/CMakeLists.txt](cc/ccbench/bench/CMakeLists.txt)：移除未使用的 `glog`/`gtest` 强依赖、默认 `Release` 构建类型、兼容 `arm64`/`aarch64` 与可选 `-march=native`。
- [x] 修复 [cc/ccbench/Makefile](cc/ccbench/Makefile) 的 `bench_bench_*` 双重前缀 Bug 与缺失自动 CMake configure 问题；新增 `doctor`、`list`、`build`、`run NAME=... [JSON=1]`（输出落 `.local/results/`）、`new NAME=...`；补充 [cc/ccbench/README.md](cc/ccbench/README.md) 与 [cc/ccbench/AGENTS.md](cc/ccbench/AGENTS.md)。

### M2: `go/golab/` 现代 Go 1.26 实验台

- [x] 新增 [go/golab/go.mod](go/golab/go.mod)（Go 1.26.2、零外部依赖）、[go/golab/.golangci.yml](go/golab/.golangci.yml)、[go/golab/README.md](go/golab/README.md)、[go/golab/AGENTS.md](go/golab/AGENTS.md)。
- [x] 新增 `go/golab/idioms/` 四个带表驱动测试的包：`types`、`iterators`（`iter.Seq`/`slices`/`unique`）、`concurrency`（`context.WithCancelCause` + `testing/synctest` 确定性伪时钟测试）、`expr`（Rosetta 表达式 AST 常量折叠）。
- [x] 升级 [go/golab/Makefile](go/golab/Makefile)（`doctor`、`test` 强制 `-race`、`vet`、`fmt`、`bench`、`leetcode_<id>`）并同步更新 [tools/test_entrypoints.py](tools/test_entrypoints.py)。

### M3: `typescript/` 零依赖语言实验台

- [x] 新增 [typescript/package.json](typescript/package.json)、[typescript/tsconfig.json](typescript/tsconfig.json)、[typescript/README.md](typescript/README.md)、[typescript/AGENTS.md](typescript/AGENTS.md)、[typescript/Makefile](typescript/Makefile)，采用 `strict: true` + `noUncheckedIndexedAccess` + Node 22 原生 `node --test` 与 `tsc --noEmit`（零 `node_modules` 离线运行）。
- [x] 新增 `typescript/idioms/` 模块与测试：`01_type_system`（判别联合、`assertNever`、`infer`、branded types、`satisfies`、Rosetta `expr`）、`02_async_resources`（`AsyncIterable`、`AbortSignal`、LIFO `ResourceScope`）、`03_boundary_validation`（显式 `resolveRunSpec` 边界校验）。
- [x] 在 [tools/test_lab_isolation.py](tools/test_lab_isolation.py) 的 `SIBLING_ROOTS` 加入 `"typescript"`。

### M4: `python/` 顶层入口与 `python/idioms/`

- [x] 新增 [python/README.md](python/README.md)、[python/AGENTS.md](python/AGENTS.md)、[python/Makefile](python/Makefile)（明确活跃区 `idioms/` + `projects/{py-toydb,strata-review}` 与归档区 `pylab/` + `tools/`）。
- [x] 新增 [python/idioms/](python/idioms/README.md)（独立 `pyproject.toml`、纯标准库、强 `ruff format`）：`data_model`、`typing_protocols`（含 Rosetta `expr` `match`/`case` 折叠）、`iterators_context`、`asyncio_concurrency`（`TaskGroup` + `SingleFlight`）、`runtime_perf`（`memoryview`/`__slots__`）及完整 `unittest` 套件。

### M5: `rust/` 顶层导航与 `rust/rlab/lib/idioms`

- [x] 新增 [rust/README.md](rust/README.md) 与 [rust/rlab/Makefile](rust/rlab/Makefile)（`doctor`、`test`、`test-idioms`、`clippy`、`fmt`、`doc`、`bench`）。
- [x] 在 [rust/rlab/Cargo.toml](rust/rlab/Cargo.toml) 加入零依赖 workspace 成员 [rust/rlab/lib/idioms/](rust/rlab/lib/idioms/README.md)（继承 `workspace.lints`），覆盖 `ownership`（生命周期/`Cow`/`Pin`）、`traits`（Typestate/GAT/分发）、`iterators`（零分配 RLE 迭代器与结构化错误）、`atomics`（`Acquire`/`Release`）、`futures`（最小手写 `Future` + 安全 `Wake`）与 `expr`（Rosetta 表达式常量折叠）。

### M6: `ocaml/`、`lean4/`、`shell/`、`java/` 一致性打磨

- [x] 为 `ocaml/` 和 `lean4/` 补齐精简 `AGENTS.md` 与 `Makefile`（`doctor`、`build`、`test`、`run`）。
- [x] 为 `shell/` 补齐 [shell/README.md](shell/README.md)、[shell/AGENTS.md](shell/AGENTS.md)、[shell/Makefile](shell/Makefile)（`bash -n` + 可选 `shellcheck`，排除 `vendor/`）。
- [x] 更新 [java/README.md](java/README.md)，标明归档范围及未来新增现代 Java 17/21+ `java/idioms/` 的落点约定。

### M7: 仓级统一调度、索引同步与全量验证

- [x] 扩展 [tools/modules.toml](tools/modules.toml)（新增 `cc-algo`、`cc-ccbench`、`python-idioms`、`typescript`，补齐活跃树的 `offline_test` / `doctor`）。
- [x] 扩展 [tools/lab.py](tools/lab.py)，支持统一查看和调度 `[labs.*]` 与 `[trees.*]`（并保留 `bench` / `diff` / `dashboard` 契约），在 [tools/test_lab_contracts.py](tools/test_lab_contracts.py) 补充回归测试。
- [x] 同步更新 [PROJECTS.md](PROJECTS.md)、[README.md](README.md)、[AGENTS.md](AGENTS.md)、[tools/test_navigation.py](tools/test_navigation.py)、[tools/test_language_standards.py](tools/test_language_standards.py)。
- [x] 完成本机实测验收并如实记录结果（见下表）。

## 实测验收记录（2026-12-19）

| 模块 / 守卫 | 命令 | 结果 | 说明 |
| --- | --- | --- | --- |
| 仓库全量单测守卫 | `python3 -B -m unittest discover -s tools -p 'test_*.py' -v` | **PASS** (73/73) | 含 `test_ci_scope`、`test_lab_contracts`、`test_navigation`、`test_language_standards`、`test_entrypoints` |
| `cc/algo` | `make -C cc/algo smoke`、`MODE=asan test-oi`、`MODE=asan test-algo` | **PASS** | GCC 9.2.1 自动回落 `-std=c++2a`，ASan+UBSan 全通过 |
| `go/golab` | `make -C go/golab fmt vet test leetcode_433` | **PASS** | Go 1.26.2，4 个 `idioms/` 包 `-race` + `synctest` 全通过，`golangci-lint` 未安装（optional） |
| `typescript/` | `make -C typescript check` | **PASS** (11/11) | Node v22.18.0 + `tsc 6.0.3`，零 `node_modules` |
| `python/idioms` | `make -C python test lint` | **PASS** (12/12) | Python 3.12.13 + `ruff 0.17.3`（check + format 全通过） |
| `rust/rlab` (`idioms`) | `make -C rust/rlab test-idioms clippy-idioms doc` + `cargo fmt -p idioms -- --check` | **PASS** (13 unit + 1 doc) | Rust 1.94.0，`clippy -D warnings` 零告警 |
| `shell/` | `make -C shell lint` | **PASS** (`bash -n`) | 10 个一等脚本语法全过；`shellcheck` 本机未安装（`SKIP`） |
| `cc/ccbench` | `make -C cc/ccbench doctor list` | **BLOCKED (build)** | `doctor`/`list` 正常；`cc/thirdparty/benchmark` 子模块在本机未初始化，未执行 CMake 编译 |
| `ocaml/`、`lean4/` | `make -C ocaml doctor`、`make -C lean4 doctor` | **BLOCKED (toolchain)** | 本机未执行 `setup-learning.sh` 安装工具链，`doctor` 清晰提示激活命令 |

## 后续可选演进（Backlog）

- **CI 接入（需单独授权修改 `.github/workflows/`）**：获授权后将 `python/idioms/**` 加入 `core-quality.yml`（并同步启用 `tools/modules.toml` 中 `python-idioms` 的 `ruff_paths`），以及按需接入 `typescript/`、`go/golab`、`cc/algo smoke`。
- **跨语言 Rosetta 专题扩展**：在 `expr` 常量折叠之外，按需扩展第二个跨语言对照题（如带 TTL/淘汰策略的 LRU Cache 或迷你事件循环）。
- **现代 Java 21+ `java/idioms/`**：若后续重拾 JVM 学习（虚拟线程、Record Patterns、FFM API），按本路线图的零重框架原则落于 `java/idioms/`。
