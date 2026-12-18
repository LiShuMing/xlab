# TinyKV storage experiment

`tinykv` is a C++20 in-memory ordered key/value store. It currently implements an
Arena, templated SkipList, non-owning Slice, and a MemTable with synchronized point
operations. It does not implement an LSM tree, WAL, SSTables, persistence, recovery,
or transactions. Design/backlog documents describe future work, not shipped APIs.

## Build and tests

From the xlab root (CMake 3.20+ and a C++20 compiler):

```sh
cmake -S labs/tinykv -B build-storage -DVELA_FETCH_DEPENDENCIES=ON
cmake --build build-storage --parallel
ctest --test-dir build-storage --output-on-failure --no-tests=error
```

GoogleTest can be installed instead of fetched, or supplied offline via
`-DVELA_GTEST_SOURCE_DIR=<path>`. Enable AddressSanitizer + UBSan with
`-DTINYKV_SANITIZE=ON` (or `make test-san`). Optional microbenchmark:
`-DVELA_BUILD_BENCHMARKS=ON`, then run `build-storage/tinykv_memtable_bench`.
No performance claims are implied by the presence of a benchmark.

## API

```cpp
#include "tinykv/memtable/memtable.hpp"
tinykv::MemTable table;
table.Put("key", "value");
std::string value;
bool found = table.Get("key", &value);
```

Empty keys/values are supported. Input Slice memory is copied by Put. Slice with
nonzero length requires a valid readable buffer. Delete returns arena-allocation
delta, not number of deleted rows; Contains/Get indicate presence. Arena memory
is retained until table destruction. A SkipList destroys all constructed node
members, including unlinked nodes, before its external Arena must be destroyed.

Point operations, Size, and ApproximateMemoryUsage are synchronized. NewIterator
returns a borrowed iterator, not a snapshot or lock-owning guard. The caller must
exclude mutation for the iterator's entire lifetime and keep the table alive.
Direct Arena/SkipList operations require external synchronization. Empty iterators
and movement before the first row never expose the private sentinel.

The previous conflicting non-template `Comparator` and placeholder SSTable
separator methods were removed; `BytewiseComparator` now derives from
`Comparator<Slice>`. Namespaces and the implemented MemTable API are preserved.

See [root provenance](https://github.com/LiShuMing/vela/blob/8209b73480508977911c5463d080b3cf825e323e/DEPENDENCIES.md); no license has been assigned.

Imported from Vela revision `8209b73480508977911c5463d080b3cf825e323e` (original directory `storage`).
