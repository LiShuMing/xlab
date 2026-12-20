# TinyKV 实验结果与分析（MemTable + LSM Phase 2）

本文记录 `labs/tinykv` 在当前宿主机上的 Phase 1（Arena / SkipList / MemTable）与 Phase 2（CRC32C WAL / SSTable + 10-bit Bloom Filter / Compaction / Crash Recovery `LsmStore`）实测基准与正确性验证结果。构建与 API 说明见 [README.md](README.md)。

## 1. 运行环境与基线

| 项 | 值 |
| --- | --- |
| 宿主机 | Linux 4.19 x86_64 · Intel Xeon Platinum 8163 (48C/96T, AVX2 + AVX-512) |
| 编译器 | GCC 9.2.1（`-std=c++17 -O3 -Wall -Wextra -pthread` 零依赖基准；CMake `-std=c++20` 单测与消毒器） |
| 基准命令 | `make -C labs/tinykv bench-cli`（`N=20000` MemTable，`lsm_N=4000` LSM Phase 2，7 轮中位数） |
| 契约产物 | `.local/runs/20261220-191521-338966-564ff3a9/bench-report.json`（`bench-report-v1.1` 校验通过） |

## 2. Phase 1：MemTable 基准（N = 20,000，32 B value，114.4 B/entry）

| 基准项 | Median (ns/op) | P95 (ns/op) | 吞吐 (Mops/s) | 波动 (spread) | 说明 |
| --- | ---: | ---: | ---: | ---: | --- |
| `memtable_seq_put` | **391.87** | 395.66 | 2.552 | 8.9% | 顺序写入（Arena 4 KiB 块分配） |
| `memtable_rand_put` | 717.43 | 726.83 | 1.394 | 3.2% | 随机写入（对比 `std::map` 442.64 ns/op） |
| `std_map_rand_put` | 442.64 | 443.41 | 2.259 | 1.8% | 红黑树随机插入基线 |
| `memtable_rand_get` | 627.47 | 652.84 | 1.594 | 5.2% | 随机点查（`shared_mutex` 读锁 + SkipList） |
| `memtable_iter_scan` | **32.01** | 32.15 | **31.244** | 2.3% | 有序遍历 `SeekToFirst()` + `Next()` 全扫 |
| `std_map_rand_get` | 333.03 | 334.22 | 3.003 | 2.8% | 红黑树随机点查基线 |
| `std_umap_rand_get` | 92.49 | 106.05 | 10.812 | 18.3% | 无序哈希表点查基线 |
| `memtable_4t_90r10w` | 964.18 | 1187.36 | 1.037 | 32.9% | 4 线程 90% 读 / 10% 写混合竞争 |

## 3. Phase 2：LSM-Tree 端到端基准（N = 4,000，4 KiB 块，10-bit/key Bloom）

配置：`memtable_budget_bytes = 64 KiB`（自动触发多次 L0 Flush）、`sst_block_size = 4096 B`、`bloom_bits_per_key = 10`、`l0_compaction_trigger = 4`、`sync_wal = false`、`sync_sst = false`（聚焦引擎数据结构、编码与页缓存路径，不含磁盘 `fsync` 硬件延迟）。

| 基准项 | Median (ns/op) | P95 (ns/op) | 吞吐 (Mops/s) | 波动 (spread) | 机制解读 |
| --- | ---: | ---: | ---: | ---: | --- |
| `lsm_put_nosync` | 4,785.73 | 4,824.90 | 0.209 | 3.3% | CRC32C WAL 追加 + MemTable + 自动 Flush + 自动 L0 Compaction |
| `lsm_get_hit_sst` | 28,451.59 | 29,080.05 | 0.035 | 3.2% | 稀疏索引二分 + 4 KiB 数据块读取 + 逐块 CRC32C 校验 + 块内扫描（无 Block Cache） |
| `lsm_get_miss_bloom` | **115.58** | 116.49 | **8.652** | 3.8% | 10-bit/key Bloom Filter 拦截 **99.17%** 负向查询，较 SSTable 读块快 **246x** |
| `lsm_wal_recovery` | **674.37** | 683.18 | **1.483** | 6.2% | 重开库重放 2,000 条未落盘 WAL 记录（Castagnoli CRC32C 校验 + MemTable 重建） |

关键机制观察：

1. **Bloom Filter 实测误报率与理论值吻合**：10-bit/key（`k = 7` 双哈希探针）理论误报率约为 $0.82\%$（拒绝率 $99.18\%$），本机 4,000 次负向点查实测拒绝率 **`99.17%`**，将每次无效 SSTable 查找从 `28.45 µs` 压缩到 **`115.6 ns`（246x 加速）**。
2. **未缓存数据块读取成为点查命中瓶颈**：当前 `SstReader::Get` 每次命中都会从文件读取 4 KiB 数据块并完整计算软件表驱动 CRC32C（不含 Block Cache）；后续可接入 `labs/cache` 的 SIEVE / S3-FIFO 作为 Block Cache 并将块内查找升级为重启点前缀压缩二分。
3. **写路径与崩溃恢复开销清晰可量化**：无 `fsync` 条件下，包含自动 Flush 与 Compaction 均摊的端到端写入约 `4.79 µs/op`（`~209 kops/s`）；崩溃重开时的 WAL 全量 CRC32C 校验与 MemTable 重放速率约 `1.48M records/s`（`674 ns/record`）。

## 4. 正确性与消毒器验证

| 验证项 | 结果 | 覆盖内容 |
| --- | --- | --- |
| 独立公开头文件检查 (`tools/check_headers.py`) | `passed` | 全部 11 个公开 `.hpp` 头文件 + 合并编译单元（`-std=c++2a -Wall -Wextra -Wpedantic -Werror`） |
| Release CTest (`make test`) | `passed` (2/2) | `tinykv_memtable_test` + `tinykv_lsm_test`（5 套件：CRC32C 标准测试向量 `"123456789" == 0xE3069283`、WAL 损坏/截断尾、SSTable Bloom 拒绝/位翻转损坏、1,500 步随机 Put/Delete/Get/Reopen/Flush/Compact `std::map` 差分对拍、撕裂 WAL 尾严格报错与恢复截断自愈） |
| Debug + ASan + UBSan + LSan (`make test-san`) | `passed` (2/2) | `ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1` 0 泄漏 / 0 UB |

## 5. 证据边界

- `lsm_put_nosync` 关闭了 `sync_wal`/`sync_sst` 以隔离引擎开销与宿主文件系统 `fsync` 波动；启用 `sync_wal=true`（每条写调用 `fsync`）在测试中已覆盖，吞吐将受磁盘/内核刷盘延迟主导。
- 当前 Phase 2 为单层 L0 自动全量 Compaction（无分层 L1..Ln、无 Block Cache、无 Snapshot/MVCC 与并发写队列）。
