# labs 迭代变更与实测台账（CHANGELOG）

本文件按时间倒序记录 `labs/`（不含 `llm/bench/`）的跨实验底座升级、P0 缺陷清零、关键机制优化与各波次验证结论。每条记录严格区分 `passed` / `failed` / `skipped` / `blocked`，并注明执行硬件画像，避免跨机数据误比。

> 规划与当前进度见 [ROADMAP.html](ROADMAP.html)，最新实测基准报告见 [DASHBOARD.html](DASHBOARD.html)。

---

## [Unreleased] — 2026-12-20

> 执行宿主机画像（GPU / Handoff B）：Ubuntu 24.04 on WSL2 (`6.6.87`) · AMD Ryzen AI 9 HX 370 (12C Zen 5, AVX-512) · 9.7 GiB WSL RAM · NVIDIA GeForce RTX 5070 Ti (`sm_120`, 15.92 GiB GDDR7, Driver 610.88) · CUDA 13.3 · PyTorch `2.11.0+cu130` · Triton `3.6.0`。

### Handoff B 阶段闭环（RTX 5070 Ti `sm_120`：`llm-system` 全栈 + 分桶 CUDA Graph、`llama-cpp` 实机复测）

- **[`llm-system`](llm-system/)（提交 `f7dc7200`：分桶 CUDA Graph Rollout、Triton 精度修复与 RTX 5070 Ti 四层实测）**：
  - **核心实现**：在 `PagedKVCache` 增加隔离 `extra_scratch_block`，在 `Qwen3PagedAdapter` / `PagedRolloutEngine` 落地共享 `graph_pool_handle` 的分桶 CUDA Graph 纯解码路径（支持 LoRA 原位更新零重捕获，新增 padding + 热更新对拍单测）；修复 `mechanisms` Triton FlashAttention-2 在 Blackwell 上 FP32 默认降 TF32 的问题（FP32 显式 `input_precision="ieee"`、16-bit 保持 `"tf32"`）并校准 BF16 ULP 断言。
  - **实测亮点**（详见 [llm-system/README.md](llm-system/README.md)、[engine/RESULTS.md](llm-system/engine/RESULTS.md)、[mechanisms/README.md](llm-system/mechanisms/README.md)）：
    - 真实 `Qwen3-0.6B` 64 路 GRPO Rollout（BF16）：`naive` `66.2 tok/s` → `paged eager` `284.3 tok/s`（`4.29×`）→ **`paged + CUDA Graph` `1,065.9 tok/s`（`16.10×` Naive / `3.75×` Eager / `1.77×` Apple M4 Pro）**；
    - 真实 `Qwen3-0.6B` 200 步 LoRA SFT（`dev-40 Pass@1 = 58.1%`）→ 90s 三臂 GRPO：`paged_g12_b4` Rollout 吞吐 **`486.8 tok/s`（`11.51×` `naive_g4`）**、90s 完成 **21 步**（vs `naive` 8 步）、零方差死组率降 **`16.7pp`**、BF16 `logprob_gap_mean = 0.00909`；
    - 引擎 `M3.3` CUDA Graph 单步 `30.268 → 2.888 ms`（**`10.48×`**, `293.4 tok/s`）；`M3.5a` Triton PagedAttention `B=16` 单层 **`0.049 ms`（`123.25×` Gather+SDPA）**；机制 `B1` 60 行 Triton FA2 `N=8192` 仅 **`1.83 ms`**（原生 CUDA SDPA `0.99 ms`）。
  - **验证**：`passed`（`engine CUDA 19/19`、`engine CPU 18/19 + 1 skipped`、`training pytest 52/52`、`bridge CUDA 5/5`、`bridge CPU 4/5 + 1 skipped`、`mechanisms CUDA 3/3`、`ruff check/format`、`tools/lab.py test llm-system`、`tools` 80/80、`check_formatting.py`、`check_repo_hygiene.py`）。
- **[`llama-cpp`](llama-cpp/)（`b8578 / f5d1c4179`，`sm_120a + AVX-512` 实机重建与复测）**：
  - 以 CUDA 13.3 + `sm_120a` + `-DGGML_NATIVE=ON`（`-j 4`）编齐 `llama-bench` / `llama-cli` / `llama-fit-params` / `llama-server` / `test-backend-ops`。
  - **实测**（`Qwen3-4B-Q4_K_M.gguf`，详见 [llama-cpp/RESULTS.md](llama-cpp/RESULTS.md)）：`fit-params` 40K ctx 占 `8,437 MiB`；Lab 1 `pp512 9,846 t/s`、`pp2048 @ d4096` FA `2.28×`、`tg128 173.0 t/s`；Lab 3 消融 `tg128 174.19 vs 61.12 t/s`（CUDA Graphs **`2.85×`**）；Lab 5 离线 `nsys`（`DEBUGINFOD_URLS="" --trace=cuda`，`pp512 + tg64`）实证 `cudaLaunchKernel` `51,969 → 3,900`（**`-92.5%`**）、探针下 `tg64 58.22 → 150.14 t/s`（`2.58×`）；`llama-cli` 端到端 `157.7 t/s`；`test-backend-ops MUL_MAT` `f16/bf16` GEMV 达 **`826 GFLOPS`**（~92% GDDR7 带宽）。
  - **验证**：`passed`（`tools/lab.py doctor llama-cpp`、`fit-params`、`bench`、`ablation`、`nsys`、`llama-cli`）；`blocked`（`ncu` 仍受 Windows 宿主机 `ERR_NVGPUCTRPERM` 权限限制）。

---

> 执行宿主机画像：Linux 4.19 x86_64 · Intel Xeon Platinum 8163 (48C/96T, AVX2 + AVX-512) · 503 GiB RAM · glibc 2.17 · 无 GPU · GCC 9.2.1 · Rust 1.94.0 · Go 1.26.2 · Node 22.18.0 · Python 3.11.7。

### Wave 3（P2 旗舰机制深化：`cache` S3-FIFO / SIEVE + `tinykv` LSM Phase 2）

- **[`cache`](cache/)（新增 S3-FIFO SOSP'23 与 SIEVE NSDI'24，扩至 8 策略完整 `standard` 矩阵）**：
  - 在 `policies.h`、`bench.cc`、`tests/probe.cc`、独立 Python 差分模型 `tests/oracle.py` 及 `tools/{run,report}.py` 中完整落地 `s3fifo`（10% Small + 90% Main + 90% Ghost + 2-bit 饱和频率计数）与 `sieve`（单 FIFO + 1-bit `visited` + 巡游淘汰指针 `hand`）。
  - 实测（`standard` 套件 **684 / 684 任务，2,052 样本**，详见 [cache/RESULTS.md](cache/RESULTS.md)）：
    - **SIEVE**：零额外 Ghost/草图内存，8 条负载 CPU 仅 **0.62x–0.84x LRU**（全部 8 策略最快，p99 最低仅 `283–318 ns`），同时取得 `zipf 80.7%`、`scan_mix` 点查 `99.3%`、`interleaved` 点查 `99.5%`、`hot_shift 92.9%` 与全容量 `recency_bursts 75.0%`。
    - **S3-FIFO**：唯一不依赖频率草图却能攻克 `loop` 的策略（C=512 **`46.6%`**，15,821 次 ghost hit），`zipf` **`80.9%`**（8 策略第二，CPU 1.42x LRU vs W-TinyLFU 1.96x），`recency_bursts` 随容量渐进恢复 `54.8% → 70.1% → 75.0%`。
  - 验证：`passed`（`clang-format`、`ruff check`/`ruff format`、Release CTest 2/2、Debug + ASan/UBSan CTest 2/2 覆盖 120 条 C++/Python 差分轨迹、`python3 tools/run.py --suite standard` 684/684）。
- **[`tinykv`](tinykv/)（LSM-Tree Phase 2 持久化存储引擎：WAL + SSTable + Bloom + Compaction + Crash Recovery）**：
  - 新增 `util/coding.{hpp,cpp}`（Castagnoli CRC32C 与定宽编解码 + POSIX `fsync`）、`wal/wal.{hpp,cpp}`（CRC32C 帧日志 + 严格报错与崩溃撕裂尾截断自愈）、`sstable/sstable.{hpp,cpp}`（4 KiB 逐块 CRC32C 数据块 + 10-bit/key Bloom Filter + 稀疏索引 + `TINYKV02` 页脚 + `.tmp` 原子重命名发布）与 `db/lsm_store.{hpp,cpp}`（MemTable 序列号墓碑 + 自动 L0 Flush + 底层全量 Compaction + 原子 `MANIFEST` + 崩溃恢复 + `LsmStats`）；扩展 `bench-cli` 导出 `bench-report-v1.1`。
  - 实测（详见 [tinykv/RESULTS.md](tinykv/RESULTS.md)）：`memtable_iter_scan 32.01 ns/op`（`31.24 Mops/s`）；LSM Phase 2 `lsm_put_nosync 4,785.73 ns/op`（`209 kops/s`）、`lsm_get_hit_sst 28,451.59 ns/op`、`lsm_get_miss_bloom` **`115.58 ns/op`（`8.65 Mops/s`，10-bit Bloom 实测拒绝率 `99.17%`，较读 SSTable 块快 246x）**、`lsm_wal_recovery 674.37 ns/op`（`1.48M records/s`）。
  - 验证：`passed`（`tools/check_headers.py` 11/11 公开头文件 + 合并 TU、Release CTest 2/2、Debug + ASan/UBSan/LSan CTest 2/2 含 1,500 步 `std::map` 差分对拍与撕裂 WAL 尾恢复、`make bench-cli`）。

---

## [Unreleased] — 2026-12-19

> 执行宿主机画像：Linux 4.19 x86_64 · Intel Xeon Platinum 8163 (48C/96T, AVX2 + AVX-512) · 503 GiB RAM · glibc 2.17 · 无 GPU · GCC 9.2.1 · Rust 1.94.0 · Go 1.26.2 · Node 22.18.0 · Python 3.11.7。

### Wave 2（12 个本机可迭代 Lab 全面落地 + 跨 Lab 总看板扩至 13 轨道 / 16 报告）

- **[`counting`](counting/)（`membarrier` 精准限流计数器 + 96 线程实测）**：
  - `MAX_THREADS` 升至 `128`；新增 `impl/08_lim_membarrier.c`（Linux `MEMBARRIER_CMD_PRIVATE_EXPEDITED` + glibc 2.17 `SYS_membarrier=324` 兜底 + TSan/便携回退）；`bench_runner.c` 支持 `--json` 全样本；`tools/report.py` 升级 `bench-report-v1.1` + `manycore` 96T 预设；`tests/test_report.py` 切为原生 `node`。
  - 实测（详见 [counting/RESULTS_X86_64.md](counting/RESULTS_X86_64.md)）：96T `01_atomic` `29.28 Mops/s` vs `02_stat_perthread` **`29,445.32 Mops/s`（1,005.6x）**；`08_lim_membarrier` 单线程 **`230.05 Mops/s`（较回退路径快 5.33x，零信号匹配 `06_lim_sig`）**、limit-steal 公平性 **`0.937`**；16T 伪共享 `cl8 369.51` → `cl64 7,742.72 Mops/s`（**20.95x**）。
  - 验证：`passed`（`make test` 8/8、TSan 0 告警、`tools/lab.py test counting` 4/4、`tools/lab.py lint counting`、`manycore-96t` 实测）。
- **[`ivm`](ivm/)（Rust DBSP `TimeSeries` O(|δ| log N) + 零依赖 `Spine` & `IncrementalJoin`）**：
  - 优化 `rust/src/time_series.rs` 消除 `O(N)` 全量克隆（保持原子错误语义）；新增 `rust/src/spine.rs`（二项堆几何合并 `Spine<K, V>` 与增量双线性 `IncrementalJoin`）、`tests/spine_join.rs`（50 批次随机差分对拍）、`examples/bench_ivm.rs`（`bench-report-v1.1`）并纳入 `tools/modules.toml` `offline_test`。
  - 实测（详见 [ivm/rust/RESULTS.md](ivm/rust/RESULTS.md)）：`TimeSeries` `N=50k` 增量更新 `61.84 µs`、增量查询 **`1.73 µs` vs 全量扫描 `305.42 µs`（177.0x）**；`Spine IncrementalJoin` `N=3000` **`175.91 µs` vs 全量 Join `24,554.41 µs`（139.6x）**。
  - 验证：`passed`（`cargo fmt --check`、`cargo clippy -D warnings`、`tools/lab.py test ivm` 23 pyivm + 5 dbsp + 23 Rust、`bench_ivm`）。
- **[`daft`](daft/)（隔离容器实机 `timing` 基线 + `bootstrap.py` 缺陷修复）**：
  - 修复 `bootstrap.py::extract_layer` 在符号链接临时根目录下的 `is_relative_to` 误报；`lab.py` 新增 `--threads`（`RAYON_NUM_THREADS`）、`export-bench`（v1.1）与 `diff`；补充 `test_lab.py` 回归单测。
  - 实测（10 万行 Parquet，`RAYON_NUM_THREADS=4`，24/24 `timing` 变体全绿，详见 [daft/RESULTS.md](daft/RESULTS.md)）：`builtin` **`13.65 ms`（7.33M rows/s）** vs `batch-16384` **`14.84 ms`（6.74M rows/s，1.09x）** vs `batch-1024` `100.12 ms` vs `row` `533.77 ms`（**39.1x 慢**）；`stateful-thread` `139.75 ms` 较 `stateless-thread` `1,406.07 ms` 快 **10.06x**。
  - 验证：`passed`（`tools/lab.py test daft` 10/10、`./env.sh python lab.py run --case all --mode timing --repeats 2 --threads 4` 24/24、`export-bench`）。
- **[`raylab`](raylab/)（实机 Ray `12_object_spilling` + 离线测试 + `bench-report-v1.1`）**：
  - 新增 `experiments/12_object_spilling.py`、`lab.py export-bench`/`diff`、纯 stdlib `tests/test_lab_offline.py` 并纳入 `tools/modules.toml`。
  - 实测（Ray `3.0.0.dev0`，80 MiB Plasma 写入 16×8 MiB = 128 MiB，详见 [raylab/RESULTS.md](raylab/RESULTS.md)）：Plasma 稳态占 `64.0 MiB`，真实落盘 **`88.0 MiB`（4 个融合 spill 文件）**，全量 `ray.get()` 回读校验 16/16 通过（`730.39 ms`，**`175.25 MiB/s`**），释放引用后 Plasma 回落至 `8.0 MiB`。
  - 验证：`passed`（`tools/lab.py test raylab` 2/2、`labs/raylab/.venv/bin/python labs/raylab/lab.py run 12`）。
- **[`interpreter`](interpreter/)（3 层真自举修复与扩展基准）**：
  - 修复 `self-hosting/xc.c` 硬编码 `debug = 1; assembly = 1;` 与缺少 `/* ... */` 块注释词法支持，消除编译告警；新增 `self-hosting/bench_bootstrap.py`（v1.1）。
  - 实测（详见 [interpreter/RESULTS.md](interpreter/RESULTS.md)）：`layer1_direct 0.90 ms`（`1.00x`）→ `layer2_self_host 5.21 ms`（`5.79x`）→ `layer3_double_self_host 334.34 ms`（`371.49x`），三层均验证输出 `fibonacci(10) = 89`。
  - 验证：`passed`（`tools/lab.py test interpreter`、`tools/lab.py bench interpreter`）。
- **[`linux`](linux/)（`kernel-lens` 调度分位数 + `bench-report-v1.1`）**：
  - `kernel-lens/src/bench.rs` 新增 `scheduler` 往返延迟 `p50`/`p95`/`p99` 分位数；新增 `tools/bench_report_export.py`。
  - 实测（详见 [linux/RESULTS.md](linux/RESULTS.md)）：`cpu 413.37 M iters/s`、`memory 6.70 GiB/s`、`scheduler mean 9.57 µs / p50 9.35 µs / p95 9.67 µs / p99 12.25 µs`、`tcp-loopback 4.17 GiB/s`。
  - 验证：`passed`（`cargo test --offline --locked` 21/21、`tools/lab.py bench linux`）。
- **[`datus-lab`](datus-lab/) & [`mac-lens`](mac-lens/)**：
  - `datus-lab`：纯 stdlib OTLP Protobuf Wire Span 解码器（支持 gzip + span 时延分位数）与 `cli.py diff`；验证：`passed`（`tools/lab.py test datus-lab` 16/16、`ruff check`）。
  - `mac-lens`：修复 `tests/terminal_smoke.py` `CARGO_TARGET_DIR` 查找；新增 `--doctor` JSON 能力自检；验证：`passed`（`cargo fmt --check`、`cargo clippy -D warnings`、`cargo test --offline --locked` 18/18）；Apple 原生 GPU 实测交 Handoff C。
- **[`optimizer-research`](optimizer-research/)、[`sklearn`](sklearn/)、[`llm-observability`](llm-observability/)、[`slatedb-oss`](slatedb-oss/)**：
  - `optimizer-research`：`VerifierAgent` 新增 `source_root` 真实文件/逃逸/行号/SHA-256 校验，惰性化 `agents/__init__.py`；验证：`passed`（`test_verifier_agent.py` + `test_verifier_source_refs.py` 29/29）；`blocked`（依赖 `norma` 的 scanner/LLM 套件，交 Handoff D）。
  - `sklearn`：`--seeds` 多种子聚合、默认输出迁至 `.local/runs/`、`export-bench`/`diff`；验证：`passed`（`tests/test_lab_offline.py` 3/3、`ruff check`）；`blocked`（本机无 `sklearn` wheel，交 Handoff D）。
  - `llm-observability`：新增零依赖 `bench_export.py`（P50/P95/P99 + SLO goodput + v1.1 + `diff`）；验证：`passed`（`tests/test_bench_export.py` 2/2、`ruff check`）；`blocked`（本机无 `prometheus_client`/`opentelemetry`，实栈交 Handoff B/C）。
  - `slatedb-oss`：实现 `FaultInjectionObjectStore`、Prometheus `GET /metrics`、`--sim-latency-ms` 与 `to_bench_report_v1` + 单测；验证：`passed`（`cargo fmt --check` 与静态核验）；`blocked`（编译阶段传递依赖 `aws-lc-sys v0.47.0` 拦截宿主机 GCC 9.2.1 / GCC bug 95189，交 Handoff A/D）。
- **全仓跨 Lab 离线 HTML 出版页（同代码一起维护）**：升级 `labs/lab-viewer` 为暖色书纸风三页离线 HTML（共享暖米纸面配色、衬线标题、加大中英文与等宽字号、左侧双层粘性目录、顶部三页互通与可选夜间纸面切换），同时将 `ROADMAP.md` 与 `CHANGELOG.md` 渲染为配套 HTML，不再在浏览器端暴露裸 Markdown；`python3 tools/lab.py dashboard` 一键生成 [DASHBOARD.html](DASHBOARD.html)（聚合 13 个 Lab/Suite、16 份实测报告）、[ROADMAP.html](ROADMAP.html) 与 [CHANGELOG.html](CHANGELOG.html)，并保持 OS 内核后缀脱敏。

### Wave 1（旗舰打样 + 配套基线 + 全仓总看板）

- **Flagship 1 — [`hashmap`](hashmap/)（SIMD SwissTable + GCC 9 解锁 + 基线）**：
  - 实现 7-bit H2 控制字节 + 16-way SSE2 组探查（`_mm_cmpeq_epi8` / `_mm_movemask_epi8` + 可移植标量回退）+ Abseil 空槽消除（`A + B <= 16`）的 `SwissMap<Key>`；`CMakeLists.txt` 默认 C++17 解锁 GCC 9.2.1 编译；`tools/report.py` 补回 `mean_probes` / `max_probes` / `target_load`。
  - 实测（72 jobs / 216 samples，详见 [hashmap/RESULTS.md](hashmap/RESULTS.md)）：`build-reserved/uint64` `std 105.58ns` → `linear 18.51ns` → **`swiss 12.62ns`（8.37x）**；`churn/uint64` `std 70.90ns` → `linear 34.99ns` → **`swiss 14.17ns`（5.00x，较 linear 快 2.47x）**；`lookup/short256` 0%-hit `std 46.68ns` → `linear 40.01ns`（`mean_probes=2.60, max=24`）→ **`swiss 14.67ns`（3.18x，`mean_probes=1.004, max=2`）**。
  - 验证：`passed`（`tools/lab.py lint hashmap`、`tools/lab.py test hashmap` 8/8、17/17 CTests 含 120 万次差分测试、`tools/lab.py bench hashmap`）；`blocked`（`perfect_hash` 需 C++23 / Handoff A）。
- **Flagship 2 — [`runtime`](runtime/) (`pool/`)（无锁 Chase-Lev Deque + TSan + 16 核扩展）**：
  - 新增 `include/wstp/lockfree_ws_deque.h`（缓存行对齐 `top_`/`bottom_`/`array_` + 动态扩容安全回收 + release/acquire/`seq_cst`），新增零 future `Post(Task)`、`thread_local` 本地提交、自适应退避停泊、`GetStats()` 与零依赖 `bench/pool_cli_bench.cpp`；修复 `bench/bench_latency.cc` 数据竞争。
  - 实测（16 线程非均衡 fork-join 32k tasks，详见 [runtime/pool/RESULTS.md](runtime/pool/RESULTS.md)）：`global_queue 43.88ms`（`729.5 kops/s`）→ `mutex_ws 11.17ms`（`2865.9 kops/s`）→ **`chase_lev_lf 7.34ms`（`4362.6 kops/s`，5.98x vs global / 1.52x vs mutex_ws，122.4k steals，8,888 CAS 失败）**。
  - 验证：`passed`（`tools/lab.py test runtime`、`-fsanitize=thread` 0 告警、`tools/lab.py bench runtime`）；`blocked`（`runtime/reactor` 需 C++20 `<coroutine>` / Handoff A）。
- **Flagship 3 — [`k8s-lab`](k8s-lab/)（零依赖指标体系 + 指数退避 Workqueue + 基准）**：
  - 纯 Go 标准库实现 `internal/workqueue/ratelimiter.go`（最小堆单协程 `RateLimitingQueue`，延迟懒启动无泄漏）、`internal/metrics/metrics.go`（Counter/Gauge/Histogram + Prometheus `/metrics` + `/debug/vars` + `/debug/pprof/` + `bench-report-v1.1` 原子导出），并接入 `ReplicaSetController`；修复 `TestRelistOnWatchBreak` 与 `TestAddWhileProcessingRequeuesOnce` 并发测试竞态；补充 `apis` 测试将覆盖率从 `70.6%` 提至 **98.0%**。
  - 实测（详见 [k8s-lab/RESULTS.md](k8s-lab/RESULTS.md)）：`workqueue Add/Get/Done` `217.2 ns/op`（**0 allocs**）、`store Create/Get/Update` `989.8 ns/op`、`scale_20_pods` `2.40 ms`（P99 reconcile `162.1 µs`）、`scale_60_pods` `5.22 ms`、`self_heal_5_pods` `1.59 ms`、`prefix_aware` 命中率 `86.0%`、`pd_disaggregated` P99 ITL `15.0 ms`。
  - 验证：`passed`（`gofmt`、`go vet`、`go test -race -cover -count=3 ./...` 全部 10 个内部包 80.5%–98.0%、`go test -bench`、`tools/lab.py bench k8s-lab`、`test_lab_contracts.py` Go 分层校验）。
- **Flagship 4 — [`query-optimizer`](query-optimizer/)（结构化 Memo + 下界分支定界 + `JoinAssociateRule`）**：
  - 实现 Group-ID 结构化 Memo 去重、非破坏性子节点物理绑定（修复多级 `FilterPushDown` 丢失缺陷）、可采纳下界 `get_lower_bound_cost()` 与自顶向下预算传递 `_subtract_budget()`、语义守卫 `JoinAssociateRule` 与确定性 `VolcanoPlanner` `RelSet` ID；新增 `compare/bench.py` 与 `cli.py bench-scaling` / `cli.py diff`。
  - 实测（13 组 quick scaling 套件，详见 [query-optimizer/RESULTS.md](query-optimizer/RESULTS.md)）：Volcano 总计 `310.15 ms` vs Cascades **`124.43 ms`（2.49x 提速）**，`star-schema` 代价从 `180,805` 降至 **`106,946.5`（-40.9%，优于 Volcano `109,666.5`）**，触发 **222** 次下界剪枝与 **167** 次 Memo 去重命中，`13/13` 最优性一致、`6/6` 与 DP 精确匹配。
  - 验证：`passed`（`tools/lab.py lint query-optimizer`、`tools/lab.py test query-optimizer` 21 passed / 2 skipped 可选 `sqlglot`、`tools/lab.py bench query-optimizer`、`tools/lab.py diff query-optimizer`、`tools/lab.py test ivm` 23/23）。
- **Wave 1 配套基线与全仓跨 Lab 总看板**：
  - [`cache`](cache/)：恢复 `point_hit_pct`/`scan_hit_pct`/`clock_floor_p50_ns`/`sketch_bytes`/`history_entries` 及 7 项 `ev_*` 计数；`passed`（`tools/lab.py test cache` 5/5、`tools/lab.py bench cache` 42/42 jobs）。
  - [`lowlevel`](lowlevel/) (`simd/`)：单二进制验证 `scalar_aos`（`4998.3 µs`, 4.62 GFLOP/s, 1.00x）、`scalar_soa`（1.00x）、`sse_soa`（4.61x）、`avx2_fma_soa`（**7.77x**, 35.85 GFLOP/s）、`avx512_fma_soa`（7.59x, 35.05 GFLOP/s，误差 `<= 2.38e-7`）；`passed`（`tools/lab.py bench lowlevel`）。
  - [`tinykv`](tinykv/)：零依赖 `bench-cli` 基线（`seq_put 392.75ns`、`rand_put 692.56ns`、`rand_get 588.13ns`、`iter_scan 29.94ns`、`4t_90r10w 1099.02ns`）；`passed`（`tools/lab.py test tinykv` 7 headers、`tools/lab.py bench tinykv`）。
  - **跨 Lab 看板**：`python3 tools/lab.py dashboard` 聚合 7 个 Lab / 9 份实测报告生成 `labs/.local/dashboard.html`（169 KiB）与 `labs/.local/dashboard.md`（44 KiB）。

### Wave 0A（统一可观测性与回归对比底座）

- **`docs/contracts/bench-report-v1.schema.json` + [`libs`](libs/)**：
  - 向后兼容扩展 `1.0` → `1.1`（`run`/`metric_specs`/`artifacts`/`env.host_fingerprint`）；加固 `write_json_atomic`；新增 `bench_report/compare.py`、`bench_report/catalog.py` 与 C++17 单头文件 `labs/libs/bench_report_cpp/bench_report.hpp`。
  - 验证：`passed`（`tools/lab.py lint libs`、`tools/lab.py test libs` JS + 9/9 Python、C++17 `-Wall -Wextra -Werror` 语法检查）。
- **[`lab-viewer`](lab-viewer/) + `tools/lab.py`**：
  - 移除 `tsx` 依赖切至原生 Node 22.18+（`node --test` / `node src/cli.ts`）；修复 `loader.ts` 元数据丢失；新增 `src/diff.ts`（双向 delta SVG）与 `--catalog` 趋势面板（内联 `report_ui/report.js`）；`tools/lab.py` 新增 `bench`/`diff`/`dashboard` 与契约测试。
  - 验证：`passed`（`tools/lab.py test lab-viewer` `tsc --noEmit` + 11/11 tests、`npm --prefix labs/lab-viewer run demo`）。

### Wave 0B（TOP P0 缺陷批量清零）

- `passed`：`vla-lab`（修 `io.mimsave` + 新增 `test_vla_offline.py` 2/2）、`linux`（修 `l_tlb1`/`l_page2` + `-O2` 编译通过）、`ebpf`（静态修 `PERCPU_ARRAY`/`rb_stats`/`CLOCK_MONOTONIC`/`scx_bpf_task_cpu`，`test ebpf` 5/5）、`interpreter`（删 2 个 Mach-O 二进制 + 修 `ms_yacc.y` `$$` + 清理硬编码平台）、`llm`（补 `env/README.md` + 删 `.ipynb_checkpoints/`、`test_micrograd.py` 26/26）、删除纯缓存残留目录 `labs/reasoning-lab/`。
- `passed (static)` / `blocked (runtime)`：`llm-system`（`register_rollout_backend` 消除 `sys.path` 反向导入 + GRPO 参数化，`ruff check` 通过；`torch` 受 glibc 2.17 阻塞，交 Handoff B）、`llm-observability`（修复 Linux CPU/Swap + 多卡 `nvidia-smi` + 无 GPU 降级，`ruff check` 通过；`.local/venv` 未装 `prometheus_client`）、`raylab`（修 `ray_source_revision` 溯源 + 更新 `AGENTS.md`，`ruff check` 通过）。

### 初始化与基线审计

- **全量 30-Lab 代码级只读审计完成**（排除 `llm/bench/`）：建立 [ROADMAP.md](ROADMAP.md) 与本台账，完成 8 完全本机可闭环 / 15 部分本机可迭代 / 7 跨机交接分类与 Handoff A–D 交接包规划。
