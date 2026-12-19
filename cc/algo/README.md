# Algorithm Implementations (`cc/algo`)

Active C++ collection of core data structures (with database-engine analogies),
OI-Wiki study notes, LeetCode, LCR, and interview problems.

## Quick Start

```bash
make -C cc/algo doctor                        # Check compiler, C++ std (c++20/c++2a), ASan
make -C cc/algo smoke                         # Compile & run representative self-tests
make -C cc/algo MODE=asan test-oi             # Run OI-Wiki suite under ASan + UBSan
make -C cc/algo MODE=asan test-algo           # Run core DS suite under ASan + UBSan
make -C cc/algo new TYPE=algo NAME=treap      # Scaffold a new self-testing file
```

## Build Modes & Targets

`Makefile` auto-detects `-std=c++20` (falling back to `-std=c++2a` on GCC 9) and separates
outputs under `bin/<MODE>/` (`MODE=debug` default, `release`, `asan`):

```bash
make leetcode_1102                # Build into bin/debug/leetcode_1102
make run_leetcode_1102            # Build and execute
MODE=release make run_algo_dsu    # Build with -O2 and run
MODE=asan make run_oi_prefix_sum  # Build with ASan+UBSan and run
make algo_all                     # Build all src/algo/algo_*.cc targets
make clean                        # Remove bin/
```

## Structure

- `src/algo/` — Core data structures & algorithms (`algo_dsu.cc`, `algo_fenwick.cc`,
  `algo_sparse_table.cc`, `algo_skiplist.cc`, `algo_segment_tree*.cc`, `algo_cache.cc`,
  `algo_lock_free_queue.cc`, `algo_join_hash_map.cc`, `algo_aggregate.cc`, ...)
- `src/oi/` — OI-Wiki study notes and traced demos (`oi_prefix_sum.cc`, `oi_ternary_search.cc`,
  `oi_tree_difference.cc`, `oi_segment_tree_rollback_dsu.cc`); see [src/oi/README.md](src/oi/README.md)
- `src/leetcode/` — LeetCode solutions (`leetcode_<id>.cc`)
- `src/lcr/` — LCR solutions (`lcr_<id>.cc`)
- `src/hackerrank/`, `src/dailyprogrammer/`, `src/msjd/` — Additional practice sets
- `src/include/fwd.h` — Shared competitive-programming headers and node definitions
- `python/test/` — Optional Python regression helpers (`cd python && pytest`)
- `bin/` — Compiled outputs (gitignored)

See [AGENTS.md](AGENTS.md) for the data-structure-to-DB-engine analogy table and coding conventions.
