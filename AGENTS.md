# AGENTS.md — AI Coding Agent Guide

Canonical root instruction entry point for AI coding agents working in `xlab`
(https://github.com/LiShuMing/xlab).

## Mandatory Repository Rules

Before starting any task, read [RULES.md](RULES.md). Its Gmail-only commit identity
(`shuming.li <ming.moriarty@gmail.com>`) and public-content/credential safety
requirements apply to every agent, delegated worker, and subtree. Re-read
[RULES.md](RULES.md) before creating or rewriting commits or pushing. Subdirectory
instructions may tighten these rules but must not relax them.

## Document Role & Single Source of Truth

- [RULES.md](RULES.md) — Mandatory commit identity and public-content/credential safety.
- `AGENTS.md` — Durable engineering rules, placement, toolchains, and style (this file).
- [PROJECTS.md](PROJECTS.md) — **Sole project index and task-routing table** (do not duplicate
  directory trees or migration tables here; update `PROJECTS.md` whenever adding/moving/removing a project).
- [README.md](README.md) — Human-facing overview, quick start, and [build/CI scope](README.md#build-and-ci-scope).
- [docs/README.md](docs/README.md) — Seven-section Obsidian knowledge vault (`design/`, `systems/`, `playbooks/`, `qa/`, `notes/`, `contracts/`, `archive/`; no root site generator).
- [tools/modules.toml](tools/modules.toml) — Machine-readable module tier, Ruff/CI scope, and allowed cross-lab dependency manifest.
- [docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md) — Detailed per-language stack, build, style, and testing companion reference.
- [FORMATTING.md](FORMATTING.md) — Path, placeholder, and text formatting conventions.

## Language Policy

- **Primary engineering languages**: **Python, Rust, Go, TypeScript**. Default to these four
  for all new engineering projects, services, tools, and mechanism labs.
- **C++ (`cc/`) is NOT an engineering language here**: existing `cc/` modules are kept only as
  historical reference, algorithm practice, and low-level study. Do not choose C++ for new
  engineering work unless explicitly requested.
- **Other / learning languages**: Java (`java/`), OCaml (`ocaml/`), Lean 4 (`lean4/`), Shell
  (`shell/`). Haskell was owner-retired; do not restore its roots.

## Project Placement

One directory answers one organizing dimension — decide the home before creating a path:

| The work is about … | Home | Test |
| --- | --- | --- |
| a language: syntax, standard library, toolchain | `cc/`, `python/`, `rust/`, `go/`, `java/`, `ocaml/`, `lean4/`, `shell/` | the exercise loses meaning in another language |
| a mechanism, system, or product | `labs/<topic>/` | the topic survives a rewrite in another language |
| knowledge without runnable code | `docs/` | the content survives deleting all code |
| the repository itself | `tools/` | it serves the repo, not a topic |

Rules for `labs/` (details in [labs/README.md](labs/README.md)):

- The language layer never appears at topic level; `c/`/`rust/`/`python/` appears at leaf level
  only when one experiment has a second implementation.
- An experiment is a self-contained unit (not a library); `labs/<topic>/Makefile` only dispatches.
- Shared code moves up, never sideways (`labs/<topic>/common/` or `labs/libs/`). Cross-topic
  relative references such as `../python/...` fail `tools/test_lab_isolation.py`.
- Single-language applications stay in their language tree (`python/projects/py-toydb`,
  `strata-review`); mechanism reproductions belong in `labs/` even when one language suffices.
- Adding, moving, or removing a lab must update [labs/README.md](labs/README.md),
  [PROJECTS.md](PROJECTS.md), [tools/modules.toml](tools/modules.toml), and any affected CI path filters.

## Local Toolchain Environment (`~/.ENVS` & `~/.PROJECTS`)

- **Activation**: run `source "$HOME/.ENVS/env.sh"` before invoking `python3`, `pyenv`, `uv`,
  `jupyter`, `go`, `cargo`, `node`, `tsc`, `tsx`, `pnpm`, `duckdb`, `jq`, or `shellcheck`.
  Inspect `$HOME/.ENVS/README.md` for installed host versions.
- **Shared build caches**: reuse `CARGO_TARGET_DIR`, `UV_CACHE_DIR`, `UV_LINK_MODE=hardlink`,
  and `GOMODCACHE` across worktrees (exported by `~/.ENVS/env.sh` and `orca.yaml`).
- **Strict secret separation**: `$HOME/.ENVS/` holds toolchains and non-secret metadata only;
  runtime credentials stay exclusively in `$HOME/.env` (never read/print/commit secrets).
- **Cross-repo registry (`$HOME/.PROJECTS`)**: keep `$HOME/.PROJECTS` synced whenever repos
  under `$HOME/work/` are added, cloned, renamed, or removed (`python3 tools/check_workspace_env.py`).
- **Isolated learning tools**: activate OCaml 5.5.2 and Lean 4.35.0 via `source tools/learning-env.sh`.
  For Lean 4 proofs: no `sorry`, `admit`, or custom axioms; warnings fail builds.

## Build, Verification & CI Scope

There is no whole-repository build. Before editing a module, read its local `AGENTS.md`, `README.md`,
and build manifest (see [PROJECTS.md](PROJECTS.md), [WINDOWS.md](WINDOWS.md), and
[docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md)).

- **Repository guards (run before committing)**:
  ```bash
  python3 -B -m unittest discover -s tools -p 'test_*.py' -v
  python3 tools/check_formatting.py
  python3 tools/check_repo_hygiene.py
  bash tools/healthcheck.sh --fast
  ```
- **Module defaults**: root CMake covers only portable `cc/cclab` and `labs/runtime/pool`
  (`CCLAB_PORTABLE_ONLY=ON`; opt-in `-DXLAB_FETCH_DEPENDENCIES=ON`). Rust has no `rust/Cargo.toml`
  root — run `cargo test` inside `rust/rlab` or the target lab. Go concurrency code (`labs/k8s-lab`)
  requires `go test -race ./...`. Python projects own their own `pyproject.toml` / `requirements.txt`.
- **Git submodules**: `.gitmodules` pins **exactly two gitlinks** (`cc/thirdparty/googletest` and
  `cc/thirdparty/benchmark`). Preserve their hashes/URLs, never restore orphan catalog declarations,
  and validate with `bash tools/healthcheck.sh`.

## Code Style Guidelines

Every change must follow its language's authoritative style guide. Precedence:
[RULES.md](RULES.md) > module `AGENTS.md` > nearest formatter config > guide below.
Report style checks honestly — never claim a tool ran if it is unavailable.

| Language | Authoritative guide | Local enforcement |
| --- | --- | --- |
| Python | [PEP 8](https://peps.python.org/pep-0008/) + [Google Python Style](https://google.github.io/styleguide/pyguide.html) | module `pyproject.toml` (`ruff`), type hints |
| Rust | [Rust API Guidelines](https://rust-lang.github.io/api-guidelines/) | `cargo fmt --check`, `cargo clippy` |
| Go | [Effective Go](https://go.dev/doc/effective_go) | `gofmt`, `go vet`, `golangci-lint` |
| JS/TS | [Google JS/TS Style](https://google.github.io/styleguide/) | module Prettier/ESLint, `tsc` |
| C/C++ | [Google C++ Style](https://google.github.io/styleguide/cppguide.html) | `.clang-format` (col 100, 4-space), `.clang-tidy` |
| Java | [Google Java Style](https://google.github.io/styleguide/javaguide.html) | module Gradle/Maven checks |
| Shell | [Google Shell Style](https://google.github.io/styleguide/shellguide.html) | `#!/usr/bin/env bash`, `set -euo pipefail`, `bash -n`, `shellcheck` |
| OCaml / Lean 4 | Dune / Lake standard conventions | `dune build`, `lake build` |

### Engineering Principles

- **Prefer direct code over speculative abstraction**: write the concrete algorithm first;
  introduce templates, callbacks, or wrappers only when ≥2 real call sites need the variation.
  No speculative hooks, empty virtuals, or single-value flags. Comments explain *why* and invariants.
- **Language specifics** (full details in [docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md)):
  - **Python**: type hints, `pathlib.Path`, `dataclasses`, isolated `.venv`.
  - **Rust**: `Result<T, E>` with `?`, `cargo fmt` + `cargo clippy` clean.
  - **Go**: explicit error handling, no panic in production, `-race` mandatory for concurrent code.
  - **C++ (legacy/study)**: C++20, RAII, no owning raw pointers, internal helpers in unnamed
    namespaces, no new `using namespace std;`, `CamelCase` types/methods, `snake_case` locals,
    `trailing_` members, `kCamelCase` constants.
- **Technical docs**: source-code anchored claims, honest about gaps/limitations, Chinese for
  internal notes and English for external reports.

## Security, Artifacts & Multi-Agent Conventions

- **Inspect before commit/push**: follow [RULES.md](RULES.md) §3 — check actual staged Git objects
  and every outgoing commit; never rely solely on `.gitignore` or a clean working tree.
- **Never commit runtime state, binaries, or secrets**: `.env*`, `.secrect_key`, `.local/`,
  `.venv/`, `target/`, `build*/`, SQLite caches, IDE state (`.obsidian/`, `.vscode/`), and
  packaged installers must stay untracked. New labs must place all runtime outputs under `.local/`.
- **One `AGENTS.md` per module**: subtree rules, engineering standards, and open backlog/handoff
  live in `<module>/AGENTS.md` — do not add root `TEAMS.md` or duplicate `RULES.md` / `TODOS.md`.
- **Key root files**: [RULES.md](RULES.md), `CLAUDE.md` (Claude Code pointer), `.clang-format`,
  `.clang-tidy`, [PROJECTS.md](PROJECTS.md), [WINDOWS.md](WINDOWS.md), [FORMATTING.md](FORMATTING.md).
- **Retired roots**: former `docs/books/` sources (76 files) and migrated apps (see
  [README.md](README.md#migrated-projects)) are retired without stubs; do not recreate them in `xlab`.
