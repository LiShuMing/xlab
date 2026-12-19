# xlab Cross-Lab Benchmark Catalog

> 本报告由 `python3 tools/lab.py dashboard` 从各实验最新实测 `bench-report-v1` 产物聚合生成，同代码库一起维护。交互式离线报告见 [DASHBOARD.html](DASHBOARD.html)，演进路线见 [ROADMAP.md](ROADMAP.md)，变更台账见 [CHANGELOG.md](CHANGELOG.md)。

## 目录

- [执行环境与阅读指南](#执行环境与阅读指南)
- [全局总览（按技术领域归类）](#全局总览按技术领域归类)
- [一、数据结构、缓存与存储引擎](#一数据结构缓存与存储引擎)（`cache` · `hashmap` · `lowlevel` · `tinykv`）
- [二、并发、运行时与内核控制面](#二并发运行时与内核控制面)（`counting` · `k8s-lab` · `linux` · `runtime`）
- [三、查询优化、增量计算与编译器](#三查询优化增量计算与编译器)（`interpreter` · `ivm` · `query-optimizer`）
- [四、分布式数据与执行引擎](#四分布式数据与执行引擎)（`daft` · `raylab`）

## 执行环境与阅读指南

| 维度 | 说明 |
| --- | --- |
| 覆盖范围 | 聚合 **16** 份原始快照，去重归纳为 **13** 条实测轨道（覆盖 **4** 个技术领域） |
| 宿主机画像 | `Intel(R) Xeon(R) Platinum 8163 CPU @ 2.50GHz` · `Linux 4.19.91 (x86_64)` · 硬件指纹 `5b7d6cf5f657` |
| 最新更新 | `2026-12-19 21:46 UTC+8` |
| 指标方向 | 延迟、耗时、内存与探查次数类指标为 **↓ 越低越好**；吞吐、命中率与加速比为 **↑ 越高越好** |
| 可比边界 | 全部实测仅代表当前单机 Xeon x86_64（无 GPU）基线；跨硬件对比须核对 `host_fingerprint`；需现代内核/GPU/macOS 的实验见 [ROADMAP.md](ROADMAP.md) Handoff A–D |

## 全局总览（按技术领域归类）

| 领域 | 实验 | 套件 | 快照 | 核心实测指标 | 一句话核心结论 | 提交 / 指纹 | 详报 |
| --- | --- | --- | ---: | --- | --- | --- | --- |
| 存储与底层 | `cache` | `quick` | 1 | `hit_rate_pct = 22.25 (lru)` | 抗扫描负载中 W-TinyLFU 与 ARC 明显优于纯 LRU；本矩阵同时记录准入/淘汰/幽灵命中与延迟分位，便于持续评估 S3-FIFO/SIEVE 等新策略。 | `bfa3906e` / `xeon-8163` | — |
| 存储与底层 | `hashmap` | `quick` | 1 | `median_ns_per_op = 12.62 (swiss (n=4096, hit=50%, uniform))` | 7-bit H2 控制字节组探查 + Abseil 空槽消除使 build-reserved/uint64 提速 8.37x（12.62 ns/op）、churn 提速 5.00x、0%-hit 查找平均探查压低至 1.004 次。 | `13ffbdd4` / `xeon-8163` | [详报](hashmap/RESULTS.md) |
| 存储与底层 | `lowlevel` | `simd` | 1 | `median_us = 643.5 us (avx2_fma_soa)` | AVX2+FMA 达 35.85 GFLOP/s（7.77x 加速）；AVX-512F 实测 35.05 GFLOP/s（7.59x），直观呈现 Skylake-X 512-bit 降频与除法吞吐瓶颈。 | `bfa3906e` / `5b7d6cf5f657` | — |
| 存储与底层 | `tinykv` | `quick` | 2 | `ns_per_op_p50 = 416.09 ns (memtable_seq_put)` | 顺序迭代器扫描达 31.6–33.4 Mops/s（~30 ns/entry），单条记录 Arena 内存开销稳定在 114.4 B；点查与并发吞吐为后续 WAL/SSTable Phase 2 提供基线。 | `4ea118c0` / `5b7d6cf5f657` | — |
| 并发与内核 | `counting` | `manycore` | 1 | `mops_s = 29,993.96 Mops/s (02_stat_perthread)` | 96T 下 Per-Thread 达 29,445 Mops/s（领先全局原子加 1,005.6x）；08_lim_membarrier 零信号单线程达 230.05 Mops/s（5.33x 提速）且窃取公平性 0.937；cl64 消除伪共享提速 20.95x。 | `14f88a56` / `5b7d6cf5f657` | [详报](counting/RESULTS_X86_64.md) |
| 并发与内核 | `k8s-lab` | `quick` | 1 | `ns_per_op = 224.05 ns (workqueue_dedup_cycle)` | Workqueue Add/Get/Done 仅 217 ns/op（0 allocs）；20/60 Pod 扩容分别在 2.40 ms / 5.22 ms 内收敛（P99 reconcile 162 µs）；前缀感知路由命中率 86.0%。 | `13ffbdd4` / `0202cdb7e73d` | [详报](k8s-lab/RESULTS.md) |
| 并发与内核 | `linux` | `kernel-lens` | 1 | `rtt_p50_us = 9.353 us (scheduler)` | 建立本机底层硬件参考尺：ALU 413.37 M iters/s、内存拷贝 6.70 GiB/s、管道调度往返 P50 9.35 µs / P99 12.25 µs、TCP 回环 4.17 GiB/s。 | `4ea118c0` / `5b7d6cf5f657` | [详报](linux/RESULTS.md) |
| 并发与内核 | `runtime` | `pool-scaling` | 1 | `kops_s = 4,362.60 kops/s (chase_lev_lf)` | 16 线程下 chase_lev_lf 达 4,362.6 kops/s（7.34 ms），领先 global_queue 5.98x、领先 mutex_ws 1.52x，并通过 ThreadSanitizer 零竞态验证。 | `13ffbdd4` / `5b7d6cf5f657` | [详报](runtime/pool/RESULTS.md) |
| 优化与编译 | `interpreter` | `self-hosting` | 1 | `wall_ms = 0.9 ms (layer1_direct)` | 修复 xc.c 硬编码调试开关与块注释词法后，三层真自举全部输出 fibonacci(10) = 89，开销梯度 0.90 ms → 5.21 ms（5.79x）→ 334.34 ms（371.49x）。 | `4ea118c0` / `5b7d6cf5f657` | [详报](interpreter/RESULTS.md) |
| 优化与编译 | `ivm` | `quick` | 1 | `inc_query_us = 0.82 us (ts_n1000_d16)` | TimeSeries::apply_batch 消除 O(N) 克隆后，N=50k 增量查询仅 1.73 µs（177.0x 加速）；二项堆 Spine + 双线性增量 Join 在 N=3000 达 175.9 µs（139.6x 加速）。 | `14f88a56` / `xeon-8163` | [详报](ivm/rust/RESULTS.md) |
| 优化与编译 | `query-optimizer` | `quick` | 3 | `cascades_compile_ms = 1.727 ms (aggregation)` | Cascades 总编译耗时 118.6–124.8 ms，较 Volcano 提速 2.49–2.55x（222 次下界剪枝 + 167 次 Memo 去重命中），star-schema 代价下降 40.9% 且 13/13 最优性一致。 | `7603e17b` / `5b7d6cf5f657` | [详报](query-optimizer/RESULTS.md) |
| 数据与分布式 | `daft` | `all-timing` | 1 | `query_ms = 13.65 ms (builtin)` | 行级 UDF 慢于 builtin 39.1x；批大小升至 16384 后耗时从 1,202 ms 骤降至 14.84 ms（6.74M rows/s，接近 builtin 13.65 ms）；有状态线程 UDF 较无状态快 10.06x。 | `4ea118c0` / `5b7d6cf5f657` | [详报](daft/RESULTS.md) |
| 数据与分布式 | `raylab` | `exp-12` | 1 | `restore_throughput_mib_s = 175.25 MiB/s (12_object_spilling)` | Plasma 稳态控制在 64.0 MiB（80% 水位），实测落盘 88.0 MiB（4 个融合文件），16/16 回读校验通过且吞吐 175.25 MiB/s，释放引用后内存回落至 8.0 MiB。 | `4ea118c0` / `5b7d6cf5f657` | [详报](raylab/RESULTS.md) |

## 一、数据结构、缓存与存储引擎

聚焦单机核心数据结构、CPU 缓存/SIMD 微架构与存储内存表：量化哈希探查、缓存准入淘汰策略、SkipList MemTable 及 AVX2/AVX-512 向量化的真实性能边界。

### cache — 缓存准入与淘汰策略矩阵
> 套件 `quick` · 更新 `2026-12-19 18:45 UTC+8` · 提交 `bfa3906e`

- **测试目标**：在 hot_shift、zipf、scan_mix 等确定性访问轨迹上对比 LRU、FIFO、LFU、SLRU、ARC 与 W-TinyLFU 的命中率、单次开销与内部事件计数。
- **核心结论**：抗扫描负载中 W-TinyLFU 与 ARC 明显优于纯 LRU；本矩阵同时记录准入/淘汰/幽灵命中与延迟分位，便于持续评估 S3-FIFO/SIEVE 等新策略。
- **口径说明**：single-thread shared host; no I/O, TTL, writes, pinning or variable-size blocks；equal resident entry budgets; ghost/sketch metadata is additional；policy latency is clock-instrumented; throughput includes full lifecycle；payload budget models 4KiB blocks but does not allocate block payloads；no database runtime or production causality evidence

#### Workload: hot_shift (capacity=64)
| Case | hit_rate_pct | point_hit_pct | scan_hit_pct | median_ns_per_op | cpu_ns_per_op | p50_ns | p95_ns | p99_ns | clock_floor_p50_ns | spread_pct | delta_pct | hit_delta_pp | sketch_bytes | history_entries | sample_count | ev_admissions | ev_evictions | ev_rejections | ev_promotions | ev_demotions | ev_sketch_resets | ev_ghost_hits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| arc | 22.09 | 23.22 | 0 | 376.18 | 376.29 | 449 | 604 | 698 | 27 | 0 | 112.68 | -0.159 | 0 | 64 | 1 | 6,382 | 6,318 | 0 | 829 | 0 | 0 | 1,668 |
| fifo | 21.85 | 22.96 | 0 | 168.44 | 168.48 | 223 | 315 | 389 | 27 | 0 | -4.77 | -0.403 | 0 | 0 | 1 | 6,402 | 6,338 | 0 | 0 | 0 | 0 | 0 |
| lfu | 6.287 | 6.607 | 0 | 390.25 | 390.33 | 431 | 534 | 601 | 27 | 0 | 120.64 | -15.97 | 0 | 0 | 1 | 7,677 | 7,613 | 0 | 0 | 0 | 0 | 0 |
| lru | 22.25 | 23.39 | 0 | 176.87 | 176.91 | 220 | 312 | 392 | 27 | 0 | 0 | 0 | 0 | 0 | 1 | 6,369 | 6,305 | 0 | 0 | 0 | 0 | 0 |
| reference-lru | 22.25 | 23.39 | 0 | 188.7 | 188.73 | 233 | 317 | 363 | 27 | 0 | 6.68 | 0 | 0 | 0 | 1 | 6,369 | 6,305 | 0 | 0 | 0 | 0 | 0 |
| slru p80% | 20.07 | 21.09 | 0 | 184.15 | 184.19 | 219 | 360 | 473 | 27 | 0 | 4.11 | -2.185 | 0 | 0 | 1 | 6,548 | 6,484 | 0 | 382 | 331 | 0 | 0 |
| wtinylfu w1% p80% a10C | 14.28 | 15.01 | 0 | 250.1 | 250.18 | 275 | 451 | 532 | 27 | 0 | 41.4 | -7.971 | 512 | 0 | 1 | 7,022 | 6,958 | 6,412 | 265 | 215 | 12 | 0 |

#### Workload: hot_shift (capacity=256)
| Case | hit_rate_pct | point_hit_pct | scan_hit_pct | median_ns_per_op | cpu_ns_per_op | p50_ns | p95_ns | p99_ns | clock_floor_p50_ns | spread_pct | delta_pct | hit_delta_pp | sketch_bytes | history_entries | sample_count | ev_admissions | ev_evictions | ev_rejections | ev_promotions | ev_demotions | ev_sketch_resets | ev_ghost_hits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| arc | 74.49 | 78.28 | 0 | 183.35 | 183.39 | 122 | 581 | 704 | 27 | 0 | 105.2 | -2.209 | 0 | 256 | 1 | 2,090 | 1,834 | 0 | 641 | 0 | 0 | 669 |
| fifo | 71.75 | 75.41 | 0 | 83.59 | 83.62 | 67 | 303 | 381 | 27 | 0 | -6.45 | -4.944 | 0 | 0 | 1 | 2,314 | 2,058 | 0 | 0 | 0 | 0 | 0 |
| lfu | 21.51 | 22.6 | 0 | 372.51 | 372.59 | 413 | 522 | 599 | 27 | 0 | 316.9 | -55.19 | 0 | 0 | 1 | 6,430 | 6,174 | 0 | 0 | 0 | 0 | 0 |
| lru | 76.7 | 80.6 | 0 | 89.35 | 89.39 | 85 | 292 | 376 | 27 | 0 | 0 | 0 | 0 | 0 | 1 | 1,909 | 1,653 | 0 | 0 | 0 | 0 | 0 |
| reference-lru | 76.7 | 80.6 | 0 | 93.99 | 94.02 | 102 | 279 | 324 | 28 | 0 | 5.19 | 0 | 0 | 0 | 1 | 1,909 | 1,653 | 0 | 0 | 0 | 0 | 0 |
| slru p80% | 63.15 | 66.36 | 0 | 155.07 | 155.11 | 155 | 445 | 525 | 27 | 0 | 73.55 | -13.55 | 0 | 0 | 1 | 3,019 | 2,763 | 0 | 1,060 | 856 | 0 | 0 |
| wtinylfu w1% p80% a10C | 30.9 | 32.47 | 0 | 267.05 | 267.14 | 296 | 522 | 633 | 27 | 0 | 198.87 | -45.8 | 2,048 | 0 | 1 | 5,661 | 5,405 | 4,942 | 639 | 436 | 3 | 0 |

#### Workload: recency_bursts (capacity=64)
| Case | hit_rate_pct | point_hit_pct | median_ns_per_op | cpu_ns_per_op | p50_ns | p95_ns | p99_ns | clock_floor_p50_ns | spread_pct | delta_pct | hit_delta_pp | sketch_bytes | history_entries | sample_count | ev_admissions | ev_evictions | ev_rejections | ev_promotions | ev_demotions | ev_sketch_resets | ev_ghost_hits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| arc | 74.23 | 74.23 | 182.57 | 182.61 | 172 | 548 | 639 | 28 | 0 | 123.09 | -0.769 | 0 | 64 | 1 | 2,111 | 2,047 | 0 | 1,985 | 0 | 0 | 63 |
| fifo | 75 | 75 | 65.53 | 65.55 | 55 | 281 | 357 | 27 | 0 | -19.93 | 0 | 0 | 0 | 1 | 2,048 | 1,984 | 0 | 0 | 0 | 0 | 0 |
| lfu | 2.344 | 2.344 | 396.22 | 396.31 | 434 | 523 | 619 | 28 | 0 | 384.16 | -72.66 | 0 | 0 | 1 | 8,000 | 7,936 | 0 | 0 | 0 | 0 | 0 |
| lru | 75 | 75 | 81.84 | 81.87 | 66 | 276 | 355 | 27 | 0 | 0 | 0 | 0 | 0 | 1 | 2,048 | 1,984 | 0 | 0 | 0 | 0 | 0 |
| reference-lru | 75 | 75 | 80.05 | 80.07 | 91 | 201 | 224 | 27 | 0 | -2.19 | 0 | 0 | 0 | 1 | 2,048 | 1,984 | 0 | 0 | 0 | 0 | 0 |
| slru p80% | 2.344 | 2.344 | 194.52 | 194.56 | 221 | 300 | 403 | 27 | 0 | 137.69 | -72.66 | 0 | 0 | 1 | 8,000 | 7,936 | 0 | 192 | 141 | 0 | 0 |
| wtinylfu w1% p80% a10C | 4.81 | 4.81 | 259.56 | 259.66 | 275 | 446 | 572 | 28 | 0 | 217.16 | -70.19 | 512 | 0 | 1 | 7,798 | 7,734 | 7,346 | 326 | 276 | 12 | 0 |

#### Workload: recency_bursts (capacity=256)
| Case | hit_rate_pct | point_hit_pct | median_ns_per_op | cpu_ns_per_op | p50_ns | p95_ns | p99_ns | clock_floor_p50_ns | spread_pct | delta_pct | hit_delta_pp | sketch_bytes | history_entries | sample_count | ev_admissions | ev_evictions | ev_rejections | ev_promotions | ev_demotions | ev_sketch_resets | ev_ghost_hits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| arc | 74.23 | 74.23 | 184.4 | 184.46 | 166 | 566 | 674 | 27 | 0 | 138.82 | -0.769 | 0 | 256 | 1 | 2,111 | 1,855 | 0 | 1,985 | 0 | 0 | 63 |
| fifo | 75 | 75 | 62.94 | 62.97 | 50 | 281 | 369 | 27 | 0 | -18.48 | 0 | 0 | 0 | 1 | 2,048 | 1,792 | 0 | 0 | 0 | 0 | 0 |
| lfu | 9.375 | 9.375 | 389.02 | 389.13 | 427 | 531 | 654 | 27 | 0 | 403.83 | -65.63 | 0 | 0 | 1 | 7,424 | 7,168 | 0 | 0 | 0 | 0 | 0 |
| lru | 75 | 75 | 77.21 | 77.23 | 64 | 275 | 360 | 28 | 0 | 0 | 0 | 0 | 0 | 1 | 2,048 | 1,792 | 0 | 0 | 0 | 0 | 0 |
| reference-lru | 75 | 75 | 81.14 | 81.17 | 91 | 202 | 233 | 27 | 0 | 5.09 | 0 | 0 | 0 | 1 | 2,048 | 1,792 | 0 | 0 | 0 | 0 | 0 |
| slru p80% | 9.375 | 9.375 | 212.9 | 212.94 | 246 | 348 | 436 | 27 | 0 | 175.73 | -65.63 | 0 | 0 | 1 | 7,424 | 7,168 | 0 | 256 | 52 | 0 | 0 |
| wtinylfu w1% p80% a10C | 14.06 | 14.06 | 295.14 | 295.24 | 306 | 517 | 614 | 28 | 0 | 282.25 | -60.94 | 2,048 | 0 | 1 | 7,040 | 6,784 | 6,348 | 531 | 328 | 3 | 0 |

#### Workload: scan_mix (capacity=64)
| Case | hit_rate_pct | point_hit_pct | scan_hit_pct | median_ns_per_op | cpu_ns_per_op | p50_ns | p95_ns | p99_ns | clock_floor_p50_ns | spread_pct | delta_pct | hit_delta_pp | sketch_bytes | history_entries | sample_count | ev_admissions | ev_evictions | ev_rejections | ev_promotions | ev_demotions | ev_sketch_resets | ev_ghost_hits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| arc | 14.95 | 26.58 | 0 | 392.63 | 392.71 | 454 | 596 | 699 | 27 | 0 | 100.03 | 0.305 | 0 | 64 | 1 | 6,967 | 6,903 | 0 | 629 | 0 | 0 | 1,063 |
| fifo | 14.73 | 26.19 | 0 | 178.95 | 178.99 | 230 | 317 | 383 | 27 | 0 | -8.83 | 0.085 | 0 | 0 | 1 | 6,985 | 6,921 | 0 | 0 | 0 | 0 | 0 |
| lfu | 14 | 24.89 | 0 | 389.96 | 390.04 | 435 | 545 | 658 | 28 | 0 | 98.67 | -0.647 | 0 | 0 | 1 | 7,045 | 6,981 | 0 | 0 | 0 | 0 | 0 |
| lru | 14.65 | 26.04 | 0 | 196.28 | 187.9 | 226 | 316 | 387 | 27 | 0 | 0 | 0 | 0 | 0 | 1 | 6,992 | 6,928 | 0 | 0 | 0 | 0 | 0 |
| reference-lru | 14.65 | 26.04 | 0 | 175.49 | 175.54 | 200 | 290 | 338 | 27 | 0 | -10.59 | 0 | 0 | 0 | 1 | 6,992 | 6,928 | 0 | 0 | 0 | 0 | 0 |
| slru p80% | 14.11 | 25.09 | 0 | 187.19 | 187.22 | 221 | 342 | 475 | 27 | 0 | -4.63 | -0.537 | 0 | 0 | 1 | 7,036 | 6,972 | 0 | 264 | 213 | 0 | 0 |
| wtinylfu w1% p80% a10C | 13.62 | 24.22 | 0 | 247.03 | 247.15 | 277 | 458 | 590 | 28 | 0 | 25.86 | -1.025 | 512 | 0 | 1 | 7,076 | 7,012 | 6,618 | 243 | 193 | 12 | 0 |

#### Workload: scan_mix (capacity=256)
| Case | hit_rate_pct | point_hit_pct | scan_hit_pct | median_ns_per_op | cpu_ns_per_op | p50_ns | p95_ns | p99_ns | clock_floor_p50_ns | spread_pct | delta_pct | hit_delta_pp | sketch_bytes | history_entries | sample_count | ev_admissions | ev_evictions | ev_rejections | ev_promotions | ev_demotions | ev_sketch_resets | ev_ghost_hits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| arc | 53.11 | 94.42 | 0 | 227.34 | 227.38 | 199 | 505 | 565 | 27 | 0 | 74.67 | 4.98 | 0 | 256 | 1 | 3,841 | 3,585 | 0 | 256 | 0 | 0 | 1 |
| fifo | 48.13 | 85.57 | 0 | 118.44 | 118.47 | 178 | 314 | 400 | 27 | 0 | -9 | 0 | 0 | 0 | 1 | 4,249 | 3,993 | 0 | 0 | 0 | 0 | 0 |
| lfu | 53.1 | 94.4 | 0 | 347.52 | 347.6 | 382 | 522 | 713 | 27 | 0 | 167.01 | 4.968 | 0 | 0 | 1 | 3,842 | 3,586 | 0 | 0 | 0 | 0 | 0 |
| lru | 48.13 | 85.57 | 0 | 130.15 | 130.2 | 175 | 310 | 390 | 27 | 0 | 0 | 0 | 0 | 0 | 1 | 4,249 | 3,993 | 0 | 0 | 0 | 0 | 0 |
| reference-lru | 48.13 | 85.57 | 0 | 119.78 | 119.8 | 191 | 245 | 303 | 27 | 0 | -7.97 | 0 | 0 | 0 | 1 | 4,249 | 3,993 | 0 | 0 | 0 | 0 | 0 |
| slru p80% | 52.12 | 92.67 | 0 | 169.86 | 169.9 | 215 | 448 | 551 | 27 | 0 | 30.51 | 3.992 | 0 | 0 | 1 | 3,922 | 3,666 | 0 | 847 | 643 | 0 | 0 |
| wtinylfu w1% p80% a10C | 52.83 | 93.92 | 0 | 229.72 | 229.76 | 275 | 528 | 636 | 27 | 0 | 76.5 | 4.7 | 2,048 | 0 | 1 | 3,864 | 3,608 | 3,593 | 878 | 675 | 3 | 0 |

### hashmap — SIMD SwissTable 哈希表
> 套件 `quick` · 更新 `2026-12-19 18:50 UTC+8` · 提交 `13ffbdd4` · 完整分析：[hashmap/RESULTS.md](hashmap/RESULTS.md)

- **测试目标**：在 uint64 / short64 / short256 / long256 四类键型与 build / lookup / churn 负载下，横向对比 std::unordered_map、Linear Probing 与 16-way SSE2 SwissTable。
- **核心结论**：7-bit H2 控制字节组探查 + Abseil 空槽消除使 build-reserved/uint64 提速 8.37x（12.62 ns/op）、churn 提速 5.00x、0%-hit 查找平均探查压低至 1.004 次。
- **口径说明**：shared host；warm independent-query throughput；batch sample ranges are not operation percentiles；memory excludes allocator overhead and shared literals

#### build-growing / strings
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=4096, hit=50%, uniform) | 208.8 | 206.87 | 218.16 | 5.41 | 1.035 | -3.38 | 196,656 | 95,858 | 0.5 | 3 |
| std (n=4096, hit=50%, uniform) | 216.12 | 216.03 | 219.3 | 1.51 | 1 | 0 | 224,048 | 95,858 | 0.545 | 3 |
| swiss (n=4096, hit=50%, uniform) | 157.57 | 157.29 | 158.88 | 1.01 | 1.372 | -27.09 | 204,904 | 95,858 | 0.5 | 3 |

#### build-growing / uint64
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=4096, hit=50%, uniform) | 60.12 | 60.06 | 60.41 | 0.59 | 2.397 | -58.28 | 131,120 | 32,768 | 0.5 | 3 |
| std (n=4096, hit=50%, uniform) | 144.09 | 142.98 | 147.08 | 2.85 | 1 | 0 | 191,280 | 32,768 | 0.545 | 3 |
| swiss (n=4096, hit=50%, uniform) | 49.01 | 48.9 | 49.23 | 0.68 | 2.94 | -65.98 | 139,368 | 32,768 | 0.5 | 3 |

#### build-reserved / strings
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=4096, hit=50%, uniform) | 63.89 | 63.64 | 64.93 | 2.01 | 2.734 | -63.42 | 196,656 | 95,858 | 0.5 | 3 |
| std (n=4096, hit=50%, uniform) | 174.64 | 174.2 | 176.75 | 1.46 | 1 | 0 | 207,936 | 95,858 | 0.744 | 3 |
| swiss (n=4096, hit=50%, uniform) | 53.44 | 52.79 | 62.76 | 18.66 | 3.268 | -69.4 | 204,904 | 95,858 | 0.5 | 3 |

#### build-reserved / uint64
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=4096, hit=50%, uniform) | 18.51 | 18.5 | 18.59 | 0.49 | 5.703 | -82.47 | 131,120 | 32,768 | 0.5 | 3 |
| std (n=4096, hit=50%, uniform) | 105.58 | 104.88 | 105.64 | 0.73 | 1 | 0 | 175,168 | 32,768 | 0.744 | 3 |
| swiss (n=4096, hit=50%, uniform) | 12.62 | 12.61 | 12.94 | 2.62 | 8.368 | -88.05 | 139,368 | 32,768 | 0.5 | 3 |

#### churn / strings
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=4096, hit=50%, uniform) | 103.86 | 102.91 | 103.88 | 0.94 | 1.333 | -24.97 | 196,656 | 95,858 | 0.5 | 3 |
| std (n=4096, hit=50%, uniform) | 138.44 | 137.88 | 138.49 | 0.45 | 1 | 0 | 207,936 | 95,858 | 0.744 | 3 |
| swiss (n=4096, hit=50%, uniform) | 56.84 | 56.76 | 57.66 | 1.59 | 2.436 | -58.94 | 204,904 | 95,858 | 0.5 | 3 |

#### churn / uint64
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=4096, hit=50%, uniform) | 34.99 | 34.76 | 35.02 | 0.74 | 2.027 | -50.66 | 131,120 | 32,768 | 0.5 | 3 |
| std (n=4096, hit=50%, uniform) | 70.9 | 70.68 | 70.96 | 0.39 | 1 | 0 | 175,168 | 32,768 | 0.744 | 3 |
| swiss (n=4096, hit=50%, uniform) | 14.17 | 14.16 | 14.19 | 0.23 | 5.004 | -80.01 | 139,368 | 32,768 | 0.5 | 3 |

#### lookup / prefix64
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | mean_probes | max_probes | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=64, hit=0%, uniform) | 100.67 | 100.42 | 100.79 | 0.36 | 1.075 | -7 | 3,120 | 3,072 | 0.5 | 2.603 | 12 | 3 |
| sorted (n=64, hit=0%, uniform) | 99.94 | 97.86 | 100.69 | 2.83 | 1.083 | -7.68 | 1,560 | 3,072 | 1 | — | — | 3 |
| std (n=64, hit=0%, uniform) | 108.26 | 108.03 | 108.77 | 0.68 | 1 | 0 | 3,344 | 3,072 | 0.719 | — | — | 3 |
| swiss (n=64, hit=0%, uniform) | 66.43 | 66.36 | 66.46 | 0.15 | 1.63 | -38.64 | 3,304 | 3,072 | 0.5 | 1 | 1 | 3 |
| linear (n=64, hit=50%, uniform) | 105.31 | 105.06 | 105.39 | 0.31 | 1.091 | -8.34 | 3,120 | 3,072 | 0.5 | 2.095 | 12 | 3 |
| sorted (n=64, hit=50%, uniform) | 100.03 | 99.86 | 100.16 | 0.3 | 1.148 | -12.93 | 1,560 | 3,072 | 1 | — | — | 3 |
| std (n=64, hit=50%, uniform) | 114.88 | 114.76 | 115 | 0.21 | 1 | 0 | 3,344 | 3,072 | 0.719 | — | — | 3 |
| swiss (n=64, hit=50%, uniform) | 89.46 | 89.33 | 89.49 | 0.18 | 1.284 | -22.13 | 3,304 | 3,072 | 0.5 | 1 | 1 | 3 |
| linear (n=64, hit=100%, uniform) | 89.07 | 88.45 | 93.21 | 5.34 | 1.13 | -11.54 | 3,120 | 3,072 | 0.5 | 1.594 | 10 | 3 |
| sorted (n=64, hit=100%, uniform) | 96.01 | 95.75 | 96.33 | 0.6 | 1.049 | -4.65 | 1,560 | 3,072 | 1 | — | — | 3 |
| std (n=64, hit=100%, uniform) | 100.69 | 100.67 | 100.97 | 0.3 | 1 | 0 | 3,344 | 3,072 | 0.719 | — | — | 3 |
| swiss (n=64, hit=100%, uniform) | 77.5 | 77.04 | 78.72 | 2.16 | 1.299 | -23.03 | 3,304 | 3,072 | 0.5 | 1 | 1 | 3 |

#### lookup / short256
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | mean_probes | max_probes | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=256, hit=0%, uniform) | 40.01 | 39.9 | 40.29 | 0.99 | 1.167 | -14.29 | 12,336 | 2,048 | 0.5 | 2.601 | 24 | 3 |
| sorted (n=256, hit=0%, uniform) | 123.82 | 123.56 | 124.37 | 0.66 | 0.377 | 165.27 | 6,168 | 2,048 | 1 | — | — | 3 |
| std (n=256, hit=0%, uniform) | 46.68 | 46.5 | 46.79 | 0.62 | 1 | 0 | 13,184 | 2,048 | 0.713 | — | — | 3 |
| swiss (n=256, hit=0%, uniform) | 14.67 | 14.66 | 14.68 | 0.12 | 3.182 | -68.58 | 12,904 | 2,048 | 0.5 | 1.004 | 2 | 3 |
| linear (n=256, hit=50%, uniform) | 40.07 | 40.03 | 41.11 | 2.69 | 1.322 | -24.36 | 12,336 | 2,048 | 0.5 | 2.01 | 24 | 3 |
| sorted (n=256, hit=50%, uniform) | 125.26 | 124.95 | 125.62 | 0.53 | 0.423 | 136.43 | 6,168 | 2,048 | 1 | — | — | 3 |
| std (n=256, hit=50%, uniform) | 52.98 | 52.98 | 53.02 | 0.07 | 1 | 0 | 13,184 | 2,048 | 0.713 | — | — | 3 |
| swiss (n=256, hit=50%, uniform) | 27.52 | 27.52 | 28.2 | 2.48 | 1.925 | -48.06 | 12,904 | 2,048 | 0.5 | 1.002 | 2 | 3 |
| linear (n=256, hit=100%, uniform) | 26.48 | 26.45 | 26.64 | 0.71 | 1.416 | -29.4 | 12,336 | 2,048 | 0.5 | 1.462 | 12 | 3 |
| sorted (n=256, hit=100%, uniform) | 120.9 | 120.49 | 123.63 | 2.6 | 0.31 | 222.37 | 6,168 | 2,048 | 1 | — | — | 3 |
| std (n=256, hit=100%, uniform) | 37.5 | 37.49 | 37.83 | 0.91 | 1 | 0 | 13,184 | 2,048 | 0.713 | — | — | 3 |
| swiss (n=256, hit=100%, uniform) | 18.9 | 18.87 | 18.91 | 0.19 | 1.984 | -49.59 | 12,904 | 2,048 | 0.5 | 1 | 1 | 3 |

#### lookup / short64
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | mean_probes | max_probes | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=64, hit=0%, uniform) | 32.74 | 32.73 | 32.82 | 0.26 | 1.151 | -13.1 | 3,120 | 512 | 0.5 | 1.859 | 5 | 3 |
| sorted (n=64, hit=0%, uniform) | 90.75 | 90.15 | 91.32 | 1.29 | 0.415 | 140.83 | 1,560 | 512 | 1 | — | — | 3 |
| std (n=64, hit=0%, uniform) | 37.68 | 37.66 | 37.78 | 0.32 | 1 | 0 | 3,344 | 512 | 0.719 | — | — | 3 |
| swiss (n=64, hit=0%, uniform) | 14.8 | 14.79 | 14.85 | 0.37 | 2.546 | -60.73 | 3,304 | 512 | 0.5 | 1 | 1 | 3 |
| linear (n=64, hit=50%, uniform) | 37.22 | 37.14 | 37.34 | 0.53 | 1.363 | -26.63 | 3,120 | 512 | 0.5 | 1.659 | 5 | 3 |
| sorted (n=64, hit=50%, uniform) | 91.84 | 91.77 | 92.03 | 0.29 | 0.552 | 81.06 | 1,560 | 512 | 1 | — | — | 3 |
| std (n=64, hit=50%, uniform) | 50.73 | 50.64 | 50.74 | 0.19 | 1 | 0 | 3,344 | 512 | 0.719 | — | — | 3 |
| swiss (n=64, hit=50%, uniform) | 27.35 | 27.29 | 27.87 | 2.13 | 1.855 | -46.09 | 3,304 | 512 | 0.5 | 1 | 1 | 3 |
| linear (n=64, hit=100%, uniform) | 26.91 | 26.86 | 27 | 0.52 | 1.437 | -30.42 | 3,120 | 512 | 0.5 | 1.442 | 4 | 3 |
| sorted (n=64, hit=100%, uniform) | 88.6 | 88.32 | 95.96 | 8.62 | 0.436 | 129.13 | 1,560 | 512 | 1 | — | — | 3 |
| std (n=64, hit=100%, uniform) | 38.67 | 38.66 | 38.7 | 0.11 | 1 | 0 | 3,344 | 512 | 0.719 | — | — | 3 |
| swiss (n=64, hit=100%, uniform) | 18.37 | 18.35 | 18.46 | 0.61 | 2.105 | -52.5 | 3,304 | 512 | 0.5 | 1 | 1 | 3 |

#### lookup / short8
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | mean_probes | max_probes | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=8, hit=0%, uniform) | 37.96 | 37.92 | 38.07 | 0.39 | 1.258 | -20.49 | 432 | 64 | 0.5 | 2.613 | 5 | 3 |
| sorted (n=8, hit=0%, uniform) | 46.59 | 46.01 | 47.04 | 2.22 | 1.025 | -2.41 | 216 | 64 | 1 | — | — | 3 |
| std (n=8, hit=0%, uniform) | 47.75 | 47.52 | 47.78 | 0.53 | 1 | 0 | 480 | 64 | 0.727 | — | — | 3 |
| swiss (n=8, hit=0%, uniform) | 13.48 | 13.47 | 13.93 | 3.4 | 3.543 | -71.78 | 504 | 64 | 0.5 | 1 | 1 | 3 |
| linear (n=8, hit=50%, uniform) | 37.02 | 37.02 | 37.25 | 0.63 | 1.43 | -30.07 | 432 | 64 | 0.5 | 1.933 | 5 | 3 |
| sorted (n=8, hit=50%, uniform) | 48.14 | 47.92 | 48.34 | 0.88 | 1.1 | -9.07 | 216 | 64 | 1 | — | — | 3 |
| std (n=8, hit=50%, uniform) | 52.94 | 52.94 | 53.69 | 1.41 | 1 | 0 | 480 | 64 | 0.727 | — | — | 3 |
| swiss (n=8, hit=50%, uniform) | 28.84 | 28.75 | 29.31 | 1.94 | 1.836 | -45.53 | 504 | 64 | 0.5 | 1 | 1 | 3 |
| linear (n=8, hit=100%, uniform) | 20.28 | 20.22 | 20.3 | 0.35 | 2.317 | -56.85 | 432 | 64 | 0.5 | 1.249 | 3 | 3 |
| sorted (n=8, hit=100%, uniform) | 45.92 | 45.73 | 47.45 | 3.75 | 1.023 | -2.28 | 216 | 64 | 1 | — | — | 3 |
| std (n=8, hit=100%, uniform) | 46.99 | 42.3 | 48.29 | 12.75 | 1 | 0 | 480 | 64 | 0.727 | — | — | 3 |
| swiss (n=8, hit=100%, uniform) | 22.74 | 22.72 | 22.83 | 0.48 | 2.067 | -51.61 | 504 | 64 | 0.5 | 1 | 1 | 3 |

#### lookup / strings
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | mean_probes | max_probes | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=4096, hit=50%, uniform) | 73.79 | 73.68 | 74.01 | 0.45 | 1.187 | -15.73 | 196,656 | 95,858 | 0.5 | 1.993 | 22 | 3 |
| std (n=4096, hit=50%, uniform) | 87.56 | 87.37 | 87.78 | 0.46 | 1 | 0 | 207,936 | 95,858 | 0.744 | — | — | 3 |
| swiss (n=4096, hit=50%, uniform) | 56.52 | 56.52 | 56.72 | 0.35 | 1.549 | -35.45 | 204,904 | 95,858 | 0.5 | 1.003 | 2 | 3 |

#### lookup / uint64
| Case | median_ns_per_op | min_ns_per_op | max_ns_per_op | spread_pct | speedup | delta_pct | map_bytes | key_bytes | actual_load | mean_probes | max_probes | sample_count |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linear (n=4096, hit=50%, uniform) | 21.25 | 21.22 | 21.26 | 0.2 | 2.027 | -50.66 | 131,120 | 32,768 | 0.5 | 2.034 | 24 | 3 |
| std (n=4096, hit=50%, uniform) | 43.06 | 42.98 | 43.41 | 1 | 1 | 0 | 175,168 | 32,768 | 0.744 | — | — | 3 |
| swiss (n=4096, hit=50%, uniform) | 13.07 | 13.05 | 13.18 | 0.94 | 3.296 | -69.66 | 139,368 | 32,768 | 0.5 | 1.004 | 2 | 3 |

### lowlevel — SIMD 向量化（Scalar → SSE → AVX2 → AVX-512）
> 套件 `simd` · 提交 `bfa3906e`

- **测试目标**：在 65,539 个粒子的牛顿引力 N-body 核心循环上，同二进制校验并对比 AoS/SoA 标量、SSE、AVX2+FMA 与 AVX-512F 吞吐与浮点精度。
- **核心结论**：AVX2+FMA 达 35.85 GFLOP/s（7.77x 加速）；AVX-512F 实测 35.05 GFLOP/s（7.59x），直观呈现 Skylake-X 512-bit 降频与除法吞吐瓶颈。
- **口径说明**：Deterministic non-zero init + epsilon softening; verified against scalar_aos.

#### Particle-Force SIMD Matrix
| Case | median_us | p95_us | p99_us | gflops | speedup_vs_scalar_aos | max_abs_err |
| --- | --- | --- | --- | --- | --- | --- |
| scalar_aos | 4,998.30 | 5,081.80 | 5,087.30 | 4.62 | 1 | 0 |
| scalar_soa | 4,984.70 | 5,117.90 | 5,227.30 | 4.63 | 1 | 0 |
| sse_soa | 1,084.20 | 1,213.80 | 1,292.40 | 21.28 | 4.61 | 0 |
| avx2_fma_soa | 643.5 | 656 | 657.1 | 35.85 | 7.77 | 0 |
| avx512_fma_soa | 658.2 | 677.5 | 681.8 | 35.05 | 7.59 | 0 |

### tinykv — C++ MemTable (Arena + SkipList)
> 套件 `quick` · 提交 `4ea118c0`

- **测试目标**：测量无外部依赖的 Arena + SkipList MemTable 顺序/随机写、点查、全表顺序扫描与 4 线程 90R/10W 并发延迟，并与 std::map / std::unordered_map 对照。
- **核心结论**：顺序迭代器扫描达 31.6–33.4 Mops/s（~30 ns/entry），单条记录 Arena 内存开销稳定在 114.4 B；点查与并发吞吐为后续 WAL/SSTable Phase 2 提供基线。
- **口径说明**：Fixed-size pre-generated keys; MemTable iterator SeekToFirst() verified.

#### Put Throughput (N=20000)
| Case | ns_per_op_p50 | ns_per_op_p95 | ns_per_op_p99 | mops_s | spread_pct | bytes_per_entry |
| --- | --- | --- | --- | --- | --- | --- |
| memtable_seq_put | 416.09 | 422.36 | 422.36 | 2.403 | 38.2 | 114.4 |
| memtable_rand_put | 714.65 | 720.76 | 720.76 | 1.399 | 2.9 | 114.4 |
| std_map_rand_put | 465.03 | 465.36 | 465.36 | 2.15 | 0.9 | — |

#### Read / Scan / Contention (N=20000)
| Case | ns_per_op_p50 | ns_per_op_p95 | ns_per_op_p99 | mops_s | spread_pct |
| --- | --- | --- | --- | --- | --- |
| memtable_rand_get | 582.29 | 587.16 | 587.16 | 1.717 | 2.3 |
| memtable_iter_scan | 31.66 | 31.77 | 31.77 | 31.58 | 1.6 |
| std_map_rand_get | 326.3 | 327.99 | 327.99 | 3.065 | 0.8 |
| std_umap_rand_get | 91.74 | 92.01 | 92.01 | 10.9 | 0.8 |
| memtable_4t_90r10w | 962.37 | 983.45 | 983.45 | 1.039 | 11.8 |

## 二、并发、运行时与内核控制面

覆盖多核并行计数与伪共享、无锁 Work-Stealing 线程池、Linux 调度/内存/网络基线以及 Kubernetes 控制器收敛循环，直观展示锁竞争与无锁/分片设计在多核下的分化。

### counting — 96 核并行计数器与 membarrier 限流
> 套件 `manycore` · 更新 `2026-12-19 21:29 UTC+8` · 提交 `14f88a56` · 完整分析：[counting/RESULTS_X86_64.md](counting/RESULTS_X86_64.md)

- **测试目标**：基于 perfbook 第 5 章在 1–96 线程 Xeon 上对比全局原子加、Per-Thread 统计、Striped 与精准限流（含 Linux membarrier 快速路径）及伪共享对齐。
- **核心结论**：96T 下 Per-Thread 达 29,445 Mops/s（领先全局原子加 1,005.6x）；08_lim_membarrier 零信号单线程达 230.05 Mops/s（5.33x 提速）且窃取公平性 0.937；cl64 消除伪共享提速 20.95x。
- **口径说明**：Throughput (mops_s) and latency (ns_per_op) use median across repeats.；speedup_vs_atomic compares each implementation against 01_atomic in the same group.

#### Threads=1 | read=0.00% | batch=1024 | arch=native (cl=64B)
| Case | mops_s | ns_per_op | fairness_min_max | cv_pct | total_ops | elapsed_ms | speedup_vs_atomic |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01_atomic | 99.73 | 10.03 | 1 | 0.25 | 24,938,688 | 250.05 | 1 |
| 02_stat_perthread | 480.78 | 2.08 | 1 | 0.25 | 120,219,648 | 250.05 | 4.821 |
| 03_stat_end | 467.62 | 2.14 | 1 | 0.26 | 116,928,256 | 250.05 | 4.689 |
| 04_lim_simple | 323.6 | 3.09 | 1 | 0.18 | 80,916,096 | 250.05 | 3.245 |
| 05_lim_atomic | 72.64 | 13.77 | 1 | 0.1 | 18,164,416 | 250.05 | 0.728 |
| 06_lim_sig | 234.49 | 4.26 | 1 | 0.51 | 58,635,968 | 250.05 | 2.351 |
| 07_striped | 99.46 | 10.05 | 1 | 0.07 | 24,870,848 | 250.05 | 0.997 |
| 08_lim_membarrier | 228.22 | 4.38 | 1 | 0.97 | 57,065,984 | 250.05 | 2.288 |

#### Threads=4 | read=0.00% | batch=1024 | arch=native (cl=64B)
| Case | mops_s | ns_per_op | fairness_min_max | cv_pct | total_ops | elapsed_ms | speedup_vs_atomic |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01_atomic | 39.74 | 100.65 | 0.964 | 1.55 | 9,937,792 | 250.05 | 1 |
| 02_stat_perthread | 1,895.53 | 2.11 | 0.946 | 1.75 | 473,981,632 | 250.05 | 47.7 |
| 03_stat_end | 1,848.22 | 2.16 | 0.959 | 2.5 | 462,185,472 | 250.07 | 46.51 |
| 04_lim_simple | 1,028.98 | 3.89 | 0.761 | 7.58 | 257,295,936 | 250.05 | 25.89 |
| 05_lim_atomic | 281.26 | 14.22 | 0.984 | 1.13 | 70,328,256 | 250.05 | 7.078 |
| 06_lim_sig | 791.34 | 5.05 | 0.759 | 5.15 | 197,877,312 | 250.05 | 19.91 |
| 07_striped | 394.94 | 10.13 | 0.988 | 0.58 | 98,755,968 | 250.05 | 9.938 |
| 08_lim_membarrier | 614.42 | 6.51 | 0.875 | 0.4 | 153,636,672 | 250.05 | 15.46 |

#### Threads=16 | read=0.00% | batch=1024 | arch=native (cl=64B)
| Case | mops_s | ns_per_op | fairness_min_max | cv_pct | total_ops | elapsed_ms | speedup_vs_atomic |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01_atomic | 36.69 | 436.11 | 0.591 | 0.95 | 9,172,416 | 250.01 | 1 |
| 02_stat_perthread | 7,642.96 | 2.09 | 0.917 | 0.33 | 1,911,130,624 | 250.05 | 208.31 |
| 03_stat_end | 7,231.54 | 2.21 | 0.852 | 1.34 | 1,808,243,200 | 250.05 | 197.1 |
| 04_lim_simple | 1,202.96 | 13.3 | 0.895 | 1.35 | 300,798,720 | 250.05 | 32.79 |
| 05_lim_atomic | 759 | 21.08 | 0.713 | 1 | 189,788,416 | 250.05 | 20.69 |
| 06_lim_sig | 1,240.62 | 12.9 | 0.744 | 0.68 | 310,219,200 | 250.05 | 33.81 |
| 07_striped | 1,585.46 | 10.09 | 0.977 | 0.36 | 396,447,104 | 250.05 | 43.21 |
| 08_lim_membarrier | 519.29 | 30.81 | 0.613 | 2.23 | 129,851,456 | 250.06 | 14.15 |

#### Threads=48 | read=0.00% | batch=1024 | arch=native (cl=64B)
| Case | mops_s | ns_per_op | fairness_min_max | cv_pct | total_ops | elapsed_ms | speedup_vs_atomic |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01_atomic | 25.75 | 1,863.93 | 0.534 | 3.14 | 6,442,560 | 250.18 | 1 |
| 02_stat_perthread | 22,566.95 | 2.13 | 0.69 | 0.62 | 5,642,884,992 | 250.05 | 876.39 |
| 03_stat_end | 21,440.89 | 2.24 | 0.592 | 1.23 | 5,361,361,792 | 250.05 | 832.66 |
| 04_lim_simple | 816.7 | 58.77 | 0.829 | 0.12 | 204,215,936 | 250.05 | 31.72 |
| 05_lim_atomic | 689.1 | 69.66 | 0.855 | 0.06 | 172,313,920 | 250.06 | 26.76 |
| 06_lim_sig | 830.73 | 57.78 | 0.851 | 0.27 | 207,723,328 | 250.05 | 32.26 |
| 07_striped | 4,731.28 | 10.15 | 0.924 | 0.07 | 1,183,065,344 | 250.05 | 183.74 |
| 08_lim_membarrier | 269.38 | 178.19 | 0.803 | 0.35 | 67,358,656 | 250.05 | 10.46 |

#### Threads=96 | read=0.00% | batch=1024 | arch=native (cl=64B)
| Case | mops_s | ns_per_op | fairness_min_max | cv_pct | total_ops | elapsed_ms | speedup_vs_atomic |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01_atomic | 27.15 | 3,535.78 | 0.022 | 2.16 | 6,790,592 | 250.1 | 1 |
| 02_stat_perthread | 29,993.96 | 3.2 | 0.065 | 1.56 | 7,500,088,768 | 250.05 | 1,104.75 |
| 03_stat_end | 26,767.92 | 3.59 | 0.062 | 0.82 | 6,693,401,152 | 250.05 | 985.93 |
| 04_lim_simple | 883.15 | 108.7 | 0.007 | 0.51 | 220,806,400 | 250.02 | 32.53 |
| 05_lim_atomic | 805.49 | 119.18 | 0.059 | 0.36 | 201,431,488 | 250.07 | 29.67 |
| 06_lim_sig | 837.12 | 114.68 | 0.491 | 0.53 | 209,327,552 | 250.06 | 30.83 |
| 07_striped | 389.06 | 246.75 | 0.084 | 6.76 | 97,285,120 | 250.05 | 14.33 |
| 08_lim_membarrier | 279.14 | 343.91 | 0.292 | 0.36 | 69,801,344 | 250.06 | 10.28 |

### k8s-lab — mini Kubernetes 控制面收敛与组件基准
> 套件 `quick` · 更新 `2026-12-19 11:01 UTC` · 提交 `13ffbdd4` · 完整分析：[k8s-lab/RESULTS.md](k8s-lab/RESULTS.md)

- **测试目标**：端到端测量纯 Go 实现的 MVCC Store、指数退避 RateLimitingQueue、ReplicaSet 扩缩容/自愈收敛，以及 LLM 前缀感知路由与 PD 分离模拟延迟。
- **核心结论**：Workqueue Add/Get/Done 仅 217 ns/op（0 allocs）；20/60 Pod 扩容分别在 2.40 ms / 5.22 ms 内收敛（P99 reconcile 162 µs）；前缀感知路由命中率 86.0%。
- **口径说明**：All components run in-process with zero external dependencies (pure Go stdlib).；ReplicaSet convergence uses kubelet WithStartupDelay(0) and RateLimitingQueue exponential backoff.

#### Control-Plane Primitives
| Case | iterations | ns_per_op | ops_per_sec |
| --- | --- | --- | --- |
| store_put_get_update | 20,000 | 1,214.46 | 823,410.45 |
| store_list_256 | 1,000 | 96,510.55 | 10,361.56 |
| workqueue_dedup_cycle | 50,000 | 224.05 | 4,463,338.05 |

#### ReplicaSet End-to-End Convergence
| Case | conflicts | converge_ms | expectations_skipped | pods_per_sec | reconcile_p50_us | reconcile_p99_us | reconciles | pods_recreated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| scale_20_pods | 0 | 2.4 | 2 | 8,334.76 | 20.22 | 162.06 | 29 | — |
| scale_60_pods | 0 | 5.22 | 1 | 11,496.85 | 59.55 | 1,802.51 | 35 | — |
| self_heal_5_pods | 0 | 1.59 | 2 | 3,138.39 | 61.93 | 1,802.51 | 8 | 5 |

#### LLM Serving Routing Policies (400 reqs)
| Case | load_skew_ratio | mean_itl_ms | mean_ttft_ms | p99_itl_ms | p99_ttft_ms | prefix_hit_pct |
| --- | --- | --- | --- | --- | --- | --- |
| round_robin | 1 | 12.81 | 59.06 | 55 | 566.71 | 83 |
| least_loaded | 1.41 | 11.48 | 47.71 | 37.08 | 294.5 | 83 |
| prefix_aware | 1.31 | 13.41 | 56.96 | 46.59 | 311.41 | 84.75 |
| pd_disaggregated | 1.1 | 10.83 | 65.89 | 15 | 256.36 | 86 |

### linux — Linux kernel-lens 微基准与调度分位
> 套件 `kernel-lens` · 更新 `2026-12-19 21:40 UTC+8` · 提交 `4ea118c0` · 完整分析：[linux/RESULTS.md](linux/RESULTS.md)

- **测试目标**：通过 Rust kernel-lens 标定宿主机的单核整数 ALU、顺序内存拷贝、跨线程管道调度往返延迟（含 P50/P95/P99）及本机 TCP 回环带宽。
- **核心结论**：建立本机底层硬件参考尺：ALU 413.37 M iters/s、内存拷贝 6.70 GiB/s、管道调度往返 P50 9.35 µs / P99 12.25 µs、TCP 回环 4.17 GiB/s。
- **口径说明**：Unpinned CPU/NUMA on shared Linux host; scheduler includes channel sync + wakeup tail latency (p50/p95/p99).；No raw block access, privilege escalation, or external network traffic.

#### kernel-lens Release Benchmarks (3-round median)
| Case | m_iters_per_s | copy_gib_s | rtt_mean_us | rtt_p50_us | rtt_p95_us | rtt_p99_us | tcp_gib_s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| cpu | 413.37 | — | — | — | — | — | — |
| memory | — | 6.695 | — | — | — | — | — |
| scheduler | — | — | 9.572 | 9.353 | 9.667 | 12.25 | — |
| tcp-loopback | — | — | — | — | — | — | 4.174 |

### runtime — 无锁 Chase-Lev Work-Stealing 线程池
> 套件 `pool-scaling` · 提交 `13ffbdd4` · 完整分析：[runtime/pool/RESULTS.md](runtime/pool/RESULTS.md)

- **测试目标**：在 1–16 线程非均衡 fork-join（32,000 子任务）负载下，对比全局锁队列、互斥窃取队列与无锁 Chase-Lev 双端队列的吞吐、窃取数与 CAS 冲突。
- **核心结论**：16 线程下 chase_lev_lf 达 4,362.6 kops/s（7.34 ms），领先 global_queue 5.98x、领先 mutex_ws 1.52x，并通过 ThreadSanitizer 零竞态验证。
- **口径说明**：Steady-state pools outside timed loop; internal worker submission hits thread_local deque.

#### Fork-Join Scaling (threads=1)
| Case | median_ms | ns_per_task | kops_s | local_pops | successful_steals | steal_attempts | failed_cas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| global_queue | 9.35 | 292.2 | 3,422 | 0 | 0 | 0 | 0 |
| mutex_ws | 8.87 | 277.3 | 3,606.60 | 160,040 | 0 | 0 | 0 |
| chase_lev_lf | 11.17 | 349 | 2,865.40 | 160,040 | 0 | 0 | 0 |

#### Fork-Join Scaling (threads=2)
| Case | median_ms | ns_per_task | kops_s | local_pops | successful_steals | steal_attempts | failed_cas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| global_queue | 26.04 | 813.4 | 1,229.40 | 0 | 0 | 0 | 0 |
| mutex_ws | 7.32 | 228.7 | 4,372.20 | 151,635 | 8,405 | 8,507 | 0 |
| chase_lev_lf | 8.5 | 265.7 | 3,763.80 | 159,504 | 536 | 620 | 0 |

#### Fork-Join Scaling (threads=4)
| Case | median_ms | ns_per_task | kops_s | local_pops | successful_steals | steal_attempts | failed_cas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| global_queue | 26.28 | 821.2 | 1,217.80 | 0 | 0 | 0 | 0 |
| mutex_ws | 6.16 | 192.3 | 5,199.50 | 158,254 | 1,786 | 3,170 | 0 |
| chase_lev_lf | 8.81 | 275.2 | 3,633.40 | 137,925 | 22,115 | 49,192 | 1,855 |

#### Fork-Join Scaling (threads=8)
| Case | median_ms | ns_per_task | kops_s | local_pops | successful_steals | steal_attempts | failed_cas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| global_queue | 39.37 | 1,229.90 | 813.1 | 0 | 0 | 0 | 0 |
| mutex_ws | 6.77 | 211.4 | 4,730.50 | 152,563 | 7,477 | 23,240 | 0 |
| chase_lev_lf | 8.35 | 260.9 | 3,832.30 | 119,711 | 40,329 | 140,034 | 3,707 |

#### Fork-Join Scaling (threads=16)
| Case | median_ms | ns_per_task | kops_s | local_pops | successful_steals | steal_attempts | failed_cas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| global_queue | 43.88 | 1,370.80 | 729.5 | 0 | 0 | 0 | 0 |
| mutex_ws | 11.17 | 348.9 | 2,865.90 | 52,234 | 107,806 | 223,702 | 0 |
| chase_lev_lf | 7.34 | 229.2 | 4,362.60 | 37,607 | 122,433 | 278,650 | 8,888 |

## 三、查询优化、增量计算与编译器

覆盖 Volcano/Cascades 代价优化器搜索与剪枝、Rust DBSP 增量视图维护与双线性增量 Join，以及自举 C 解释器的多层解释开销标定。

### interpreter — 自举 C 解释器三层套娃扩展性
> 套件 `self-hosting` · 更新 `2026-12-19 21:40 UTC+8` · 提交 `4ea118c0` · 完整分析：[interpreter/RESULTS.md](interpreter/RESULTS.md)

- **测试目标**：以 fibonacci(0..10) 为校验程序，测量原生编译 xc（Layer 1）、自举解释 xc.c（Layer 2）与双层自举解释（Layer 3）的耗时与放大倍率。
- **核心结论**：修复 xc.c 硬编码调试开关与块注释词法后，三层真自举全部输出 fibonacci(10) = 89，开销梯度 0.90 ms → 5.21 ms（5.79x）→ 334.34 ms（371.49x）。
- **口径说明**：Layer 1 runs hello.c directly on native-compiled xc.；Layer 2 runs xc.c on native xc to interpret hello.c.；Layer 3 runs xc.c inside xc.c inside native xc to interpret hello.c.

#### Self-Hosting Bootstrap Layers
| Case | wall_ms | verified_fib10 | slowdown_vs_layer1 |
| --- | --- | --- | --- |
| layer1_direct | 0.9 | true | 1 |
| layer2_self_host | 5.21 | true | 5.79 |
| layer3_double_self_host | 334.34 | true | 371.49 |

### ivm — Rust DBSP 增量时间序列与 Spine Join
> 套件 `quick` · 提交 `14f88a56` · 完整分析：[ivm/rust/RESULTS.md](ivm/rust/RESULTS.md)

- **测试目标**：在 N=1k–50k 时间序列与 N=500–3000 双表连接上，对比每次小批次变更（|δ|=16）增量维护与全量重算的延迟和加速比。
- **核心结论**：TimeSeries::apply_batch 消除 O(N) 克隆后，N=50k 增量查询仅 1.73 µs（177.0x 加速）；二项堆 Spine + 双线性增量 Join 在 N=3000 达 175.9 µs（139.6x 加速）。
- **口径说明**：TimeSeries::apply_batch uses O(\|delta\| log N) staged validation instead of O(N) full ZSet cloning.；IncrementalJoin maintains binomial-heap Spine traces and computes Δ(L ⋈ R) = (ΔL ⋈ R_old) + (L_old ⋈ ΔR) + (ΔL ⋈ ΔR).

#### TimeSeries Incremental Apply & Radix Range Query vs Full Scan
| Case | inc_update_us | inc_query_us | full_query_us | query_speedup | nodes_visited |
| --- | --- | --- | --- | --- | --- |
| ts_n1000_d16 | 48.56 | 0.82 | 6.65 | 8.13 | 20 |
| ts_n10000_d16 | 53.53 | 1.36 | 41.77 | 30.66 | 26 |
| ts_n50000_d16 | 61.84 | 1.73 | 305.42 | 177.02 | 30 |

#### Spine Indexed Incremental Join vs Full ZSet Join
| Case | inc_step_us | full_join_us | speedup | spine_layers | compactions |
| --- | --- | --- | --- | --- | --- |
| join_n500_d16 | 61.92 | 944.63 | 15.26 | 6 | 36 |
| join_n1500_d16 | 104.6 | 6,738.16 | 64.42 | 6 | 36 |
| join_n3000_d16 | 175.91 | 24,554.41 | 139.58 | 6 | 36 |

### query-optimizer — Cascades vs Volcano 查询优化器
> 套件 `quick` · 更新 `2026-12-19 19:11 UTC+8` · 提交 `7603e17b` · 完整分析：[query-optimizer/RESULTS.md](query-optimizer/RESULTS.md)

- **测试目标**：在 13 组连接拓扑（链式、星型、过滤下推、DP 精确对照）上比较自底向上 Volcano 与带 Group-ID Memo 去重及下界分支定界剪枝的 Cascades 优化器。
- **核心结论**：Cascades 总编译耗时 118.6–124.8 ms，较 Volcano 提速 2.49–2.55x（222 次下界剪枝 + 167 次 Memo 去重命中），star-schema 代价下降 40.9% 且 13/13 最优性一致。
- **口径说明**：Cascades uses Group-ID structural Memo deduplication, non-destructive child-group logical bindings, and admissible lower-bound branch-and-bound pruning.；On star-schema, Cascades pushes both dimension filters down through child groups, finding a lower-cost plan (106,946 rows) than Volcano (109,666 rows).

#### Named Example Queries
| Case | volcano_compile_ms | cascades_compile_ms | cascades_nopruning_ms | cascades_speedup_vs_volcano | volcano_rel_sets | memo_groups | memo_expressions | memo_dedup_hits | volcano_rule_firings | cascades_rule_firings | lower_bound_prunings | physical_prunings | pruned_candidates | volcano_cost_rows | best_cost_rows | best_cost_cpu | pruning_preserves_optimum | volcano_cascades_match | plan_hash |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| two-table-join | 2.105 | 2.396 | 1.311 | 0.88 | 3 | 3 | 8 | 0 | 6 | 5 | 2 | 0 | 2 | 111,000 | 111,000 | 4,600 | true | true | c3c88b62bfe3 |
| three-table-join | 21.14 | 9.202 | 11.31 | 2.3 | 8 | 9 | 37 | 11 | 27 | 28 | 17 | 0 | 17 | 81,700 | 81,700 | 10,700 | true | true | f5ef906db122 |
| join-with-filter | 7.23 | 3.175 | 3.372 | 2.28 | 6 | 6 | 18 | 1 | 14 | 12 | 4 | 0 | 4 | 74,000 | 74,000 | 7,500 | true | true | b0ff1516159f |
| aggregation | 2.362 | 1.727 | 1.705 | 1.37 | 4 | 4 | 10 | 0 | 8 | 6 | 2 | 0 | 2 | 111,100 | 111,100 | 54,600 | true | true | 2d23dc98a412 |
| star-schema | 137.68 | 47.17 | 61.59 | 2.92 | 15 | 22 | 120 | 86 | 62 | 98 | 78 | 0 | 78 | 109,666.50 | 106,946.50 | 42,324.25 | true | false | 06edd28d280c |
| four-table-chain | 37.66 | 11.48 | 16.43 | 3.28 | 9 | 10 | 36 | 21 | 38 | 26 | 32 | 0 | 32 | 101,121,100 | 101,121,100 | 351,460 | true | true | 2d7e4c160daf |
| five-table-star | 12.39 | 4.543 | 5.406 | 2.73 | 9 | 9 | 22 | 0 | 27 | 13 | 4 | 0 | 4 | 1,014,160 | 1,014,160 | 1,156,360 | true | true | 0830daf50076 |

#### Chain Join Scaling (N=2..4)
| Case | volcano_compile_ms | cascades_compile_ms | cascades_nopruning_ms | cascades_speedup_vs_volcano | volcano_rel_sets | memo_groups | memo_expressions | memo_dedup_hits | volcano_rule_firings | cascades_rule_firings | lower_bound_prunings | physical_prunings | pruned_candidates | volcano_cost_rows | best_cost_rows | best_cost_cpu | pruning_preserves_optimum | volcano_cascades_match | plan_hash | dp_compile_ms | dp_cost_rows |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| chain_n2 | 1.499 | 1.099 | 1.226 | 1.36 | 3 | 3 | 8 | 0 | 6 | 5 | 2 | 0 | 2 | 511,000 | 511,000 | 4,600 | true | true | 59f3587e7810 | 0.164 | 511,000 |
| chain_n3 | 12.48 | 4.399 | 5.272 | 2.84 | 6 | 6 | 21 | 3 | 22 | 15 | 9 | 0 | 9 | 500,211,000 | 500,211,000 | 94,600 | true | true | 49506cb0a2f6 | 0.739 | 500,211,000 |
| chain_n4 | 37.59 | 12.64 | 16.52 | 2.97 | 9 | 10 | 42 | 21 | 38 | 32 | 26 | 0 | 26 | 25,005,612,000 | 25,005,612,000 | 1,795,200 | true | true | 67659b7ee65d | 3.27 | 25,005,612,000 |

#### Star Join Scaling (N=2..4)
| Case | volcano_compile_ms | cascades_compile_ms | cascades_nopruning_ms | cascades_speedup_vs_volcano | volcano_rel_sets | memo_groups | memo_expressions | memo_dedup_hits | volcano_rule_firings | cascades_rule_firings | lower_bound_prunings | physical_prunings | pruned_candidates | volcano_cost_rows | best_cost_rows | best_cost_cpu | pruning_preserves_optimum | volcano_cascades_match | plan_hash | dp_compile_ms | dp_cost_rows |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| star_n2 | 1.498 | 1.092 | 1.223 | 1.37 | 3 | 3 | 8 | 0 | 6 | 5 | 2 | 0 | 2 | 360,400 | 360,400 | 80,240 | true | true | 1758cc6f3792 | 0.142 | 360,400 |
| star_n3 | 4.615 | 5.635 | 5.174 | 0.82 | 5 | 6 | 20 | 3 | 13 | 14 | 10 | 0 | 10 | 873,200 | 873,200 | 128,720 | true | true | f2a73593f688 | 0.699 | 873,200 |
| star_n4 | 23.96 | 14.03 | 19.39 | 1.71 | 8 | 11 | 46 | 21 | 29 | 35 | 34 | 0 | 34 | 5,790,000 | 5,790,000 | 283,280 | true | true | 8b06a6153526 | 3.201 | 5,790,000 |

## 四、分布式数据与执行引擎

验证列式引擎向量化执行与 Python UDF 批大小效应（Daft），以及分布式对象存储内存压力下的自动落盘 Spill 与回读恢复机制（Ray）。

### daft — Daft 列式执行与 Python UDF 批大小
> 套件 `all-timing` · 更新 `2026-12-19 21:46 UTC+8` · 提交 `4ea118c0` · 完整分析：[daft/RESULTS.md](daft/RESULTS.md)

- **测试目标**：在隔离 rootfs（4 核 `RAYON_NUM_THREADS=4`、10 万行 Parquet）中对比 Rust builtin 表达式、行级/批级 Python UDF、批大小（64/1024/16384）及有状态 UDF。
- **核心结论**：行级 UDF 慢于 builtin 39.1x；批大小升至 16384 后耗时从 1,202 ms 骤降至 14.84 ms（6.74M rows/s，接近 builtin 13.65 ms）；有状态线程 UDF 较无状态快 10.06x。
- **口径说明**：Daft native execution experiments comparing builtin expressions, row/batch Python UDFs, and filter pushdown.；Timing mode disables JSONL event instrumentation for cleaner latency measurements.

#### Case: batch
| Case | status | repeats | query_ms | min_ms | max_ms | rows_per_sec | peak_pss_mib |
| --- | --- | --- | --- | --- | --- | --- | --- |
| batch-1024 | passed | 2 | 100.12 | 96.43 | 100.12 | 998,793.30 | 119.3 |
| batch-16384 | passed | 2 | 14.84 | 14.57 | 14.84 | 6,739,743.50 | 108.93 |
| batch-64 | passed | 2 | 1,202.61 | 1,192.46 | 1,202.61 | 83,152.30 | 124.13 |

#### Case: compute
| Case | status | repeats | query_ms | min_ms | max_ms | rows_per_sec | peak_pss_mib |
| --- | --- | --- | --- | --- | --- | --- | --- |
| batch | passed | 2 | 102.93 | 94.09 | 102.93 | 971,559.30 | 119.31 |
| builtin | passed | 2 | 13.65 | 12.04 | 13.65 | 7,327,248.10 | 108.62 |
| row | passed | 2 | 533.77 | 484.84 | 533.77 | 187,347.70 | 116.65 |

#### Case: errors
| Case | status | repeats | peak_pss_mib |
| --- | --- | --- | --- |
| intentional-udf-error | passed | 2 | 108.96 |

#### Case: plan
| Case | status | repeats | query_ms | min_ms | max_ms | rows_per_sec | peak_pss_mib |
| --- | --- | --- | --- | --- | --- | --- | --- |
| filter-first | passed | 2 | 444.6 | 24.37 | 444.6 | 224,921.70 | 115.95 |
| udf-first | passed | 2 | 23.8 | 23.35 | 23.8 | 4,202,413.70 | 109.31 |

#### Case: state
| Case | status | repeats | query_ms | min_ms | max_ms | rows_per_sec | peak_pss_mib |
| --- | --- | --- | --- | --- | --- | --- | --- |
| stateful-process | passed | 2 | 969.68 | 877.31 | 969.68 | 103,126.70 | 317.82 |
| stateful-thread | passed | 2 | 139.75 | 135.24 | 139.75 | 715,581.80 | 119.84 |
| stateless-thread | passed | 2 | 1,406.07 | 1,399.22 | 1,406.07 | 71,120 | 119.21 |

### raylab — Ray Plasma 内存压力与对象落盘 Spill
> 套件 `exp-12` · 更新 `2026-12-19 21:45 UTC+8` · 提交 `4ea118c0` · 完整分析：[raylab/RESULTS.md](raylab/RESULTS.md)

- **测试目标**：在 80 MiB Plasma 对象存储上限下生成 16×8 MiB（128 MiB）不可变数组，观测 Ray 自动落盘 spill、回读校验与引用释放回收全链路。
- **核心结论**：Plasma 稳态控制在 64.0 MiB（80% 水位），实测落盘 88.0 MiB（4 个融合文件），16/16 回读校验通过且吞吐 175.25 MiB/s，释放引用后内存回落至 8.0 MiB。
- **口径说明**：Single-node Ray mechanism experiments with bounded CPUs and Plasma store memory.；Exported from raylab suite artifacts into bench-report-v1.1 for longitudinal tracking.

#### Ray Experiments Execution
| Case | elapsed_s | status | spilled_summary_mib | spill_disk_mib | restore_ms | restore_throughput_mib_s | restored_summary_mib | produce_ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12_object_spilling | 17.8 | PASS | 88 | 88 | 730.39 | 175.25 | 88 | 1,319.14 |

#### Object Spilling Telemetry (Exp 12)
| Case | object_store_mib | num_objects | payload_mib_each | total_payload_mib | produce_ms | plasma_used_after_produce_mib | spilled_summary_mib | spill_disk_mib | spill_files_after_produce | verified_objects | restore_ms | restore_throughput_mib_s | restored_summary_mib | plasma_after_release_mib |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 12_object_spilling | 80 | 16 | 8 | 128 | 1,319.14 | 64 | 88 | 88 | 4 | 16 | 730.39 | 175.25 | 88 | 8 |
