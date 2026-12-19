# cc/algo — Agent Guidelines

Canonical rules: [RULES.md](../../RULES.md), [AGENTS.md](../../AGENTS.md), and [cc/AGENTS.md](../AGENTS.md).

## Scope & Layout

Tier 2 active C++ algorithm, OI-Wiki, and interview-practice suite:
- `src/algo/algo_*.cc` — Core algorithms & data structures (with DB-engine analogies)
- `src/oi/oi_*.cc` — OI-Wiki notes & traced self-testing demos (e.g. rollback DSU, prefix sum)
- `src/leetcode/leetcode_*.cc`, `src/lcr/lcr_*.cc`, `src/hackerrank/`, `src/dailyprogrammer/`, `src/msjd/`
- `src/include/fwd.h` — Shared competitive-programming headers and `ListNode`/`TreeNode`
- `python/test/` — Optional Python regression helpers (`pytest`)
- `bin/<MODE>/` — Compiled outputs separated by `MODE=debug|release|asan` (never committed)

## Commands

```bash
make -C cc/algo doctor                        # Compiler, resolved STD, ASan check
make -C cc/algo smoke                         # Build & run representative self-tests
make -C cc/algo MODE=asan test-oi             # Run OI suite under ASan + UBSan
make -C cc/algo MODE=asan test-algo           # Run core DS suite under ASan + UBSan
make -C cc/algo run_leetcode_1102             # Build & run one problem
make -C cc/algo new TYPE=algo NAME=treap      # Scaffold a new file safely
```

## Core Data Structures & DB-Engine Analogies

Each `src/algo/algo_<name>.cc` carries self-tests in `main()` and notes its database-engine counterpart:

| File | Data Structure | DB Engine Analogy |
| --- | --- | --- |
| `algo_dsu.cc` | Disjoint Set Union | Predicate equivalence classes, join graph |
| `algo_fenwick.cc` | Fenwick Tree (BIT) | Prefix aggregation, incremental view maintenance |
| `algo_sparse_table.cc` | Sparse Table (RMQ) | Static block-level min/max index |
| `algo_monotonic_queue.cc` | Monotonic Queue / Stack | Sliding window aggregate, next boundary |
| `algo_skiplist.cc` | SkipList | MemTable (RocksDB / LevelDB) |
| `algo_segment_tree.cc` | Segment Tree | Range aggregation |
| `algo_segment_tree_beats.cc` | Segment Tree Beats | Running max / TopN bound tightening |
| `algo_segment_tree_merge_split.cc` | Merge-Split Segment Tree | Rowset / partition merge, compaction |
| `algo_persistent_segment_tree.cc` | Persistent Segment Tree | MVCC snapshot, as-of join, flashback |
| `algo_li_chao_tree.cc` | Li Chao Tree | Piecewise-linear cost model |
| `algo_kd_tree.cc` | K-D Tree | Spatial index, partition pruning |
| `algo_block_decompose.cc` | Square-Root Decomposition | Zone maps, block skipping |

## Style & Invariants

- Follow root `.clang-format` (Google C++ Style). Keep `Solution` LeetCode entry method
  names in judge-required `camelCase`; own helpers use `CamelCase`, locals `snake_case`,
  member fields `trailing_underscore_`, constants `kCamelCase`.
- Put file-local helpers in an unnamed `namespace { ... }`. Do not add `using namespace std;`
  to new headers or files (`fwd.h` already includes it for problem files).
- Every standalone `.cc` file MUST define `main()` with explicit assertions (`assert` / PASS-FAIL
  output) and document Time/Space complexity in the header comment.
- Do not commit compiled binaries under `bin/`. Prefer `MODE=asan` when adding pointer-heavy
  data structures (trees, skiplists, lock-free queues).
