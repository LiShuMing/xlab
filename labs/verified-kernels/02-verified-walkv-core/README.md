# `02-verified-walkv-core/` — TinyKV WAL 帧编解码、MVCC 与 Compaction（Rattle vs C++20）

本实验对齐本仓库的 `labs/tinykv`（CRC32C 帧格式与断电恢复）与 `lean4/Xlab/WalKv.lean`（MVCC 快照读取 `lookupAt` 与 `compact_preserves_lookup` 不变量），提供 **Rattle** 与 **C++20** 两份严格同算法、同校验和的对照实现：

- **Castagnoli CRC32C**（多项式 `0x82F63B78`，通过 RFC 3720 向量 `"123456789" == 0xE3069283` 自检）。
- **与 `tinykv/wal/wal.hpp` 完全一致的二进制帧布局**：
  `[crc32c: u32 LE][payload_len: u32 LE][type: u8 (1=Put, 2=Delete)][seq: u64 LE][klen: u32 LE][vlen: u32 LE][key][val]`。
- **断电恢复与篡改拒绝**：完整帧任意字节翻转触发 `CorruptCrc` 拒绝；尾帧残缺在 `allow_truncated_tail=true` 下准确返回最后合法帧边界 `valid_bytes`。
- **MVCC 快照与 Compaction 等价性**：验证 `lookup_at(snap)` 以及 `compact` 丢弃被覆盖历史和墓碑后，对全部键保持 `lookup(compacted, k) == lookup(raw, k)`。

## 文件结构

| 文件 | 职责 |
| --- | --- |
| [rattle/src/main.rt](rattle/src/main.rt) | Rattle 实现：CRC32C、WAL 编解码/恢复、MVCC/Compaction 自检与 4,096 帧 × 50 轮基准 |
| [cpp/walkv_bench.cc](cpp/walkv_bench.cc) | C++20 同算法对照实现（与 Rattle 校验和逐位一致） |

## 运行命令

```sh
# 1. 运行 Rattle 正确性与契约审计（免容器，直接调用 PATH 中的 rattle）
python3 labs/verified-kernels/lab.py run-examples --only tinykv-walkv

# 2. 运行 Rattle dev vs Rattle -O3 --whole-program vs C++20 -O3 绑核性能对拍并导出 bench-report-v1.1
make -C labs/verified-kernels bench-compare
```
