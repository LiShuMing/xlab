# labs 持续迭代路线图（ROADMAP）

本文件记录 `labs/` 下全部 **30 个受控实验**（不含 `llm/bench/`，该子项目独立迭代）的演进目标、统一可观测性与性能记录规范、分波次落地计划，以及面向多硬件环境的跨 Agent 交接清单。

> 变更记录与实测结果见 [CHANGELOG.md](CHANGELOG.md)；各实验独立性与目录约定见 [README.md](README.md)；模块契约单一真源见 [tools/modules.toml](../tools/modules.toml)。

---

## 一、统一可观测性与性能记录标准

为支撑每个 lab 持续迭代效果并实现跨 commit 回归守卫，所有性能与机制实验统一遵循以下闭环：

1. **契约标准（`bench-report-v1` / `v1.1`）**：以 `docs/contracts/bench-report-v1.schema.json` 为单一真源，完全兼容 `1.0` 必填字段，向后兼容扩展：
   - `run`：`run_id`、`git_branch`、`git_dirty`、`command`、`tags`（`baseline`/`candidate`）、`duration_s`、`status`
   - `env` 硬件指纹：`arch`、`cpu_cores_logical`、`ram_gib`、`simd_flags`、`gpu`、`glibc`、`compiler`、`runtime`、`host_fingerprint`（防止不同硬件之间误对比）
   - `metric_specs`：声明 `unit`、`direction`（`lower_is_better` / `higher_is_better` / `info`）、`warn_pct`、`fail_pct`、`kind`
   - `artifacts`：挂接 Chrome Trace、OTLP 抓包、Parquet、MP4、反汇编、HTML 等重证据的 `path` / `sha256` / `bytes`
   - 统一分布统计后缀：`_p50` / `_p95` / `_p99` / `_p999` / `_mean` / `_iqr` / `_cv_pct` / `_n`
2. **两层产物纪律**：
   - **过程运行态（不入 Git）**：`labs/<topic>/.local/runs/<YYYYMMDD-HHMMSS>-<git_sha>/bench-report.json` 及原始样本/日志，统一追加摘要至 `labs/<topic>/.local/ledger.jsonl`。
   - **里程碑基线态（脱敏入 Git）**：按架构/硬件隔离沉淀至各 lab 的 `RESULTS.md`（或 `RESULTS_<ARCH>.md`），严禁含本机绝对路径、凭据或非公开环境信息。
3. **统一调度与回归门禁**：通过 `tools/lab.py` 提供 `bench`、`diff`、`dashboard` 三个统一入口，对接 [lab-viewer](lab-viewer/) 生成跨 lab 离线对比与历史趋势面板。

---

## 二、分波次迭代计划

### Wave 0A — 统一可观测性与回归对比底座（已完成）

- [x] **契约与 Python/C++/Go 底座**（[libs/](libs/) + `docs/contracts/bench-report-v1.schema.json`）
  - [x] 扩展 `bench-report-v1` 支持可选 `run`、`metric_specs`、`artifacts` 与 `env.host_fingerprint`（兼容 `1.0` 与 `1.1`）
  - [x] 加固 `write_json_atomic`（`NamedTemporaryFile` + 自动创建父目录 + `fsync`）与 `collect_env_info`（硬件/SIMD/glibc/脏树指纹）
  - [x] 新增 `bench_report/compare.py`（硬件指纹一致性检查 + 方向感知 `OK`/`WARN`/`REGRESS` 回归判定）
  - [x] 新增 `bench_report/catalog.py`（扫描 `.local/runs/**/bench-report*.json` 与维护 `ledger.jsonl`）
  - [x] 新增多语言轻量 Emitter：C++17 零依赖单头文件 `bench_report_cpp/bench_report.hpp` 与纯 Go 标准库发射器 `k8s-lab/internal/metrics`
- [x] **跨实验聚合看板**（[lab-viewer/](lab-viewer/)）
  - [x] `package.json` 从 `tsx` 切为原生 `node --test` / `node src/cli.ts`（零依赖兼容 Node 22.18+），修正文档版本声明
  - [x] 修复 `src/loader.ts` 保留 `generated_at`/`suite`/`notes`/`metadata`/`run`/`metric_specs`/`artifacts`
  - [x] 新增 `--baseline <a.json> --candidate <b.json> [--fail-on-regression <pct>]` 回归对比（含正负双向 delta 图与硬件指纹告警）
  - [x] 新增 `--catalog` 递归扫描模式（跨 lab 总览表 + 历史趋势 SVG 折线 + 内联 `report_ui/report.js` 搜索/筛选/排序）
- [x] **统一 CLI 编排**（`tools/lab.py` + `tools/modules.toml`）
  - [x] 新增 `tools/lab.py bench <lab>`、`diff <lab>`、`dashboard` 子命令并补齐契约单测

### Wave 0B — 清零本机可修的 TOP P0 缺陷（已完成）

- [x] [`vla-lab`](vla-lab/)：修复 `scripts/mujoco_force_blackbox.py` `io.mimsave` NameError；新增离线单测 `tests/test_vla_offline.py` 并注册至 `tools/modules.toml`
- [x] [`tinykv`](tinykv/)：修复 `tools/check_headers.py` 兼容 GCC 9（`-std=c++20`/`-std=c++2a`/`-std=c++17`）、修复 `bench/memtable/memtable_bench.cpp` 全部 6 处基准缺陷（含 `BM_IteratorTraversal` 漏 `SeekToFirst()`），新增零依赖 `memtable_cli_bench.cpp`
- [x] [`hashmap`](hashmap/)：消除 `.contains()` / C++20 语法并令 `CMakeLists.txt` 默认 C++17（`PERFECT_HASH_ROOT` 开启时切 C++23）解锁 GCC 9 构建；修复 `tools/report.py` 补回 `mean_probes`/`max_probes`/`target_load` 指标
- [x] [`lowlevel`](lowlevel/)：修复 `simd/src/simd/float_simd.cpp` 全零 NaN、`double min = 1;`、`getchar()` 阻塞，实现单二进制 Scalar(AoS/SoA)/SSE/AVX2+FMA/AVX-512F 等价校验与 `bench-report-v1.1` JSON 导出
- [x] [`linux`](linux/)：修复 `pagetable/l_tlb1.cc` 吞吐乘 `STRIDE` 公式与 PRNG 计时污染（改为预构造 pointer-chasing 环）、`Makefile` 默认 `-O2`、修正 `pagetable/l_page2.cc` 矛盾结论并预触顺序页对照
- [x] [`runtime`](runtime/)：修复 `pool/bench/bench_latency.cc` 非原子 `thread_counters` data race；实现 `ThreadPool::GetStats()` 每 worker 缓存行对齐计数
- [x] [`llm-system`](llm-system/)：解除 `training/src/reasoning_lab/training.py` 修改 `sys.path` 反向导入 `bridge`/`engine` 的分层违约（改为 `register_rollout_backend` 显式注册）；参数化 `bridge/exp_phase_a_grpo.py` checkpoint 路径与自动发现
- [x] [`llm-observability`](llm-observability/)：修复 `src/llm_observe/exporter.py` Linux CPU/Swap 采集、多卡 `nvidia-smi` 解析与无 GPU 优雅降级，并补充多卡单测
- [x] [`interpreter`](interpreter/)：移除 `jit/` 误提交的 2 个 Mach-O 二进制、修复 `tree-walk/gen/ms_yacc.y` 漏给 `$$` 赋值、清理 `jit/src/main.cpp` 硬编码平台字样
- [x] [`ebpf`](ebpf/)：静态修复 `03-core-ringbuf/exec_rw_trace.c` `CLOCK_MONOTONIC` 定时、`exec_rw_trace.bpf.c` `rb_stats` 丢弃计数 + `PERCPU_ARRAY`、`02-sched-ext/scx_prio_fifo.bpf.c` 使用 `scx_bpf_task_cpu(p)`（待 Linux 6.12+/7.0 实机复验）
- [x] [`raylab`](raylab/)：修复 `lab.py` 误读 `xlab` HEAD（改为从 `ray.__file__` 溯源 `ray_source_revision` 与 `xlab_revision`）并同步更新 `AGENTS.md` 全部 12 个实验清单
- [x] [`llm`](llm/)（非 bench）：补齐 `env/README.md` 修复 `labs/llm/AGENTS.md` 断链；清理 `torch/` 已跟踪的 `.ipynb_checkpoints/`
- [x] 清理历史遗留的纯缓存空目录 `labs/reasoning-lab/`

### Wave 1（选项 B 旗舰打样）— 本机高价值 Lab 深度优化与实测基线闭环（已完成）

在当前 48C/96T Xeon（AVX2 + AVX-512）Linux 宿主机上端到端落地“核心机制优化 → 真实基准测试 → `bench-report-v1.1` 落盘 → `lab-viewer` 回归对比与全局看板”：

- [x] **Flagship 1 — [`hashmap`](hashmap/)**：实现真正的 **SIMD SwissTable（7-bit H2 + 16-way SSE2 控制字节组探查 + Abseil `A+B<=16` 空槽消除 + 可移植标量回退）**，1.2M 差分测试全绿，实测 `build-reserved/uint64` **8.37x**、`churn/uint64` **5.00x**、`lookup/short256` 0%-hit **3.18x**（`mean_probes=1.004`），沉淀 [hashmap/RESULTS.md](hashmap/RESULTS.md)
- [x] **Flagship 2 — [`runtime`](runtime/) (`pool/`)**：实现 **无锁 Chase-Lev Work-Stealing Deque** + 零 future `Post(Task)` + `thread_local` 本地提交消双锁 + 自适应自旋停泊 + `GetStats()`，Release 与 **ThreadSanitizer（0 告警）** 全绿，16 核非均衡 fork-join 实测 **5.98x** 领先 `global_queue`（**1.52x** 领先 `mutex_ws`），沉淀 [runtime/pool/RESULTS.md](runtime/pool/RESULTS.md)
- [x] **Flagship 3 — [`k8s-lab`](k8s-lab/)**：纯 Go 标准库实现 **指数退避 `RateLimitingQueue`**、零依赖 `internal/metrics`（Prometheus `/metrics` + `/debug/vars` + `/debug/pprof/` + `bench-report-v1.1` 原子写），修复 `TestRelistOnWatchBreak` 与 `TestAddWhileProcessingRequeuesOnce` 并发测试竞态、将 `internal/apis` 覆盖率由 `70.6%` 提至 **98.0%**（全部 10 个内部包 80.5%–98.0%），新增 `store`/`workqueue` Go benchmarks 与 `--bench-json` 全链路收敛基准，沉淀 [k8s-lab/RESULTS.md](k8s-lab/RESULTS.md)
- [x] **Flagship 4 — [`query-optimizer`](query-optimizer/)**：实现真正的 **Group-ID 结构化 Memo 去重 + 非破坏性子节点物理绑定 + 可采纳下界分支定界剪枝 + 语义守卫 `JoinAssociateRule` + 确定性 `RelSet` ID**，修复多级 `FilterPushDown` 丢失缺陷（`star-schema` 代价下降 **-40.9%**），13 组 scaling 套件总编译耗时 **2.49x** 领先 Volcano（222 次下界剪枝、167 次 Memo 去重命中、13/13 最优性一致、6/6 与 DP 精确一致），新增 `bench-scaling` 与 `diff` 子命令，沉淀 [query-optimizer/RESULTS.md](query-optimizer/RESULTS.md)
- [x] **Wave 1 配套基线**：
  - [x] [`cache`](cache/)：补回 `bench-report-v1` 丢失的 7 项事件计数与点查/扫描字段，跑通 42/42 `quick` 基线（后续可推进 S3-FIFO / SIEVE）
  - [x] [`lowlevel`](lowlevel/) (`simd/`)：本机实测 Scalar(AoS/SoA) vs SSE(4.61x) vs AVX2+FMA(**7.77x**, 35.85 GFLOP/s) vs AVX-512F(7.59x, 35.05 GFLOP/s，实证 Skylake-X 降频与除法瓶颈)，导出 `bench-report-v1.1`
  - [x] [`tinykv`](tinykv/)：以零依赖 `bench-cli` 跑通本机 MemTable 基线（单线程 Put/Get/Iter + 4T 90R/10W）并导出 `bench-report-v1.1`（后续规划 LSM Phase 2）
  - [x] 执行 `python3 tools/lab.py dashboard` 聚合 7 个 Lab / 9 份实测报告生成全仓首批跨 Lab 离线 HTML/Markdown 总看板，并用 `tools/lab.py diff` 完成端到端回归对比验证

### Wave 2 — 其余本机可迭代 Lab 持续推进

- [ ] [`counting`](counting/)：补 `08_lim_membarrier.c`、96T NUMA 拓扑、`limit` 窃取慢路径、`--json` 全样本与 `RESULTS_X86_64.md`
- [ ] [`ivm`](ivm/)：`rust/` 新增增量 vs 全量性能基准与 Spine/索引 Join，纳入 `offline_test`
- [ ] [`slatedb-oss`](slatedb-oss/)：补 `Latency/FaultInjectionObjectStore`、`tracing-subscriber`、`/metrics` 与 `bench-report-v1.1` 导出
- [ ] [`daft`](daft/)：补 Join/Agg/Shuffle 倾斜与 Parquet I/O 统计、清理 `.swp`、联动 `RAYON_NUM_THREADS`、加 `export-bench`/`diff`
- [ ] [`raylab`](raylab/)：补 `12_object_spilling.py`、`tests/` 离线单测、产物收口至 `.local/`、加 `report`/`diff`
- [ ] [`datus-lab`](datus-lab/)：实现纯 stdlib OTLP Protobuf Span 解码器、版本化归档目录与 `cli.py diff`
- [ ] [`linux`](linux/)：`pagetable/l_tlb1` HugePage 对照、`rcu_lab` 树形结构、`kernel-lens` 延迟直方图与 CPU/NUMA 绑核
- [ ] [`interpreter`](interpreter/)：`tree-walk/` 补完整 AST 求值器 + GoogleTest、`self-hosting/` 补 2/3 层自举测试
- [ ] [`llm-observability`](llm-observability/)：本机跑通 Linux Prometheus+Jaeger 烟雾、扩并发/P99/`bench-report-v1` 与 mock 故障回归
- [ ] [`optimizer-research`](optimizer-research/)：修依赖/文档漂移、升级真实文件引用校验器与 `norma` usage ledger
- [ ] [`sklearn`](sklearn/)：收口 `.local/`、支持 `--seeds` 多种子与 `bench-report-v1`
- [ ] [`mac-lens`](mac-lens/)：修 `terminal_smoke.py` `CARGO_TARGET_DIR`、补 `--doctor` 与脱敏 `summarize` 导出

---

## 三、跨硬件环境 Agent 交接清单（当前宿主机不可直接实测部分）

凡涉及现代 Linux 内核、GPU/CUDA、Apple Silicon Metal/Blender 或云凭据的实测环节，按目标环境分为 4 个交接包，要求每个交接任务完成后统一回传 `bench-report-v1.1` JSON 与脱敏 `RESULTS.md` 增量：

| 交接包 | 目标环境前置条件 | 覆盖 Lab | 核心验收项 |
| --- | --- | --- | --- |
| **Handoff A** | Linux 6.12+/7.0 + `sudo`/BTF + GCC 12+/Clang 18+ + LLVM 18 + `nasm` + `liburing-dev` | `ebpf`、`async-io`、`linux`(PMU/PSI)、`runtime/reactor`、`lowlevel/{nasm,llvm}`、`hashmap`(perfect)、`interpreter/jit` | `ebpf` 01~04 全跑与 `bpftool` 开销；`async-io` 现代 `io_uring` 特性与多线程发压；`reactor` C++20 协程+`epoll`；`lowlevel` `nasm`+`llvm-mca`；`interpreter/jit` M2/M3 与盈亏点 $N^*$；`linux` `perf stat` dTLB 与 cgroup v2/PSI |
| **Handoff B** | NVIDIA CUDA Linux/WSL2（glibc ≥ 2.28、Python 3.12、`nvcc`/`nsys`/`ncu`） | `gpu-kernel`、`llama-cpp`、`llm-system`、`nanojev`、`llm/train`、`llm-observability`(CUDA)、`vla-lab`(EGL) | `llm-system` CUDA Phase 3 / Bridge / Mechanisms 补测；`gpu-kernel` 向量化 Softmax + Triton autotune + M4.1 + `ncu`；`llama-cpp` Lab 4 + `ncu` + `llama-server` 并发分位数；`nanojev` CUDA BF16 + Prefix Sharing；`llm/train` P2 KV Cache 与 P3 基准 |
| **Handoff C** | Apple Silicon macOS（Metal、Blender 5.x、`sandbox-exec`、`ffmpeg`） | `mac-lens`、`blender-labs`、`counting`(ARM64)、`async-io`(kqueue)、`datus-lab`(E2E)、`llm-observability`(Metal P2)、`llm-system`(MPS)、`vla-lab`(GLFW) | `mac-lens` IOReport/Mach VM 实机联调；`blender-labs` 渲染与 `03/04/05`；`datus-lab` 机制验证 + Vector/FTS + Dosi A/B；`llm-observability` P2 真机取消/错误/断连与 6 条件矩阵；`counting` ARM64 LL/SC vs LSE；`async-io` 原生 BSD `kqueue`；`vla-lab` 仿真与黑匣子渲染 |
| **Handoff D** | 现代 glibc Python（SQLite ≥ 3.41）+ 授权凭据 / 外部源码仓 | `slatedb-oss`(OSS+DuckDB)、`ivm/sql-verifier`、`sklearn`(全量实测)、`optimizer-research`(实仓+LLM) | `slatedb-oss` 真实 OSS E2E/Bench + DuckDB 同桶对比；`ivm/sql-verifier` Iceberg v2 + TPC-H/DS 基线；`sklearn` 8 组多种子实测；`optimizer-research` 多引擎实仓模板验证 |

---

## 四、30 个 Lab 跟踪总表

状态约定：`[ ]` 待启动 · `[~]` 迭代中 · `[x]` 本机阶段达标 · `[H]` 待跨机 Agent 验收

| Lab | Tier | `bench-report` 接入 | 本机状态 | 跨机交接 |
| --- | :-: | :-: | :-: | --- |
| [`libs`](libs/) | T1 | `[x]` v1.1 + C++17 | `[x]` | — |
| [`lab-viewer`](lab-viewer/) | T1 | `[x]` diff + catalog | `[x]` | — |
| [`cache`](cache/) | T2 | `[x]` 全字段基线 | `[x]` | 可选 Handoff A (PMU) |
| [`hashmap`](hashmap/) | T2 | `[x]` SwissTable 基线 | `[x]` | Handoff A (`perfect_hash`) |
| [`counting`](counting/) | T2 | `[~]` 已有 v1.0 | `[ ]` | Handoff C (ARM64) |
| [`tinykv`](tinykv/) | T2 | `[x]` v1.1 `bench-cli` | `[x]` | — |
| [`slatedb-oss`](slatedb-oss/) | T1 | `[ ]` | `[ ]` | Handoff D (真 OSS/DuckDB) |
| [`ivm`](ivm/) | T1 | `[ ]` | `[ ]` | Handoff D (`sql-verifier`) |
| [`query-optimizer`](query-optimizer/) | T2 | `[x]` v1.1 + ledger | `[x]` | — |
| [`optimizer-research`](optimizer-research/) | T2 | `[ ]` | `[ ]` | Handoff D (实仓/LLM) |
| [`interpreter`](interpreter/) | T2 | `[ ]` | `[~]` P0 已修 | Handoff A (`jit`) |
| [`daft`](daft/) | T3 | `[ ]` | `[ ]` | 多机/GPU 按需 |
| [`raylab`](raylab/) | T3 | `[ ]` | `[~]` P0 已修 | 多机/GPU 按需 |
| [`datus-lab`](datus-lab/) | T2 | `[ ]` | `[ ]` | Handoff C (E2E) |
| [`linux`](linux/) | T3 | `[ ]` | `[~]` P0 已修 | Handoff A (PMU/PSI) |
| [`ebpf`](ebpf/) | T3 | `[ ]` | `[~]` 静态 P0 已修 | Handoff A (全量实测) |
| [`async-io`](async-io/) | T3 | `[ ]` | `[ ]` | Handoff A + C |
| [`runtime`](runtime/) | T2 | `[x]` v1.1 Chase-Lev | `[x]` | Handoff A (`reactor`) |
| [`lowlevel`](lowlevel/) | T3 | `[x]` v1.1 SIMD | `[x]` | Handoff A (`nasm`/`llvm`) |
| [`k8s-lab`](k8s-lab/) | T1 | `[x]` v1.1 Go 原生 | `[x]` | — |
| [`gpu-kernel`](gpu-kernel/) | T3 | `[ ]` | `[H]` | Handoff B |
| [`llama-cpp`](llama-cpp/) | T3 | `[ ]` | `[ ]` | Handoff B (CUDA/ncu) |
| [`llm-system`](llm-system/) | T3 | `[ ]` | `[~]` P0 已修 | Handoff B + C |
| [`llm-observability`](llm-observability/) | T2 | `[ ]` | `[~]` P0 已修 | Handoff B + C |
| [`llm`](llm/)（非 bench） | T2 | `[ ]` | `[~]` P0 已修 | Handoff B/C (`train`/`tutorials`) |
| [`nanojev`](nanojev/) | T3 | `[ ]` | `[H]` | Handoff B + C |
| [`sklearn`](sklearn/) | T2 | `[ ]` | `[ ]` | Handoff D (若 glibc 受限) |
| [`vla-lab`](vla-lab/) | T3 | `[ ]` | `[~]` P0 已修 | Handoff B / C |
| [`blender-labs`](blender-labs/) | T3 | `[ ]` | `[H]` | Handoff C |
| [`mac-lens`](mac-lens/) | T3 | `[ ]` | `[ ]` | Handoff C |
