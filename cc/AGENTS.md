# cc — C++ Active Triad & Archive Guidelines

Canonical rules: [RULES.md](../RULES.md) and root [AGENTS.md](../AGENTS.md).
New engineering work defaults to Python / Rust / Go / TypeScript; `cc/` retains
an **Active Triad** for low-level systems study, algorithm practice, and
microbenchmarks, while freezing older directories as Tier 4 archives.

## Directory Boundaries

| Subtree | Status | Purpose | Entrypoint |
| --- | --- | --- | --- |
| `cclab/` | Active (Tier 2) | Portable C++20 data structures, concurrency, coroutines, COW | `bash cc/cclab/build.sh RELEASE` |
| `algo/` | Active (Tier 2) | Algorithms, OI notes, LeetCode/LCR with DB-engine analogies | `make -C cc/algo smoke` |
| `ccbench/` | Active (Tier 2) | Google Benchmark microbenchmarks (cache, pointer, memory, CPU) | `make -C cc/ccbench doctor` |
| `srlab/`, `projects/`, `extentions/`, `tools/` | Archive (Tier 4) | Historical scaffolds, Python C-API, GDB/DuckDB scripts | Do not pull into default builds |

## Non-Negotiable Invariants

- **Single root style config**: obey root `.clang-format` (Google C++ Style, 4-space
  indent, 100 columns) and `.clang-tidy`. Never add nested `.clang-format` files.
- **Compiler compatibility**: default to C++20 (`-std=c++20`, auto-falling back to
  `-std=c++2a` on GCC 9) or C++17 when explicitly required.
- **Pinned submodules**: `cc/thirdparty/` keeps exactly two gitlinks (`googletest`,
  `benchmark`) declared in `.gitmodules`. Do not add undeclared thirdparty trees.
- **Clean runtime artifacts**: keep compiled binaries (`algo/bin/`, `cclab/build*/`,
  `ccbench/.local/`) untracked; never commit build outputs or JSON bench dumps.

## Common Commands

```bash
make -C cc doctor            # Check compiler, CMake/Ninja, clang-format, submodules
make -C cc algo-smoke        # Build & run representative cc/algo self-tests
make -C cc ccbench-doctor    # Check ccbench toolchain & Google Benchmark readiness
```
