# Module agent guide

Follow [../../AGENTS.md](../../AGENTS.md) and [../../RULES.md](../../RULES.md).
Read [README.md](README.md) for the implemented scope, exact build commands, API
limitations, and concurrency/lifecycle invariants. Update regression tests with
every behavior change. Historical design/backlog documents are proposals; do not
treat their example APIs as implemented contracts.

## Engineering conventions (consolidated from former RULES.md)

- **C++17/C++20 style**: PascalCase types, `snake_case` locals, `trailing_` members,
  `kPascalCase` constants, `snake_case.hpp`/`.cpp` filenames, 4-space indent,
  100-column limit (match root `.clang-format`). Keep public headers and `.cpp`
  sources compatible with both `-std=c++17` (`bench-cli`) and `-std=c++20` (CMake).
- **Memory & ownership**: prefer stack allocation and `Arena` for hot-path nodes;
  avoid raw `new`/`delete` in application code; ensure `SkipList` destroys all
  constructed node members before its external `Arena` is destroyed.
- **Safety & errors**: use `explicit` single-argument constructors, `enum class`,
  `[[nodiscard]]` on status/query APIs, and `noexcept` on move operations; check
  status returns explicitly without swallowing errors. Publish SSTables and
  `MANIFEST` via `.tmp` + `fsync` + atomic `rename`.
- **Testing**: keep deterministic GoogleTest unit and differential oracle suites
  under `tests/memtable/` and `tests/lsm/`; run `tools/check_headers.py`, Release
  `make test`, and ASAN/UBSAN `make test-san` when changing memory, codec, or
  storage code.

## Backlog summary (consolidated from former TODOS.md)

- **Shipped (Phase 1)**: `Arena`, templated `SkipList`, non-owning `Slice`,
  `Status`, `BytewiseComparator`, and synchronized in-memory `MemTable`.
- **Shipped (Phase 2)**: Castagnoli CRC32C + fixed-width codec, CRC32C-framed
  `WalWriter`/`WalReader` (with strict mode & torn-tail healing), block-based
  `SstBuilder`/`SstReader` (per-block CRC32C, 10-bit/key Bloom filter, sparse
  index, atomic publish), and `LsmStore` (tombstones, auto-flush, bottommost
  compaction, atomic `MANIFEST`, crash recovery, `bench-cli` `bench-report-v1.1`).
- **Planned / unimplemented (Phase 3+)**: Block Cache (e.g. SIEVE/S3-FIFO),
  prefix-compressed restart-point data blocks, multi-level (`L1..Ln`) `VersionSet`
  compaction, cross-SST `MergingIterator` range scans, and MVCC snapshots.
