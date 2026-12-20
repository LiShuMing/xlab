# labs 持续迭代路线图（ROADMAP）

本文件记录 `labs/` 下全部 **30 个受控实验**（不含 `llm/bench/`，该子项目独立迭代）的演进目标、统一可观测性与性能记录规范、分波次落地计划，以及面向多硬件环境的跨 Agent 交接清单。

> 变更记录与实测结果见 [CHANGELOG.html](CHANGELOG.html)；最新跨 Lab 实测基准报告见 [DASHBOARD.html](DASHBOARD.html)；各实验独立性与目录约定见 [README.md](README.md)；模块契约单一真源见 [tools/modules.toml](../tools/modules.toml)。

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
   - **里程碑基线态（脱敏入 Git）**：单实验按架构/硬件沉淀至 `RESULTS.md`（或 `RESULTS_<ARCH>.md`），跨 Lab 汇总报告、路线图与变更记录以统一离线 HTML 形式同代码库一起维护于 [DASHBOARD.html](DASHBOARD.html)、[ROADMAP.html](ROADMAP.html) 与 [CHANGELOG.html](CHANGELOG.html)，严禁含本机绝对路径、内网内核后缀、凭据或非公开环境信息。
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
  - [x] [`cache`](cache/)：补回 `bench-report-v1` 丢失的 7 项事件计数与点查/扫描字段，跑通 42/42 `quick` 基线（已在 P2 进一步升级至 8 策略含 S3-FIFO/SIEVE）
  - [x] [`lowlevel`](lowlevel/) (`simd/`)：本机实测 Scalar(AoS/SoA) vs SSE(4.61x) vs AVX2+FMA(**7.77x**, 35.85 GFLOP/s) vs AVX-512F(7.59x, 35.05 GFLOP/s，实证 Skylake-X 降频与除法瓶颈)，导出 `bench-report-v1.1`
  - [x] [`tinykv`](tinykv/)：以零依赖 `bench-cli` 跑通本机 MemTable 基线并导出 `bench-report-v1.1`（已在 P2 完成 LSM Phase 2 全栈落地）
  - [x] 执行 `python3 tools/lab.py dashboard` 聚合 7 个 Lab / 9 份实测报告生成全仓首批跨 Lab 离线 HTML/Markdown 总看板，并用 `tools/lab.py diff` 完成端到端回归对比验证

### Wave 3（P2 旗舰机制深化 — 本机已完成）

- [x] **P2-1 — [`cache`](cache/)（S3-FIFO SOSP'23 + SIEVE NSDI'24 全量 8 策略矩阵）**：
  - 在 `policies.h`、`bench.cc`、`tests/probe.cc` 与独立 Python 差分模型 `tests/oracle.py` 中实现 **S3-FIFO**（10% Small + 90% Main + 90% Ghost + 2-bit 饱和计数）与 **SIEVE**（单 FIFO + 1-bit `visited` + 巡游 `hand`），120 条 C++/Python 差分轨迹与 ASan/UBSan 2/2 全绿。
  - 跑通完整 8 策略 `standard` 套件（**684 / 684 任务，2,052 样本**，详见 [cache/RESULTS.md](cache/RESULTS.md)）：**SIEVE** 零额外元数据、CPU 仅 **0.62x–0.84x LRU**（全场最快且 p99 最低 283–318 ns），`zipf` 80.7% / `scan_mix` 点查 99.3% / 全容量 `recency_bursts` 75.0%；**S3-FIFO** 成为唯一无频率草图却攻克 `loop` 的策略（C=512 **46.6%**，15,821 次 ghost hit），`zipf` **80.9%**（8 策略第二，1.42x LRU）。
- [x] **P2-2 — [`tinykv`](tinykv/)（LSM-Tree Phase 2 全栈引擎：WAL + SSTable + Bloom + Compaction + Recovery）**：
  - 新增 `util/coding`（Castagnoli CRC32C + 定宽编解码 + POSIX `fsync`）、`wal`（CRC32C 帧写前日志 + 严格校验与崩溃撕裂尾截断自愈）、`sstable`（4 KiB 逐块 CRC32C 数据块 + 10-bit/key Bloom Filter + 稀疏索引 + `TINYKV02` 页脚 + `.tmp` 原子发布）与 `db/lsm_store`（序列号墓碑 + 自动 L0 Flush + 底层全量 Compaction + 原子 `MANIFEST` + 崩溃恢复）。
  - 验证与实测（详见 [tinykv/RESULTS.md](tinykv/RESULTS.md)）：11/11 独立公开头文件、Release CTest 2/2、**ASan/UBSan/LSan 2/2（0 泄漏 / 0 UB）**（含 1,500 步 `std::map` 差分对拍与撕裂 WAL 自愈）；`bench-cli` 实测 `lsm_put_nosync 4.79 µs/op`、`lsm_get_hit_sst 28.45 µs/op`、`lsm_get_miss_bloom` **`115.58 ns/op`（99.17% 拒绝率，246x 加速）**、`lsm_wal_recovery 674.37 ns/op`（`1.48M records/s`）。

### Wave 2 — 其余本机可迭代 Lab 持续推进（本机可执行部分全部完成）

- [x] [`counting`](counting/)：补 `08_lim_membarrier.c`（含 glibc 2.17 `SYS_membarrier=324` 兜底，单线程 5.33x 提速至 `230.05 Mops/s`，TSan 0 告警）、`MAX_THREADS=128` 96T 扩展（`02_stat_perthread` 96T `29,445 Mops/s`，1,005.6x）、`limit` 窃取公平性（`0.937`）、`--json` 全样本与 [counting/RESULTS_X86_64.md](counting/RESULTS_X86_64.md)
- [x] [`ivm`](ivm/)：`rust/` 优化 `TimeSeries::apply_batch` 为 `O(|delta| log N)` 原子分阶段提交（`N=50k` 增量查询 **177.0x**）、新增零依赖 `Spine<K, V>` 与 `IncrementalJoin<K, V1, V2>`（`N=3000` **139.6x**）、`bench_ivm` `bench-report-v1.1` 导出与 [ivm/rust/RESULTS.md](ivm/rust/RESULTS.md)，纳入 `offline_test`（23 pyivm + 5 dbsp + 23 Rust 全绿）
- [x] [`daft`](daft/)：修复 `bootstrap.py::extract_layer` 在符号链接临时根目录下的 `is_relative_to` 缺陷；`lab.py` 新增 `--threads`（`RAYON_NUM_THREADS`）、`export-bench`（v1.1）与 `diff`；通过 `./env.sh` 实机跑通 24/24 `timing` 矩阵（`builtin 13.65ms` vs `batch-16384 14.84ms` vs `row 533.77ms`），沉淀 [daft/RESULTS.md](daft/RESULTS.md)
- [x] [`raylab`](raylab/)：补齐 `experiments/12_object_spilling.py` 并通过本地 `.venv`（Ray 3.0.0.dev0）实机跑通（80 MiB Plasma 触发 88 MiB 落盘 spill 与 `175.25 MiB/s` 回读校验）；新增 `export-bench`/`diff`、零 Ray 依赖离线单测 `tests/test_lab_offline.py` 与 [raylab/RESULTS.md](raylab/RESULTS.md)
- [x] [`datus-lab`](datus-lab/)：实现纯 stdlib OTLP Protobuf Wire Span 解码器（含 gzip、span 分位数与服务/trace 统计）与 `cli.py diff` 回归对比（16/16 离线测试全绿）
- [x] [`linux`](linux/)：`kernel-lens` `scheduler` 新增 `p50`/`p95`/`p99` 延迟分位数（21/21 Rust 测试全绿）；新增 `tools/bench_report_export.py`（v1.1）与 [linux/RESULTS.md](linux/RESULTS.md)
- [x] [`interpreter`](interpreter/)：修复 `self-hosting/xc.c` 硬编码 `debug=1; assembly=1;` 并补齐 `/* ... */` 块注释词法，跑通 1/2/3 层真自举（`0.90ms` / `5.21ms` / `334.34ms` → `fibonacci(10) = 89`）；新增 `bench_bootstrap.py`（v1.1）与 [interpreter/RESULTS.md](interpreter/RESULTS.md)
- [x] [`mac-lens`](mac-lens/)：修复 `tests/terminal_smoke.py` `CARGO_TARGET_DIR` 定位；新增只读 `--doctor` JSON 宿主能力检查（`cargo fmt` + `cargo clippy -D warnings` + 18/18 测试全绿）
- [x] [`optimizer-research`](optimizer-research/)：`VerifierAgent` 升级支持真实 `source_root` 文件存在性、路径逃逸、行号越界与 `source_sha256` 校验；`agents/__init__.py` 改为惰性导入解除对 `norma` 的强耦合（29/29 `pytest` 通过；依赖 `norma` 的 scanner/LLM 套件交 Handoff D）
- [x] [`sklearn`](sklearn/)：`lab.py` 支持 `--seeds` 多种子均值/标准差聚合、产物默认收口 `.local/runs/`、新增 `export-bench`（v1.1）与 `diff` 及零依赖离线单测 `tests/test_lab_offline.py`（3/3 通过；全量 sklearn 实测交 Handoff D）
- [x] [`llm-observability`](llm-observability/)：新增纯 stdlib `bench_export.py`（P50/P95/P99 尾延迟 + TTFT/TPOT SLO goodput + `bench-report-v1.1` 导出与 `diff`）及离线单测 `tests/test_bench_export.py`（2/2 通过；真实监控栈实测交 Handoff B/C）
- [~] [`slatedb-oss`](slatedb-oss/)：已完成 `FaultInjectionObjectStore`、Prometheus `GET /metrics`、`--sim-latency-ms` 与 `bench-report-v1.1` 导出实现及单测（`cargo fmt --check` 通过）；本机因 GCC 9.2.1 触发传递依赖 `aws-lc-sys v0.47.0` 编译器拦截（GCC bug 95189）阻塞编译，交 **Handoff A/D**（GCC ≥ 10 / Clang）复验执行
- [x] **跨 Lab 总看板与文档页统一 HTML 化（同代码一起维护）**：`python3 tools/lab.py dashboard` 已聚合 **13 个 Lab/Suite、16 份实测 `bench-report-v1` 报告**，按四大技术领域整理并生成统一暖纸风 HTML 页面 [DASHBOARD.html](DASHBOARD.html)、[ROADMAP.html](ROADMAP.html) 与 [CHANGELOG.html](CHANGELOG.html)

---

## 三、跨硬件环境 Agent 交接清单（当前宿主机不可直接实测部分）

凡涉及现代 Linux 内核、GPU/CUDA、Apple Silicon Metal/Blender 或云凭据的实测环节，按目标环境分为 4 个交接包，要求每个交接任务完成后统一回传 `bench-report-v1.1` JSON 与脱敏 `RESULTS.md` 增量：

| 交接包 | 目标环境前置条件 | 覆盖 Lab | 核心验收项 |
| --- | --- | --- | --- |
| **Handoff A** | Linux 6.12+/7.0 + `sudo`/BTF + GCC 12+/Clang 18+ + LLVM 18 + `nasm` + `liburing-dev` | `ebpf`、`async-io`、`linux`(PMU/PSI)、`runtime/reactor`、`lowlevel/{nasm,llvm}`、`hashmap`(perfect)、`interpreter/jit` | `ebpf` 01~04 全跑与 `bpftool` 开销；`async-io` 现代 `io_uring` 特性与多线程发压；`reactor` C++20 协程+`epoll`；`lowlevel` `nasm`+`llvm-mca`；`interpreter/jit` M2/M3 与盈亏点 $N^*$；`linux` `perf stat` dTLB 与 cgroup v2/PSI |
| **Handoff B** | NVIDIA CUDA Linux/WSL2（glibc ≥ 2.28、Python 3.12、`nvcc`/`nsys`/`ncu`） | `gpu-kernel`、`llama-cpp`、`llm-system`、`nanojev`、`llm/train`、`llm-observability`(CUDA)、`vla-lab`(EGL) | `llm-system` CUDA Phase 3 / Bridge / Mechanisms 补测；`gpu-kernel` 向量化 Softmax + Triton autotune + M4.1 + `ncu`；`llama-cpp` Lab 4 + `ncu` + `llama-server` 并发分位数；`nanojev` CUDA BF16 + Prefix Sharing；`llm/train` P2 KV Cache 与 P3 基准 |
| **Handoff C** | Apple Silicon macOS（Metal、Blender 5.x、`sandbox-exec`、`ffmpeg`） | `mac-lens`、`blender-labs`、`counting`(ARM64)、`async-io`(kqueue)、`datus-lab`(E2E)、`llm-observability`(Metal P2)、`llm-system`(MPS)、`vla-lab`(GLFW) | `mac-lens` IOReport/Mach VM 实机联调；`blender-labs` 渲染与 `03/04/05`；`datus-lab` 机制验证 + Vector/FTS + Dosi A/B；`llm-observability` P2 真机取消/错误/断连与 6 条件矩阵；`counting` ARM64 LL/SC vs LSE；`async-io` 原生 BSD `kqueue`；`vla-lab` 仿真与黑匣子渲染 |
| **Handoff D** | 现代 glibc Python（SQLite ≥ 3.41）+ 授权凭据 / 外部源码仓 | `slatedb-oss`(OSS+DuckDB)、`ivm/sql-verifier`、`sklearn`(全量实测)、`optimizer-research`(实仓+LLM) | `slatedb-oss` 真实 OSS E2E/Bench + DuckDB 同桶对比；`ivm/sql-verifier` Iceberg v2 + TPC-H/DS 基线；`sklearn` 8 组多种子实测；`optimizer-research` 多引擎实仓模板验证 |

### Handoff B（RTX 5070 Ti `sm_120` WSL2）当前进度与续跑清单（2026-12-20）

- **已完成（本机 RTX 5070 Ti 16 GiB + CUDA 13.3 + PyTorch `2.11.0+cu130` + Triton `3.6.0`）**：
  - [x] **零拷贝共享环境与模型索引对齐**：`~/.MODELS` 全部 7 条路径核验可用；`labs/llm-system/training/.venv` 以 `ml-thin-venv` 零拷贝挂载 `~/.venvs/ml-cu13`（仅 26 MB），`Qwen3-0.6B`（1.5 GB）已软链就位。
  - [x] **[`llm-system`](llm-system/)（已本地提交 `f7dc7200`）**：
    - 修复 Triton FA2 FP32 默认 TF32 精度（显式 `ieee`/`tf32`）与 BF16 ULP 断言，全四层 CUDA/CPU 单测 100% 通过（`engine CUDA 19/19`、`training 52/52`、`bridge CUDA 5/5`、`mechanisms CUDA 3/3`）。
    - 在 `PagedKVCache` + `Qwen3PagedAdapter` / `PagedRolloutEngine` 落地隔离 scratch 块 + 共享显存池分桶 CUDA Graph（LoRA 原位更新零重捕获），真实 `Qwen3-0.6B` 64 路 Rollout 达 **`1,065.9 tok/s`（`16.10×` Naive / `3.75×` Paged Eager / `1.77×` M4 Pro）**。
    - 跑通真实 `Qwen3-0.6B` 200 步 BF16 LoRA SFT（`dev-40 Pass@1 = 58.1%`）→ 90s 等预算三臂 GRPO（`paged_g12_b4` 达 **`486.8 tok/s` / 21 步 / `11.51×` Rollout 提速 / `-16.7pp` 零方差跳过率**）+ Phase A4 早停扫描 + Engine `M3.1–M3.5`（`M3.3` CUDA Graph `2.888 ms / 10.48×`、`M3.5a` Triton `B=16` `0.049 ms / 123.25×`）+ Mechanisms `B1/B2/C1`（`Triton FA2 N=8192 1.83 ms`），结果已回填三处文档。
  - [x] **[`llama-cpp`](llama-cpp/)（`b8578 / f5d1c4179`）**：
    - 以 CUDA 13.3 + `sm_120a` + AVX-512（`-j 4`）完成 5 个核心可执行文件构建；用本地 `Qwen3-4B-Q4_K_M.gguf` 复测通过 `fit-params`、Lab 1（`pp512 9,846 t/s`, `tg128 173.0 t/s`, FA `2.28×`）、Lab 3 消融（`tg128 174.2 vs 61.1 t/s`, CUDA Graphs **`2.85×`**）、Lab 5 离线 `nsys`（`cudaLaunchKernel 51,969 → 3,900`, `-92.5%`）、`llama-cli`（`157.7 t/s`）与 `test-backend-ops MUL_MAT`（`826 GFLOPS`, ~92% GDDR7 带宽）。
- **下次继续展开（按优先级排序）**：
  1. **宿主机 3 项小优化**（一次生效、惠及后续所有 GPU lab）：
     - 调整 `~/.bashrc` 让 `~/.config/cuda-env.sh` 排在 `~/.local/bin` 之后（解决默认 `nvcc` 命中 12.8 而非 13.3）；
     - Windows 侧 `%USERPROFILE%\.wslconfig` 将 `memory=10GB` 调大至 `20GB–24GB`（匹配 16 GiB 显存、解锁 27B offload 与高并发编译）；
     - Windows NVIDIA 控制面板开启 GPU Performance Counters 权限（解锁 `ncu` Roofline / Warp Stall）。
  2. **[`gpu-kernel`](gpu-kernel/)**：补跑新增的 `scheduling/bench_stream_contention.py`（M4.1 单卡流优先级与多进程 Noisy Neighbor）、Triton `@triton.autotune` / 向量化 Softmax 与 `ncu` 剖析。
  3. **[`llama-cpp`](llama-cpp/) 进阶与联动**：起 `llama-server`（`Qwen3-4B-Q4_K_M`, `:8080`）测并发分位数并对接 [`llm/bench`](llm/bench/) 或 [`datus-lab`](datus-lab/)；解锁 `ncu` 后补跑 `make profile-ncu`；如需跑 `Qwen3.8-27B` 则升级 `llama.cpp` 主干。
  4. **[`llm/train`](llm/train/) & [`llm-system`](llm-system/) 深化**：给 `labs/llm/train` 挂 `ml-thin-venv`；在 `llm-system` 上做更长步数（如 300–500s）GRPO 收敛验证，或接入 `bench-report-v1.1` 进总看板。
  5. **扩展 GPU 赛道（按兴趣）**：[`vla-lab`](vla-lab/)（需装 `ffmpeg` + `make clone` 拉取 LeRobot/OpenVLA，走 `MUJOCO_GL=egl`）、[`nanojev`](nanojev/)（拉仓 + `ml-thin-venv` + CUDA BF16）、`Qwen2.5-VL-3B-Instruct`（通过 `~/.venvs/ml-cu13` 中 `vLLM 0.25.0` 起多模态服务）。

---

## 四、30 个 Lab 跟踪总表

状态约定：`[ ]` 待启动 · `[~]` 迭代中 · `[x]` 本机阶段达标 · `[H]` 待跨机 Agent 验收

| Lab | Tier | `bench-report` 接入 | 本机状态 | 跨机交接 |
| --- | :-: | :-: | :-: | --- |
| [`libs`](libs/) | T1 | `[x]` v1.1 + C++17 | `[x]` | — |
| [`lab-viewer`](lab-viewer/) | T1 | `[x]` diff + catalog | `[x]` | — |
| [`cache`](cache/) | T2 | `[x]` 8 策略 `standard` | `[x]` S3-FIFO+SIEVE | 可选 Handoff A (PMU) |
| [`hashmap`](hashmap/) | T2 | `[x]` SwissTable 基线 | `[x]` | Handoff A (`perfect_hash`) |
| [`counting`](counting/) | T2 | `[x]` v1.1 + 96T 基线 | `[x]` | Handoff C (ARM64) |
| [`tinykv`](tinykv/) | T2 | `[x]` v1.1 MemTable+LSM | `[x]` LSM Phase 2 | — |
| [`slatedb-oss`](slatedb-oss/) | T1 | `[~]` v1.1 代码就绪 | `[H]` GCC 9 阻塞 | Handoff A/D (GCC≥10 + OSS) |
| [`ivm`](ivm/) | T1 | `[x]` v1.1 Rust DBSP | `[x]` | Handoff D (`sql-verifier`) |
| [`query-optimizer`](query-optimizer/) | T2 | `[x]` v1.1 + ledger | `[x]` | — |
| [`optimizer-research`](optimizer-research/) | T2 | `[ ]` (工具类) | `[x]` Verifier 已验 | Handoff D (`norma`/实仓) |
| [`interpreter`](interpreter/) | T2 | `[x]` v1.1 3层自举 | `[x]` | Handoff A (`jit`) |
| [`daft`](daft/) | T3 | `[x]` v1.1 timing 实测 | `[x]` | 多机/GPU 按需 |
| [`raylab`](raylab/) | T3 | `[x]` v1.1 exp-12 实测 | `[x]` | 多机/GPU 按需 |
| [`datus-lab`](datus-lab/) | T2 | `[~]` diff + OTLP 解码 | `[x]` 离线 16/16 | Handoff C (E2E) |
| [`linux`](linux/) | T3 | `[x]` v1.1 `kernel-lens` | `[x]` | Handoff A (PMU/PSI) |
| [`ebpf`](ebpf/) | T3 | `[ ]` | `[~]` 静态 P0 已修 | Handoff A (全量实测) |
| [`async-io`](async-io/) | T3 | `[ ]` | `[ ]` | Handoff A + C |
| [`runtime`](runtime/) | T2 | `[x]` v1.1 Chase-Lev | `[x]` | Handoff A (`reactor`) |
| [`lowlevel`](lowlevel/) | T3 | `[x]` v1.1 SIMD | `[x]` | Handoff A (`nasm`/`llvm`) |
| [`k8s-lab`](k8s-lab/) | T1 | `[x]` v1.1 Go 原生 | `[x]` | — |
| [`gpu-kernel`](gpu-kernel/) | T3 | `[ ]` | `[H]` | Handoff B |
| [`llama-cpp`](llama-cpp/) | T3 | `[ ]` | `[~]` `sm_120` Lab 1/3/5 已验 | Handoff B (`ncu`/server/Lab 4) |
| [`llm-system`](llm-system/) | T3 | `[ ]` | `[x]` RTX 5070 Ti 全栈+CG | Handoff B/C (`bench-report` 接入) |
| [`llm-observability`](llm-observability/) | T2 | `[x]` v1.1 `bench_export` | `[x]` 离线导出已验 | Handoff B + C (实栈) |
| [`llm`](llm/)（非 bench） | T2 | `[ ]` | `[~]` P0 已修 | Handoff B/C (`train`/`tutorials`) |
| [`nanojev`](nanojev/) | T3 | `[ ]` | `[H]` | Handoff B + C |
| [`sklearn`](sklearn/) | T2 | `[x]` v1.1 多种子导出 | `[x]` 离线契约已验 | Handoff D (全量实测) |
| [`vla-lab`](vla-lab/) | T3 | `[ ]` | `[~]` P0 已修 | Handoff B / C |
| [`blender-labs`](blender-labs/) | T3 | `[ ]` | `[H]` | Handoff C |
| [`mac-lens`](mac-lens/) | T3 | `[ ]` (监控 TUI) | `[x]` `--doctor`+18/18 | Handoff C (Apple GPU) |
