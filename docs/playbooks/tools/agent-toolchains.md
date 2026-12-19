# Agent Toolchains, Build Commands & Language Details

This companion reference holds the detailed per-language stack notes, build commands, style specifics, and testing conventions extracted from root [AGENTS.md](../../../AGENTS.md) to keep the root instruction entry point compact and avoid context truncation.

For repository-wide rules (commit identity, placement, migrated routing, style authority, and security), always follow [AGENTS.md](../../../AGENTS.md) and [RULES.md](../../../RULES.md).

## Technology Stack by Module

### C++ (`cc/`)
- **Status**: Active Triad (`cclab/`, `algo/`, `ccbench/`) for low-level study, algorithms, and microbenchmarks; older directories (`srlab/`, `projects/`, `extentions/`, `tools/`) are Tier 4 archives (C++ is not used for new engineering work).
- **Standard**: C++20 default (`cc/algo` auto-falls back to `-std=c++2a` on GCC 9; full C++20 `<ranges>`/`requires` in `cc/cclab` requires GCC 10+ or Clang 16+)
- **Build System**: CMake 3.22+ (`Ninja` auto-detected in `cc/ccbench`) and GNU Make (`cc/Makefile`, `cc/algo/Makefile`)
- **Build Types**: `Release`, `Debug`, `RelWithDebInfo`, `ASAN`, `LSAN`, `UBSAN`
- **Testing & Benchmarks**: Pinned submodules `cc/thirdparty/googletest` (`v1.15.2`) and `cc/thirdparty/benchmark` (`v1.9.1`); `cc/ccbench` has zero `glog`/`gtest` dependency.

### Rust (`rust/`)
- **Edition**: 2021
- **Build System**: Cargo workspace
- **Workspace root**: none — there is no `rust/Cargo.toml`; run Cargo inside the selected project or pass `--manifest-path`. `rlab` owns its workspace.
- **Key Projects**: `rlab` (`idioms`, `rlab`, `spill-io`, `lockfree-queue`, `thread-pool`, `bloom_filter`, `grace-hash-join`, `leetcode`), plus topic labs such as `labs/slatedb-oss/`, `labs/ivm/rust/`, `labs/linux/kernel-lens/`, `labs/mac-lens/`.
- **Key Dependencies**: tokio, parking_lot, serde, zstd, roaring
- **Third-party declarations (currently no gitlinks)**: RisingWave, Materialize, DataFusion, Timely/Differential Dataflow

### Python (`python/`)
- **Version**: 3.13.5 (managed via pyenv / uv)
- **Environment**: Virtual environments (`.venv`)
- **Testing**: pytest / unittest
- **Manifests**: none at the `python/` root; each project owns its own `requirements.txt` or `pyproject.toml`.
- **Key Packages**: numpy, pandas, duckdb, matplotlib, faiss-cpu
- **Projects**: `python/idioms/` (zero-dep modern Python 3.11+ idioms & Rosetta `expr`/`lru`), `python/projects/py-toydb`, `python/projects/strata-review`; `python/pylab/` and `python/tools/` are Tier 4 archives.
- **Incremental computation**: `labs/ivm/` — incremental view maintenance (IVM) join formulas, Stream algebra and Rust primitives, plus the separately installed SQL/Iceberg verifier in `sql-verifier/`.

### Go (`go/`)
- **Version**: 1.26.2 (per `labs/k8s-lab/go.mod`)
- **Module**: Go modules
- **Projects**: `go/golab/` — zero-dep Go 1.26 module (`go.mod`, `.golangci.yml`) with `idioms/{types,iterators,concurrency,expr,lru}` (`make test` runs `-race`) plus standalone LeetCode katas (`make leetcode_<id>`). The from-scratch mini Kubernetes control plane lives in `labs/k8s-lab/` (pure stdlib, zero dependencies): MVCC store, apiserver facade, informers, workqueue, ReplicaSet controller, kubelet simulator, `cmd/demo`.
- **Migrated Go module**: [Lyra llm-wiki](https://github.com/LiShuMing/lyra/tree/main/llm-wiki/) (formerly `liminalis/llm-wiki/`) owns the context CLI and web service.

### Java (`java/`)
- **Build Tools**: Gradle (primary), Maven
- **Projects**: `xlab-iceberg`, `xlab-itest` (interview prep)
- **Independent manifests**: modules under `java/xlab-itest/` carry their own Maven/SBT files; the root Gradle build does not cover them.

### OCaml (`ocaml/`)
- **Version**: 5.5.2, pinned in `.ocaml-version`
- **Build Tool**: Dune 3.24.2; standard library only
- **Commands**: `dune build`, `dune runtest`, `dune exec ocaml-lab`
- **Guide**: `ocaml/README.md` and `ocaml/TUTORIAL.md`

### Lean 4 (`lean4/`)
- **Version**: 4.35.0, pinned in `lean-toolchain`
- **Build Tool**: Lake; toolchain-provided Std, no Mathlib
- **Commands**: `lake build xlab-lean xlab-tests`, `lake exe xlab-tests`
- **Proof policy**: no `sorry`, `admit`, or custom axioms; warnings fail builds
- **Guide**: `lean4/README.md` and `lean4/TUTORIAL.md`

Activate isolated OCaml / Lean 4 tools with `source tools/learning-env.sh`. Their build outputs (`ocaml/_build`, `lean4/.lake`) are not source files. Haskell was owner-retired; do not restore its roots to satisfy historical links.

### Shell (`shell/`)
- **Shell**: Bash/Zsh
- **Tools**: `bin/` utilities, Docker scripts, MySQL utilities
- **Before running**: read each script — several act on the personal host (`docker`, `mysql`, `fio`).

### TypeScript / Node.js
- **Role**: One of the four primary engineering languages (alongside Python, Rust, Go)
- **Runtime & Tools**: Node.js `>=22.18` (CI `24`, native TypeScript type-stripping + `node:test`), `typescript` (`tsc --noEmit`)
- **Projects**: `typescript/` (zero-dep strict idioms & Rosetta `expr`/`lru`), `labs/lab-viewer/` (offline benchmark report aggregator)

## Unified Dependency Doctor & Installer (`tools/`)

Instead of checking toolchains ad-hoc per directory, use the unified repository doctor and user-local installer:

```bash
python3 tools/check_toolchains.py                  # Full host audit (compilers, linters, learning, submodules)
python3 tools/lab.py env --group linters --json    # Machine-readable subset via unified lab CLI
bash tools/setup_tools.sh --dry-run all            # Preview installs without touching network/disk
bash tools/setup_tools.sh linters                  # Install shellcheck, golangci-lint v2, clang-format, ruff -> ~/.local/bin
bash tools/setup_tools.sh submodules               # Init pinned cc/thirdparty/{googletest,benchmark} (XLAB_GIT_USE_SSH=1 supported)
bash tools/setup_tools.sh learning                 # Delegate OCaml 5.5.2 + Lean 4.35.0 to tools/setup-learning.sh
```

`ocaml/Makefile` and `lean4/Makefile` automatically source `tools/learning-env.sh` when `dune`/`lake` are installed under `$XLAB_LEARNING_HOME` (`~/.local/share/xlab-learning`).

## Local Toolchain Layout (`$HOME/.ENVS/`)

On hosts provisioned with `$HOME/.ENVS/`:
- `env.sh` — unified `PATH` and toolchain root exports (`source "$HOME/.ENVS/env.sh"` before invoking `python3`, `pyenv`, `jupyter`, `go`, `cargo`, `node`, `tsc`, `tsx`, `pnpm`, `duckdb`, `jq`, or `shellcheck`).
- `README.md` — non-secret local toolchain manifest (`PYENV_ROOT`, `XLAB_VENV`, `GOROOT`, `GOPATH`, `NPM_CONFIG_PREFIX`, `CARGO_HOME`, `ENVS_ROOT/bin`, and Jupyter kernels such as `xlab-py313`).
- `pyenv/` (`~/.pyenv` symlink) + `python/` (`UV_PYTHON_INSTALL_DIR`) — Python 3.13.5 runtime.
- `venv/` — unified Python 3.13.5 virtualenv (`jupyterlab`, `ipykernel`, `pytest`, `ruff`, `clang-format`, `numpy`, `pandas`, `duckdb`, `matplotlib`).
- `go/` & `gopath/` — Go toolchain (`1.26.2+`) and `GOBIN`.
- `npm-global/` — TypeScript global CLI tools (`tsc`, `tsx`, `pnpm`).
- `bin/` — standalone prebuilt CLI tools (`golangci-lint`, `duckdb`, `jq`, `ninja`, `shellcheck`).

## Build Commands

Root CMake covers only portable `cclab` and the work-stealing pool in `labs/runtime`, not all C++ labs. Native CI additionally tests `rlab` and `py-toydb`; other projects have independent requirements. See [README build/CI scope](../../../README.md#build-and-ci-scope). Standalone `cclab` defaults to the portable subset; set `CCLAB_PORTABLE_ONLY=OFF` only for the separately provisioned legacy laboratory.

### Native Windows

```powershell
./tools/build-windows.ps1                                # Portable C++ build and tests
./tools/build-windows.ps1 -Project all -Configuration Release
./tools/build-windows.ps1 -Project rlab -Configuration Release
```

See [WINDOWS.md](../../../WINDOWS.md) for the supported module matrix. The script discovers Visual Studio's MSVC/CMake/Ninja tools and writes outputs to `%LOCALAPPDATA%/xlab-build`. Use Ninja with `\\wsl.localhost` source paths for WSL-hosted checkouts.

### C++ (`cc/cclab` and `cc/algo`)

```bash
cd cc/cclab
./build.sh                    # Default ASAN build
BUILD_TYPE=RELEASE ./build.sh # Release build
cd build_ASAN && ctest

cd cc/algo
make leetcode_<number>        # Build specific LeetCode solution
make run_leetcode_<number>    # Build and run
make test                     # Verify toolchain
```

### Low-level SIMD, Assembly and LLVM IR (`labs/lowlevel`)

```bash
make -C labs/lowlevel                     # SIMD benchmarks, NASM tutorials, LLVM IR lab
make -C labs/lowlevel/nasm run-t1         # Run one tutorial
make -C labs/lowlevel/llvm check          # Assert the four IR layers
make -C labs/lowlevel/llvm passes         # Per-pass instruction counts and diff
```

The SIMD half needs a C++17 compiler and AVX2; the assembly half needs NASM 2.x; the LLVM half needs the `llvm18` conda environment (`opt`, `lli`, `clang`, `llvmdev` headers) plus `gxx_linux-64` for plugin builds (system `g++` uses an older ABI that `opt` cannot load).

### Rust

```bash
cd rust/rlab
cargo build
cargo test
cargo clippy
cargo fmt
```

### Python

```bash
cd python/pylab
pip install -r requirements.txt
pytest -s test_file.py
cd test && make test
```

### Go

```bash
cd labs/k8s-lab
go run ./cmd/demo               # End-to-end mini control plane demo
go test -race ./...             # -race is mandatory (heavy concurrency)
```

### Java

```bash
./gradlew build                 # Gradle projects
mvn test                        # Maven projects
```

### Documentation

`docs/` is an Obsidian vault of Markdown notes — there is **no site generator config at the repository root**, so edit the Markdown directly. Research-report documentation and commands now live in [Carina modules/research-report](https://github.com/LiShuMing/carina/tree/main/modules/research-report).

## Unified Per-Language Standards Matrix

Authoritative versions live in [tools/modules.toml](../../../tools/modules.toml) (`[versions]`), and config integrity is guarded by `tools/test_language_standards.py` and `tools/test_shell_hygiene.py`.

| Language | Version Pin | Formatter & Config | Checkstyle / Static Lint | Comment & Docstring Convention |
| --- | --- | --- | --- | --- |
| **Python** | `>=3.11` baseline (CI `3.13`; `py-toydb` `^3.8`) | `ruff format` via root [ruff.toml](../../../ruff.toml) (`100` cols, 4-space, double quotes) | `ruff check` (`E4/E7/E9/F/I/UP/B/SIM/PLW1510/PLW1641/S110/S112`) | Module docstring on every source/test file; Google-style docstrings for public APIs; comments explain invariants |
| **Rust** | Edition `2021` (MSRV `1.94` modern; `ivm/rust` `1.75`) | `cargo fmt --check` via root [rustfmt.toml](../../../rustfmt.toml) (`100` cols, 4-space, stable options) | `cargo clippy --all-targets -- -D warnings` + `[lints.clippy]` (`undocumented_unsafe_blocks`, `dbg_macro`) | `//!` crate/module docs, `///` public item docs, mandatory `// SAFETY:` on every `unsafe` block |
| **Go** | `1.26.2` (`labs/k8s-lab/go.mod`) | `gofmt` (tabs, zero diff) | `go vet ./...`, [labs/k8s-lab/.golangci.yml](../../../labs/k8s-lab/.golangci.yml), mandatory `go test -race ./...` | Standard `godoc` (`// SymbolName ...`) on every exported package, type, and function |
| **TypeScript / JS** | Node `>=22` (CI `24`), TS `7.0.2` | [.editorconfig](../../../.editorconfig) (2-space, UTF-8, LF) | `tsc --noEmit` (`strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`, `noUnusedLocals`) | Top-of-file JSDoc module header; JSDoc on exported interfaces/functions explaining contracts |
| **C / C++** | C++20 default (C11 for C labs; legacy C++17/23 allowed where pinned) | Single root [.clang-format](../../../.clang-format) (Google base, `100` cols, 4-space, left `*`) | Root [.clang-tidy](../../../.clang-tidy), `-Wall -Wextra -Wpedantic`, ASAN/UBSAN/TSAN | Doxygen/header contract comments stating ownership, lifetime, and threading; `#pragma once` or include guards |
| **Java / JVM** | Java `17` LTS default (`xlab-interview`: `23`, Tier 4 archive) | [.editorconfig](../../../.editorconfig) (4-space, `100` cols) | [java/checkstyle.xml](../../../java/checkstyle.xml) (Google-based, no `*` imports, `equals`/`hashCode`, naming) | Standard Javadoc on public classes/interfaces (progressive on new/modified Tier 4 files) |
| **OCaml** | `5.5.2` (`ocaml/.ocaml-version`), Dune `3.20` | [ocaml/.ocamlformat](../../../ocaml/.ocamlformat) (`profile=default`, `margin=100`) | `dune build` + `dune runtest` (explicit `.mli` interfaces) | `(** ... *)` OCamldoc on `.mli` module signatures and exported functions |
| **Lean 4** | `4.35.0` (`lean4/lean-toolchain`) | 2-space Lean standard layout | `lake build` with `-DwarningAsError=true`; forbid `sorry`, `admit`, custom axioms | `/-- ... -/` doc comments on definitions/theorems stating invariants |
| **Shell / Make** | Bash (`#!/usr/bin/env bash`) | [.editorconfig](../../../.editorconfig) (2-space `.sh`, tabs for `Makefile`) | [.shellcheckrc](../../../.shellcheckrc) (`shellcheck -S warning`), `bash -n`, `tools/test_shell_hygiene.py` | Line-2 purpose comment; executable scripts require `set -euo pipefail` and double-quoted expansions |

## Per-Language Style & Coding Details

### C++ (Google C++ Style)
- **Naming**: Types `CamelCase`; functions/methods `CamelCase` verbs (`AddPath`, `Lca`); locals/params `snake_case`; members trailing underscore (`parent_`); constants/enumerators `kCamelCase`; avoid macros (when unavoidable, `PROJECT_UPPER_SNAKE`).
- **Visibility & Includes**: `using namespace std;` is legacy-only in `cc/algo/src/include/fwd.h` (never add new unscoped `using`); put TU-local helpers in unnamed namespaces; include order: own header, C library, C++ stdlib, third party, project headers.
- **Modern C++**: C++20, RAII, `[[nodiscard]]`, move semantics, `std::vector`/`std::array` and `std::` algorithms, `std::make_unique`/`std::make_shared`; no owning raw pointers or manual `new`/`delete`.
- **Formatter/Linter**: `.clang-format` (Google base, 100 columns, 4-space indent, left pointer alignment) and `.clang-tidy`. Algorithm exercises keep a `main()` with a direct brute-force cross-check.

### Rust
- Run `cargo fmt` and `cargo clippy` before committing.
- `snake_case` for functions/variables, `PascalCase` for types/traits.
- Error handling with `Result<T, E>`, `?`, and `anyhow` / `thiserror`. Start with type signatures and run `cargo check` frequently.

### Python
- PEP 8; follow module `pyproject.toml` (Ruff) first; Black/isort are legacy guidance only when no conflicting module policy exists.
- Use type hints, `pathlib.Path` over `os.path`, `dataclasses` for structured data, generator expressions for memory efficiency, and per-project virtual environments.

### Go
- `gofmt` and `golangci-lint`; explicit errors, no `panic` in production paths.

### Java
- Standard Java naming conventions; use `var` for local variables (Java 10+); prefer `Optional` over `null`.

### Shell
- Shebang `#!/usr/bin/env bash`, `set -euo pipefail`, quote all variable expansions, prefer `[[ ]]` over `[ ]`.

## Testing Strategy & IDE Configuration

- **C++**: Google Test (`cc/thirdparty/googletest` submodule), `cc/cclab/test/`, sanitizers ASAN / LSAN / UBSAN.
- **Rust**: `cargo test`, `cargo bench`.
- **Python**: `pytest` / `unittest`, optional `pytest-cov`.
- **Java**: JUnit 5, TestNG.
- **IDE metadata**: CLion, IntelliJ IDEA, and `.vscode/` are untracked; `compile_commands.json` is generated by CMake for `clangd`.

## Historical Third-Party Reference Categories

- **C++ reference catalog**: DuckDB, RocksDB, Folly, Arrow and other historical references.
- **Rust reference catalog**: RisingWave, Materialize, DataFusion, Timely Dataflow.
- **Python reference catalog**: TinyDB, PyDBSP.
