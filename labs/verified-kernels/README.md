# `labs/verified-kernels/` — 形式化验证的高性能底层内核实验台

本实验台聚焦一个面向 AI 编程时代的核心系统机制：**如何通过数学契约与形式化证明，把底层热点内核的安全保障从运行时（边界检查 / ASan / 单元测试）前移到编译期，并量化其性能收益、证明成本与 FFI 信任边界**。

实验以 **Anthropic Rattle**（类 Rust 依赖类型系统语言 + AnTT 证明助手 + 形式化 `x86-model`，研究预览版）作为首个端到端验证引擎，并与本仓库已有的 `lean4/Xlab/WalKv.lean`、C++20 / Rust 基准形成对照。

## 宿主机先决条件与隔离底座

- **离线工具与单测**：Python 3.11+（纯标准库，零 Docker / 零网络依赖）。
- **主推隔离底座（无 Docker OCI Rootfs，对齐 `labs/daft` 实践）**：
  - 通过 [`bootstrap.py`](bootstrap.py) + [`image.lock.json`](image.lock.json) 从 AWS Public ECR 拉取并逐层校验 SHA-256 的官方 **`rust:1-bookworm`**（`glibc 2.36`、`Bash 5.2`、`coreutils 9.1`、`gcc 12`、`rustc`/`cargo`/`rustup`），解压至 `.local/rootfs`（或独立运行时目录 `~/xwork/rattle/rootfs`，支持通过 `RATTLE_HOME` 自动发现）。
  - 通过 [`env.sh`](env.sh) 使用 Linux 无特权 `unshare --user --map-root-user --mount --pid --fork` + `chroot` + `taskset` CPU 亲和性限制（默认 `VK_LAB_CPUS=8`）+ 自动生成的 `.local/bazelrc` 护栏（固定 `--output_user_root`、`--max_idle_secs=1800`、`--host_jvm_args=-Xmx8g`、`--jobs`、`--local_resources=cpu=...`）执行。
  - **独立静态编译器直跑**：Rattle 自举产出的 `rattle`（107 MiB）与 `antt`（59 MiB）均为静态链接（static-PIE musl）x86-64 Linux 可执行文件，其编译出的目标程序也不依赖 glibc；一旦放入 `PATH`（例如 `~/.local/bin/rattle` 指向 `~/xwork/rattle/src/rattle/build/rattle`），即可在旧宿主机（`glibc 2.17`）上**免容器直接编译与运行 `.rt` 程序**。
- **硬件要求（运行/自举 Rattle）**：`x86_64` Linux、`AVX2`（官方 `zlib` AVX-512 内核还需 `AVX-512`）、运行建议 16 GiB RAM、源码自举建议 **32 GiB+ RAM** 与 **100 GiB 可用磁盘**。
- **备选底座（Docker）**：若宿主机禁用无特权 `unshare --user`，仍可使用保留的 [`docker/`](docker/Dockerfile)（`rust:1-bullseye` + Bazelisk）作为备选方案。

## 目录结构（Phase 0–2 已落地）

| 路径 | 职责 |
| --- | --- |
| [bootstrap.py](bootstrap.py) | 无 Docker 拉取并校验 `image.lock.json` 锁定的 `rust:1-bookworm` OCI Rootfs，生成 `.local/bazelrc` |
| [image.lock.json](image.lock.json) | 锁定 `public.ecr.aws/docker/library/rust:1-bookworm` linux/amd64 manifest digest 与各层 SHA-256 |
| [env.sh](env.sh) | `unshare` + `taskset` + `.local/bazelrc` 护栏隔离运行器（自动发现 `RATTLE_HOME` / `.local` / `~/xwork/rattle`） |
| [lab.py](lab.py) | 统一 CLI：`doctor`、`tracks`、`audit`、`run-examples`、`bench-compare`、`export-bench`、`diff`、`smoke` |
| [LLM_WORKFLOW.md](LLM_WORKFLOW.md) | LLM × 形式化验证内核协同工作流（三道门禁闭环、防 Spec Loophole、6 原语与日常 Checklist） |
| [01-bounds-and-contracts/](01-bounds-and-contracts/README.md) | Phase 1 可实编运行的 Rattle `.rt` 样例（`bounds_sum`、`varint_codec`）与 `spec_loophole_demo` 审计反例 |
| [02-verified-walkv-core/](02-verified-walkv-core/README.md) | Phase 2 TinyKV WAL 帧编解码（Castagnoli CRC32C）、MVCC 快照与 Compaction（Rattle vs C++20 同校验和对拍） |
| [03-verified-hashmap/](03-verified-hashmap/README.md) | Phase 2 开放寻址 `LinearMap`（SplitMix64 `Mix` + 墓碑 + 去边界检查探查，Rattle vs C++20 同校验和对拍） |
| [04-verified-cache/](04-verified-cache/README.md) | Phase 2 SIEVE（NSDI'24）与 S3-FIFO（SOSP'23）缓存淘汰引擎（连续槽位池 + 复用 `LinearMap`，Rattle vs C++20 对拍） |
| [05-verified-concurrency/](05-verified-concurrency/README.md) | Phase 2 无锁并发结构：4 线程 Chase-Lev 工作窃取队列 + `perfbook` 原子打包精确上限计数器（Rattle vs C++20 对拍） |
| [source-reference.json](source-reference.json) | 锁定上游 `anthropics/rattle` 提交 SHA、OCI Rootfs 与备选 Docker 镜像锚点 |
| [tools/doctor.py](tools/doctor.py) | 宿主机硬件/系统版本、`PATH`/外部 `~/xwork/rattle` 与 OCI Rootfs、Docker 备选一键体检 |
| [tools/axioms_audit.py](tools/axioms_audit.py) | 离线审计 `.verdict.axioms` 外部公理与 `.rt` 空洞契约（Spec Loophole）风险 |
| [tools/export_bench.py](tools/export_bench.py) | 复用 `labs/libs/bench_report` 导出并校验 `bench-report-v1.1` JSON |
| [tests/](tests/) | 零 Docker、零网络离线单测（`test_bootstrap.py`、`test_lab.py`、`test_verified_kernels_offline.py`） |
| [docker/](docker/) | 备选方案：禁用 `unshare` 时的 `rust:1-bullseye` Docker 容器构建与运行脚本 |
| [RESULTS.md](RESULTS.md) | 实测基线、OCI Rootfs 冒烟、5 阶段自举与 Phase 1 `.rt` 实编运行记录 |

## 阶段规划（Phase 0–3）

运行 `python3 labs/verified-kernels/lab.py tracks` 可查看结构化分阶段实验列表与对应命令：

- **Phase 0（已完成）**：无 Docker OCI Rootfs 基座、`lab.py`、`LLM_WORKFLOW.md`、离线单测与 Rattle 5 阶段逐字节一致自举（产出 `rattle` + `antt` 并放入默认 `PATH`）。
- **Phase 1（已落地首版 [`01-bounds-and-contracts/`](01-bounds-and-contracts/README.md)）**：落地 `bounds_sum`（原生 Rattle `#![never_panics]` + `requires`/`ensures`）、`varint_codec`（`#![dialect(Rust)]` LEB128 编解码）与 `spec_loophole_demo` 审计反例；后续继续补充全证明 vs `--unproved` / C++20 `-O3` 性能账。
- **Phase 2（已落地 4 大核心对拍实验）**：[`02-verified-walkv-core/`](02-verified-walkv-core/README.md)（TinyKV WAL/CRC32C/MVCC/Compaction）、[`03-verified-hashmap/`](03-verified-hashmap/README.md)（开放寻址 `LinearMap`）、[`04-verified-cache/`](04-verified-cache/README.md)（SIEVE & S3-FIFO 缓存引擎）与 [`05-verified-concurrency/`](05-verified-concurrency/README.md)（4 线程 Chase-Lev 无锁双端队列 + 精确上限计数器），均已跑通 Rattle dev/`-O3` vs C++20 `-O3` 同校验和对拍与 `bench-report-v1.1` 导出。
- **Phase 3（计划目录 `03-ffi-and-pitfalls/`）**：通过 `extern "C"` 将带证明内核接入 C++20 基准程序，审计 `.verdict.axioms`，并建设“空洞契约 / FFI 越界失效画廊”及 `x86-model` 模拟吞吐观测。

## 常用命令

```sh
# 1. 环境体检与查看分阶段实验路线
python3 labs/verified-kernels/lab.py doctor
python3 labs/verified-kernels/lab.py tracks

# 2. 离线单测与静态检查（无需 Docker / 无需网络）
make -C labs/verified-kernels test
make -C labs/verified-kernels lint

# 3. 编译、运行并审计 Phase 1–2 真实 Rattle `.rt` 样例，并执行 Rattle vs C++20 绑核对拍
make -C labs/verified-kernels test-rattle
make -C labs/verified-kernels bench-compare
make -C labs/verified-kernels smoke-cat-direct

# 4. 首次在空白机器搭建无 Docker OCI Rootfs 与进入隔离环境
python3 labs/verified-kernels/bootstrap.py
./labs/verified-kernels/env.sh

# 5. 导出 bench-report-v1.1 JSON 与回归 diff 对比
python3 labs/verified-kernels/lab.py export-bench --demo-offline
python3 labs/verified-kernels/lab.py diff <baseline.json> <candidate.json> --fail-on-regression
```
