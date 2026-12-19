# C++ Active Triad & Reference Collection

New engineering modules in `xlab` default to Python, Rust, Go, and TypeScript.
`cc/` maintains an **Active Triad** for low-level systems study, algorithm practice,
and microbenchmarking, alongside clearly bounded Tier 4 historical archives.

## Active Triad (Tier 2)

| Module | Focus | Quick Start |
| --- | --- | --- |
| [cclab/](cclab/README.md) | Portable C++20 data structures, concurrency, coroutines, COW | `bash cc/cclab/build.sh RELEASE` |
| [algo/](algo/README.md) | Algorithms, OI notes, LeetCode/LCR with DB-engine analogies | `make -C cc/algo smoke` (`MODE=asan` supported) |
| [ccbench/](ccbench/README.md) | Google Benchmark microbenchmarks (cache, pointer, memory, CPU) | `make -C cc/ccbench doctor` & `make -C cc/ccbench list` |

Unified wrapper commands from `cc/` (or `make -C cc <target>`):

```bash
make -C cc doctor          # Inspect compiler, CMake/Ninja, clang-format, submodules
make -C cc algo-smoke      # Compile and run representative cc/algo self-tests
make -C cc ccbench-doctor  # Verify Google Benchmark / CMake readiness
```

Topic-level systems experiments previously under `cc/` live under `labs/`:
- [labs/interpreter/](../labs/interpreter/README.md) — Custom tree-walk, self-hosting, and LLVM JIT interpreters
- [labs/async-io/](../labs/async-io/README.md) — Linux `io_uring` wrapper and dual-backend async I/O server
- [labs/runtime/](../labs/runtime/README.md) — Reactor and work-stealing thread pool
- [labs/tinykv/](../labs/tinykv/README.md) — C++20 MemTable, Arena, and SkipList

## Tier 4 Archive (Frozen Reference)

These subdirectories remain for historical reference and are intentionally excluded from default builds:
- [srlab/](srlab/README.md) — Historical CMake scaffold
- [projects/cpython/](projects/cpython/README.md) — Python/C/C++ interop experiments
- `projects/learn-balel/` — Bazel build study
- `extentions/gdb-extension/` — GDB debugging helpers
- `tools/duckdb/` — DuckDB SQL scratch scripts

## Pinned Third-Party Submodules

`thirdparty/` pins exactly two gitlinks in `.gitmodules`:
- `cc/thirdparty/googletest` (GoogleTest v1.15.2, required by `cclab/`)
- `cc/thirdparty/benchmark` (Google Benchmark v1.9.1, required by `ccbench/`)

Initialize only what you need from the repository root:

```bash
git submodule update --init -- cc/thirdparty/googletest cc/thirdparty/benchmark
```

## Directory Structure

```text
cc/
|-- Makefile           # Unified Active Triad entrypoint
|-- AGENTS.md          # C++ module governance & boundaries
|-- cclab/             # Active: portable C++20 library & tests
|-- algo/              # Active: algorithms, OI notes, LeetCode/LCR
|-- ccbench/           # Active: Google Benchmark microbenchmarks
|-- thirdparty/        # Pinned googletest & benchmark submodules
|-- srlab/             # Tier 4 archive
|-- projects/          # Tier 4 archive (cpython, learn-balel)
|-- extentions/        # Tier 4 archive (gdb-extension)
`-- tools/             # Tier 4 archive (duckdb scripts)
```

## Requirements

- C++20 compiler (GCC 9+ with `-std=c++2a` fallback, GCC 10+, or Clang 14+)
- CMake 3.22+ (for `cclab/` and `ccbench/`; Ninja optional)
- Single root `.clang-format` and `.clang-tidy` apply across all active C++ code
