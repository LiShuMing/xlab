# AGENTS.md — labs/verified-kernels（Tier 3 形式化验证底层内核实验台）

先读根 `RULES.md` 与 `AGENTS.md`，协同开发流程见 [LLM_WORKFLOW.md](LLM_WORKFLOW.md)。本目录围绕「规约契约 → 数学证明 → 零运行时开销机器码 → FFI 信任边界」机制展开对照实验，首个实验引擎为 Anthropic Rattle（后续可扩展 Lean 4、Rust+Verus 与 MoonBit 对照）。

## 1. 定位与 Non-Goals

- **定位**：验证形式化证明如何消除热点内核（编解码、边界检查、WAL 帧解析）的运行时检查开销，量化编译/证明成本，并实测 FFI Axiom 与空洞契约（Spec Loophole）失效边界。
- **Non-Goals**：不将 Rattle（官方标注为未审计、不维护的研究预览版）用于生产代码；不用 `x86-model` 模拟器替代真机编译常规 C++ 仓库；不把 Rattle 上游源码、OCI Rootfs 或 Bazel 缓存提交入库。

## 2. 内部架构与依赖方向

```text
image.lock.json + source-reference.json (OCI 镜像层 SHA 与上游 Rattle SHA 锚点)
  ├── bootstrap.py + env.sh       (无 Docker rust:1-bookworm OCI Rootfs + unshare/taskset/.local/bazelrc；支持 RATTLE_HOME / ~/xwork/rattle)
  ├── lab.py                      (统一 CLI：doctor / tracks / audit / run-examples / bench-compare / export-bench / diff / smoke)
  ├── 01-bounds-and-contracts/    (Phase 1 可实编运行的 `.rt` 样例：bounds_sum / varint_codec / spec_loophole_demo)
  ├── 02-verified-walkv-core/     (Phase 2 TinyKV CRC32C WAL + MVCC + Compaction，Rattle vs C++20 对拍)
  ├── 03-verified-hashmap/        (Phase 2 开放寻址 LinearMap，Rattle vs C++20 对拍)
  ├── 04-verified-cache/          (Phase 2 SIEVE & S3-FIFO 缓存淘汰引擎，Rattle vs C++20 对拍)
  ├── 05-verified-concurrency/    (Phase 2 4 线程 Chase-Lev 无锁双端队列 + 精确上限计数器，Rattle vs C++20 对拍)
  ├── LLM_WORKFLOW.md             (LLM 协同三道门禁工作流与防 Spec Loophole 规范)
  ├── tools/                      (doctor.py 体检、axioms_audit.py 公理审计、export_bench.py 报表导出)
  ├── tests/                      (零 Docker / 零网络离线单测：test_bootstrap / test_lab / test_verified_kernels_offline)
  └── docker/                     (备选：无 unshare 宿主时的 rust:1-bullseye 容器脚本)
```

- 允许依赖：`labs/libs`（`bench_report` v1.1 封装与回归 diff）与 `labs/lab-viewer`；禁止横向导入其它主题实验室源码。

## 3. 硬性不变量

1. **离线单测零外部依赖**：`tests/test_*.py` 必须在零网络、零 Docker、零 rootfs 下载的前提下确定性通过，并覆盖 OCI layer 安全边界、`lab.py` `tracks`/`diff` 以及对仓库内 `.rt` 样例的静态审计。
2. **老宿主机隔离与外部运行时发现**：在 `glibc < 2.28` / `Bash < 4.4` / `coreutils < 8.31` 宿主机上严禁裸跑 `./bootstrap.sh`，优先使用 `bootstrap.py` + `./env.sh`（支持自动发现 `RATTLE_HOME` 或 `~/xwork/rattle`，代码中严禁硬编码绝对家目录路径）；静态链接产出的 `rattle`/`antt` 可直接由 `PATH` 原生执行。
3. **资源护栏与产物全落 `.local/` 或 `RATTLE_HOME`**：`env.sh` 必须保持 `taskset` CPU 限制与 `.local/bazelrc`（`--output_user_root`、`--max_idle_secs`、`--host_jvm_args`、`--jobs`、`--local_resources=cpu=...`）；任何大缓存或构建产物严禁提交入库。
4. **公网合规**：任何脚本与文档不得硬编码内网镜像、私网代理地址或企业凭证；代理仅通过标准 `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` 环境变量透传。

## 4. 权威验证命令

```bash
make -C labs/verified-kernels doctor
make -C labs/verified-kernels test
make -C labs/verified-kernels test-rattle
make -C labs/verified-kernels bench-compare
make -C labs/verified-kernels lint
python3 tools/lab.py test verified-kernels
```

## 5. 复用边界

- 基准 JSON 封装、Schema 校验、ledger 追加与回归 `diff` 直接复用 `labs/libs/bench_report`（`SCHEMA_VERSION_V1_1`）；不重复手写校验或 diff 逻辑。
- OCI 镜像摘要锁定在 `image.lock.json`，上游 Rattle 提交与备选容器锚定在 `source-reference.json`，避免多处硬编码。

## 6. 已知陷阱（Pitfalls）

- **全仓库测试炸盘**：Rattle 全量 `bazel test //...` 可消耗数十至上百 GiB 磁盘与数小时时间，必须只针对具体目标（如 `//tests/programs/cat`、`//examples/zlib/...`）构建验证。
- **证明通过 ≠ 意图正确**：`ensures { true }` 等空洞契约或错误的 `extern "C"` 公理都能编译通过但失去安全意义，审查时必须同时运行 `python3 lab.py audit --fail-on-warning` 并人工核对规约。
