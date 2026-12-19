# ccbench — Agent Guidelines

Canonical rules: [RULES.md](../../RULES.md), [AGENTS.md](../../AGENTS.md), and [cc/AGENTS.md](../AGENTS.md).

## Ownership & Scope

- **Tier 2 active C++ microbenchmark suite** (`cc/ccbench/`).
- Only depends on `benchmark::benchmark` (via `cc/thirdparty/benchmark` or `find_package(benchmark)`)
  and `Threads::Threads`. Do **not** re-introduce unused legacy dependencies (`glog`, `gflags`, `gtest`).

## Invariants

- Every benchmark lives at `bench/bench_<topic>.cpp` and defines its own `BENCHMARK_MAIN()`
  or `int main(...)`; CMake auto-discovers targets by filename stem.
- Use `benchmark::DoNotOptimize(...)` and `benchmark::ClobberMemory()` to prevent dead-code elimination.
- Keep all build outputs and JSON results strictly under `.local/` (never commit binaries or `.json` dumps).
- Always run microbenchmarks in `MODE=Release`; use `MODE=ASAN` only for correctness/sanitizer checks.
- Report honestly if `cc/thirdparty/benchmark` is uninitialized (`make doctor` checks this explicitly).

## Commands

```bash
make -C cc/ccbench doctor
make -C cc/ccbench list
make -C cc/ccbench run NAME=bench_string [FILTER=...] [JSON=1]
make -C cc/ccbench new NAME=<topic>
```
