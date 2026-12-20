# TinyKV storage experiment

`tinykv` is a self-contained C++17/C++20 LSM-Tree storage engine lab. It ships:

- **Phase 1 (in-memory ordered core)**: `Arena` (4 KiB chunk allocator), templated
  `SkipList`, non-owning `Slice`, `Status`, `BytewiseComparator`, and synchronized
  `MemTable`.
- **Phase 2 (durable LSM-Tree engine)**:
  - **Codec & Integrity** (`tinykv/util/coding.hpp`): little-endian fixed32/64 codec,
    Castagnoli CRC32C (`0x82F63B78`, verified against RFC 3720 `"123456789" == 0xE3069283`),
    and POSIX `fsync` helpers for files and parent directories.
  - **Write-Ahead Log** (`tinykv/wal/wal.hpp`): CRC32C-framed `WalWriter` / `WalReader`
    with strict corruption rejection and opt-in truncated-tail crash recovery (automatically
    truncating torn tail bytes back to a clean frame boundary on reopen).
  - **Immutable SSTable** (`tinykv/sstable/sstable.hpp`): block-based sorted table
    (`SstBuilder` / `SstReader`) with per-block CRC32C, 10-bit/key Kirsch-Mitzenmacher
    Bloom filter, sparse index, 48-byte magic footer (`TINYKV02`), and atomic `.tmp` +
    `fsync` + `rename` publication.
  - **LSM Store** (`tinykv/db/lsm_store.hpp`): `LsmStore` combining WAL, MemTable with
    sequence-tagged tombstones, automatic MemTable flush to L0 SSTables, full bottommost
    compaction (dropping shadowed keys and tombstones), atomic `MANIFEST` persistence,
    crash recovery, and `LsmStats` observability.

Not yet implemented: multi-level (`L1..Ln`) compaction, block cache, prefix-compressed
block restart points, `MergingIterator` range scans across SSTables, snapshots/MVCC, and
transactions. Benchmark results are recorded in [RESULTS.md](RESULTS.md).

## Build, tests, and benchmarks

From `labs/tinykv/` (CMake 3.20+, C++20 compiler for CMake tests; zero-dependency C++17
compiler for `bench-cli`):

```sh
# Standalone public header compilation guard (-Wall -Wextra -Wpedantic -Werror)
python3 tools/check_headers.py

# Release build + GoogleTest suites (tinykv_memtable_test + tinykv_lsm_test)
make GTEST_DIR=<path-to-googletest> test

# Debug build + AddressSanitizer + LeakSanitizer + UBSan
make GTEST_DIR=<path-to-googletest> test-san

# Zero-dependency MemTable + LSM Phase 2 benchmark -> bench-report-v1.1 JSON
make bench-cli
```

GoogleTest can be installed instead of fetched, or supplied offline via
`-DVELA_GTEST_SOURCE_DIR=<path>` (or `GTEST_DIR=<path>`).

## API

### Phase 1: In-memory MemTable

```cpp
#include "tinykv/memtable/memtable.hpp"
tinykv::MemTable table;
table.Put("key", "value");
std::string value;
bool found = table.Get("key", &value);
```

Empty keys/values are supported. Input `Slice` memory is copied by `Put`. Point
operations, `Size`, and `ApproximateMemoryUsage` are synchronized. `NewIterator` returns
a borrowed iterator requiring external mutation exclusion for its lifetime.

### Phase 2: Durable LSM Store

```cpp
#include "tinykv/db/lsm_store.hpp"

tinykv::LsmOptions opts;
opts.memtable_budget_bytes = 64 * 1024;
opts.bloom_bits_per_key = 10;
opts.l0_compaction_trigger = 4;
opts.allow_truncated_wal_tail = true;

std::unique_ptr<tinykv::LsmStore> db;
auto st = tinykv::LsmStore::Open(".local/demo_db", opts, &db);
st = db->Put("k1", "v1");
std::string value;
st = db->Get("k1", &value);
st = db->Delete("k1");
st = db->Flush();
st = db->Compact();
```

`LsmStore` serializes mutations and point reads with an internal mutex, tags every
MemTable entry with `[type:u8][seq:u64]`, searches MemTable followed by newest-to-oldest
SSTables (short-circuiting negative lookups via each SSTable's Bloom filter), and heals
torn WAL tails during recovery when `allow_truncated_wal_tail = true`.

See [root provenance](https://github.com/LiShuMing/vela/blob/8209b73480508977911c5463d080b3cf825e323e/DEPENDENCIES.md); no license has been assigned.

Imported from Vela revision `8209b73480508977911c5463d080b3cf825e323e` (original directory `storage`) and extended in `xlab` with LSM Phase 2.
