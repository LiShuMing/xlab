# labs 迭代变更与实测台账（CHANGELOG）

本文件按时间倒序记录 `labs/`（不含 `llm/bench/`）的跨实验底座升级、P0 缺陷清零、关键机制优化与各波次验证结论。每条记录严格区分 `passed` / `failed` / `skipped` / `blocked`，并注明执行硬件画像，避免跨机数据误比。

> 规划与当前进度见 [ROADMAP.md](ROADMAP.md)。

---

## [Unreleased] — 2026-12-19

> 执行宿主机画像：Linux 4.19 x86_64 · Intel Xeon Platinum 8163 (48C/96T, AVX2 + AVX-512) · 503 GiB RAM · glibc 2.17 · 无 GPU · GCC 9.2.1 · Rust 1.94.0 · Go 1.26.2 · Node 22.18.0 · Python 3.11.7。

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
