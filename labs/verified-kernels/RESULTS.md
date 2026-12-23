# `labs/verified-kernels` — 实测结果记录

本文件记录 `labs/verified-kernels` 各阶段的实机测量数据、OCI Rootfs 拉取/冒烟耗时、Rattle 自举结果与 `.rt` 样例实测。所有数据均以实测日志为准，未执行或受限项明确标注状态。

## Phase 0：无 Docker OCI Rootfs 底座、5 阶段自举与独立运行时迁移

- **日期**：2026-12-21 – 2026-12-22
- **测试宿主**：`Linux/x86_64`，88 核，503.5 GiB RAM（可用 500 GiB），`AVX2=yes` / `AVX-512=yes`，宿主机 userland `glibc 2.17` / `Bash 4.2` / `coreutils 8.22`（`unshare --user` 可用，Docker `20.10.18` 仅保留作备选）
- **上游锚点**：`anthropics/rattle` @ `3237c1496bb7566637d2bacf51c67d8c984d4e56`（`Apache-2.0`，Research Preview）
- **主推 OCI Rootfs 底座**：`public.ecr.aws/docker/library/rust:1-bookworm` @ `sha256:0a933300da219c824fb1c34a4ffef9a6579eaab7ddbf175c3f8db68ddab345c6`（5 层合计 546.4 MiB，锁定于 `image.lock.json`）
- **独立运行时布局**：已将编译环境（11.6 GiB：`src/`、`rootfs/`、`oci-blobs/`、`bin/`、`home/`、`cargo-home/`、`bazel-cache/`、`bazel-repo-cache/`、`env.sh`）迁移至 `~/xwork/rattle/`，并将静态链接的 `rattle`、`antt` 及 `rattle-env` 暴露至 `~/.local/bin/`（默认 `PATH` 可直接调用），同时在 `~/.bashrc` 导出 `RATTLE_HOME` 与 `RATTLE_STDLIB`。

| 项目 | 状态 | 实测结果 | 备注 |
| --- | --- | --- | --- |
| 宿主机与隔离体检（`python3 lab.py doctor`） | **PASS** | `Runtime: source=external:~/xwork/rattle, rattle_bin=yes`，零告警零阻断 | 自动发现外部 `~/xwork/rattle` 与 `PATH` 中的 `rattle` |
| 无 Docker OCI Rootfs 拉取与解压（`python3 bootstrap.py --no-proxy`） | **PASS** | **66.6s**（5 层 546.4 MiB 全量 SHA-256 校验通过） | 保留 Bookworm 原生 CA 证书束，二次执行幂等返回 `Rootfs ready` |
| OCI Rootfs 工具链与护栏冒烟（`./env.sh` / `rattle-env`） | **PASS** | `rootfs_ready=yes` / `rattle_env_ready=yes` | `glibc 2.36`、`Bash 5.2.15`、`coreutils 9.1`、`gcc 12.2.0`、`rustc 1.100.1`、`bazel 9.3.1`；`VK_LAB_CPUS` 联动 `taskset` 与 `.local/bazelrc` |
| Rattle 源码克隆与 `antt` 工具链准备 | **PASS** | 克隆 **48s**（`3237c1496`）；`nightly-2026-08-15` + `musl` 31s；15 crates 已缓存 | 经公共 USTC rustup 镜像安装 `x86_64-unknown-linux-musl` |
| Rattle 全量 5 阶段自举（`VK_LAB_CPUS=32 make bootstrap`） | **PASS** | 总耗时 **4h 23m 51s**（Stage 0 耗时 23m 49s），Stage 4 与 Stage 5 逐字节一致 | 产出 107 MiB 静态链接编译器 `build/rattle`（`sha256: f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`）与 59 MiB `antt` |
| 宿主机直跑 `rattle`（零容器、`make smoke-cat-direct`） | **PASS** | 在 `glibc 2.17` 宿主机直接调用 `PATH` 中的 `rattle` 编译 `tests/programs/cat` 并运行输出 `hello from verified-kernels` | 实测 `build/rattle` 与其生成的目标二进制均为静态无 glibc 依赖 ELF，无需容器即可直接执行 |
| Bazel 端到端带证明冒烟（`make smoke-cat`） | **Blocked（外部下载源）** | Bazel 9.3.1 启动与 `bcr.bazel.build` 解析正常，拉取 `rules_rust-0.74.0.tar.gz`（跳转 `release-assets.githubusercontent.com`）代理报 `502` / 直连被 `TCP reset` | 已修复 Bazel 9 `--local_resources=cpu=<N>`；待下载代理可达或预置 5 个 BCR 归档后重跑即可 |
| 离线单测与仓级守卫（`make test` / `tools/test_*.py`） | **PASS** | 25/25 离线单测 + 80/80 全仓守卫全绿 | 覆盖 `test_bootstrap.py`、`test_lab.py`、`test_verified_kernels_offline.py` 与仓库 `.rt` 审计 |
| Docker 备选镜像构建（`make image`） | **PASS（备选已验）** | **57s**（`rust:1-bullseye` + Bazelisk） | 保留在 `docker/` 供禁用 `unshare` 的宿主回退 |

## Phase 1：真实 Rattle `.rt` 样例与契约审计实测（`01-bounds-and-contracts/`）

- **日期**：2026-12-22
- **命令**：`make -C labs/verified-kernels test-rattle`（宿主机直接调用 `PATH` 中的 `rattle`，免容器）

| 样例 | 模式 | 编译耗时（含 7 个标准库 crate） | 运行耗时 | 产物大小 | 契约审计（`lab.py audit`） | 运行验证结果 |
| --- | --- | --- | --- | --- | --- | --- |
| `01-bounds-and-contracts/bounds_sum/src/main.rt` | 原生 Rattle（`#![never_panics]` + `requires`/`ensures`） | **0.84s** | **0.0007s** | **63,376 B** | `clean=True`（0 warnings, 0 FFI） | **PASS**：`bounds_sum: checksum=210 len=6 ok` |
| `01-bounds-and-contracts/varint_codec/src/main.rt` | `#![dialect(Rust)]`（LEB128 Varint 编解码） | **1.13s** | **0.0008s** | **153,120 B** | `clean=True`（0 warnings, 0 FFI） | **PASS**：7 组往返向量（`0..u64::MAX`，共 21B）与截断报错均通过 |
| `01-bounds-and-contracts/spec_loophole_demo/src/lib.rt` | 反面教材（`ensures { true }` + C FFI） | —（审计样例） | — | — | **PASS（预期拦截，exit 1）** | 捕获 1 项 `tautological_contract` 警告 + 2 项 FFI 边界提示 |

### Phase 0–1 实机踩坑复盘

1. **无 Docker OCI Rootfs 彻底绕开旧版 Docker 20.10 seccomp 陷阱**：AliOS 7（4.19 内核 + Docker 20.10）默认 seccomp 会拦截 `glibc >= 2.33` 的 `faccessat2`；改用 `unshare --user --map-root-user --mount --pid --fork` + `chroot` 加载 `rust:1-bookworm` 后，零 Docker 完成完整 5 阶段自举。
2. **保留 Bookworm 原生 CA 证书束**：避免用老宿主机（2017 年）`ca-bundle.crt` 覆盖镜像内 `/etc/ssl/certs/ca-certificates.crt`，解决现代 TLS 镜像 `UnknownIssuer` 报错。
3. **Bazel 9.3.1 护栏参数变化**：Bazel 9 移除了 `--local_cpu_resources`，已统一升级为 `--local_resources=cpu=<N>`。
4. **自举产物免容器直跑**：`build/rattle` 与 `build/cargo/release/antt` 均为 static-PIE musl 二进制，生成的目标 ELF 仅走原始 Linux 系统调用、零 glibc 依赖，可直接放到默认 `PATH` 在旧宿主机上秒级编译运行 `.rt` 程序；仅在重新自举或跑 `bazel`/`rustc`/`gcc` 时需要 `rattle-env` OCI Rootfs。

## Phase 2：四大核心内核同台对拍（TinyKV / HashMap / Cache / 无锁并发，Rattle vs C++20 `-O3`）

- **日期**：2026-12-22
- **命令**：`make -C labs/verified-kernels bench-compare`（单线程内核绑核 `taskset -c 0`，4 线程并发内核绑核 `taskset -c 0-3`；每档 5 轮取中位数，强制校验和逐位一致，自动导出并校验 `bench-report-v1.1` JSON：`.local/bench/verified-kernels-compare.json`）

### 1. TinyKV WAL Codec（Castagnoli CRC32C + Replay + Compaction，4,096 帧 × 50 轮）

| 实现 | 中位数耗时 (ms) | 样本范围 (ms) | 吞吐 (frames/s) | 编译耗时 (s) | 二进制大小 (KiB) | 校验和（逐位一致） |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `rattle-dev`（`build --unproved`） | 77.394 | 75.104–79.892 | 2,646,207.9 | **0.80** | 198.1（静态） | `4348894235676689992` |
| `rattle-O3`（`-O3 --whole-program`） | **50.760** | 49.425–52.299 | **4,034,645.3** | 1.04 | 226.4（静态） | `4348894235676689992` |
| `cpp20-gcc12-O3`（`g++ 12.2 -O3 -std=c++20`） | 75.582 | 75.091–76.111 | 2,709,648.5 | 1.58 | 25.3（动态） | `4348894235676689992` |

### 2. HashMap `LinearMap`（65,536 键，131,072 槽，3,276,800 次 50%-hit 查找 + 16,384 次 churn）

| 实现 | 中位数耗时 (ms) | 样本范围 (ms) | 吞吐 (Mops/s) | 编译耗时 (s) | 二进制大小 (KiB) | 校验和（逐位一致） |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `rattle-dev`（`build --unproved`） | 88.958 | 88.133–89.147 | 36.84 | **0.79** | 184.2（静态） | `2483618500685200` |
| `rattle-O3`（`-O3 --whole-program`） | **86.133** | 84.875–101.985 | **38.04** | 1.00 | 201.2（静态） | `2483618500685200` |
| `cpp20-gcc12-O3`（`g++ 12.2 -O3 -std=c++20`） | 87.556 | 86.280–90.835 | 37.43 | 1.33 | 20.9（动态） | `2483618500685200` |

### 3. Cache SIEVE & S3-FIFO（容量 4,096，200 万次三段轨迹操作，连续槽位池 + `LinearMap`）

- 命中率严格逐位对拍（每轮 200,000 次访问）：SIEVE `126,516` 次命中（63.26%），S3-FIFO `132,203` 次命中（66.10%，`3,238` 次晋升、`5,252` 次 Ghost 挽救命中），全部三档完全一致。

| 实现 | 中位数耗时 (ms) | 样本范围 (ms) | 吞吐 (Mops/s) | 编译耗时 (s) | 二进制大小 (KiB) | 校验和（逐位一致） |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `rattle-dev`（`build --unproved`） | 178.202 | 173.963–187.285 | 11.22 | **0.78** | 194.1（静态） | `261880891140` |
| `rattle-O3`（`-O3 --whole-program`） | **153.635** | 149.363–174.015 | **13.02** | 0.97 | 213.8（静态） | `261880891140` |
| `cpp20-gcc12-O3`（`g++ 12.2 -O3 -std=c++20`） | 162.912 | 162.402–169.483 | 12.28 | 1.75 | 29.6（动态） | `261880891140` |

### 4. 无锁并发（4 线程 Chase-Lev 200k 任务窃取 + 4 线程 `05_lim_atomic` 400k 超额压测）

- 不变量全部实测通过：Chase-Lev 200,000 任务实测发生超 50% 跨线程窃取且逐项 `seen[id] == 1`（Exactly-Once 零丢零重）；上限计数器 4× 超额压测严格准入 `100,000`、拒绝 `300,000`、对称回退精确归 `0`。

| 实现 | 中位数耗时 (ms) | 样本范围 (ms) | 吞吐 (Mops/s) | 编译耗时 (s) | 二进制大小 (KiB) | 校验和（逐位一致） |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `rattle-dev`（`build --unproved`） | 63.575 | 63.012–68.774 | 9.44 | **0.85** | 214.9（静态） | `85368911168` |
| `rattle-O3`（`-O3 --whole-program`） | **60.078** | 57.854–64.640 | **9.99** | 1.04 | 238.4（静态） | `85368911168` |
| `cpp20-gcc12-O3`（`g++ 12.2 -O3 -pthread`） | 137.127 | 112.151–195.566 | 4.38 | 1.61 | 24.4（动态） | `85368911168` |

> **公平性口径说明**：① `rattle-O3` 默认面向 `x86-64-v3` 且启用了 `--whole-program`、内置分配器与轻量原生 futex 锁，而 `cpp20-gcc12-O3` 为标准 `-O3`（未加 `-march=native` / LTO）并链接 glibc/libstdc++ pthread；② 本轮 Rattle 测得的是 `--unproved` 编译的机器码性能（验证运行期正确性、并发原子序与 `-O3` 后端性能），全量形式化证明耗时将在离线打通 `rattle logic/theorem/verdict` 后单独记账。

## Phase 3（计划中）

- Phase 3（C++ FFI 混编、`.verdict.axioms` 审计与空洞契约失效画廊）：Pending
