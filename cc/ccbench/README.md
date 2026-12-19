# ccbench — C++ Microbenchmark Lab

Focused hardware and C++ standard-library microbenchmarks powered by Google Benchmark
(CPU cache hierarchy, pointer chasing, memory bandwidth, allocators, and string overhead).

## Prerequisites

`ccbench` depends only on **Google Benchmark** (no `glog` or `gtest` required).
Initialize the pinned submodule from the repository root once:

```bash
git submodule update --init -- cc/thirdparty/benchmark
```

(Or install a system `benchmark` CMake package, or pass `FETCH=ON` explicitly when online.)

## Quick Start

```bash
make -C cc/ccbench doctor                         # Verify CMake, compiler, and benchmark readiness
make -C cc/ccbench list                           # List all bench/bench_*.cpp targets
make -C cc/ccbench bench_string                   # Configure (Release), build, and run one benchmark
make -C cc/ccbench run NAME=bench_pointer FILTER=Random JSON=1
make -C cc/ccbench new NAME=branch_predict        # Scaffold bench/bench_branch_predict.cpp
```

## Build Modes & Artifacts

- `MODE=Release` (default, `-O3 -DNDEBUG`), `Debug`, `RelWithDebInfo`, `ASAN`, `UBSAN`, `LSAN`.
- `USE_NATIVE=ON` enables `-march=native` for host-tuned microbenchmarking.
- All build directories (`.local/build/<MODE>/`) and JSON dumps (`JSON=1` -> `.local/results/`)
  stay under `.local/` and are ignored by Git.

## Available Benchmarks

Auto-discovered from `bench/bench_*.cpp`:
- `bench_cpu_performance` — CPU frequency & execution latency probes
- `bench_memory_allocator` — Allocator throughput comparison
- `bench_memory_cache1` / `bench_memory_cache2` — L1/L2/L3/DRAM cache latency & stride effects
- `bench_meomory_width` — STREAM-style memory bandwidth triad (historical filename preserved)
- `bench_pointer` — Sequential, random, strided, hot/cold pointer chasing
- `bench_string` — `std::string` creation and copy overhead
