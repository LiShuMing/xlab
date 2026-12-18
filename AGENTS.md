# AGENTS.md — AI Coding Agent Guide

This document is the canonical root instruction entry point for AI coding agents working with `xlab`.

## Mandatory Repository Rules

Before starting any task, read [RULES.md](RULES.md). Its Gmail-only commit identity
and public-content/credential safety requirements apply to every agent, delegated
agent, and subtree. Read it again before creating or rewriting commits or pushing.
Subdirectory instructions may strengthen these requirements but must not relax them.
Delegating agents must pass these requirements to their workers; an already-running
session must reload the rules before its next Git write operation.

## Document Role & Discovery

- Keep commit identity and public-content safety policy in [RULES.md](RULES.md).
- Keep durable repository rules, placement, routing, style authority, and security notes here.
- Keep detailed per-language toolchains, build commands, style specifics, and testing notes in [docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md).
- Use [PROJECTS.md](PROJECTS.md) for project discovery and task routing, [README.md](README.md) for human-facing navigation, and [docs/README.md](docs/README.md) for knowledge-base routing.
- Before editing any module, read its local `AGENTS.md` and build manifest. When adding, moving, or removing a project, update `PROJECTS.md` (and `labs/README.md` + CI path filters for labs).

## Project Overview

**xlab** is a personal multi-language R&D laboratory covering systems programming, databases, query optimization, distributed systems, and AI/LLM infrastructure. Documentation is primarily in Chinese (Obsidian vault in `docs/`); code and comments are mixed.

- **Origin**: https://github.com/LiShuMing/xlab
- **Primary Engineering Languages**: **Python, Rust, Go, TypeScript**
- **Language Policy**: Default to **Python, Rust, Go, or TypeScript** for all new engineering projects, services, tools, and mechanism labs. **C++ is NOT an engineering language here** — existing `cc/` modules are kept only as historical reference, algorithm practice, and low-level study; do not choose C++ for new engineering work unless explicitly requested.
- **Other / Legacy Languages**: C++ (historical/study only), Java, OCaml, Lean 4, Shell (Haskell was owner-retired; do not restore its roots).

## Project Structure

```text
xlab/
├── labs/        # Topic-oriented self-contained labs (see labs/README.md & PROJECTS.md)
├── python/      # Python lab (pylab/) & single-language apps (py-toydb, strata-review)
├── rust/        # Rust lab workspace (rlab/)
├── go/          # Go algorithm exercises (golab/)
├── cc/          # Historical C++ lab (cclab/, algo/, ccbench/, srlab/, projects/, thirdparty/)
├── java/        # Java lab (xlab-iceberg/, xlab-itest/)
├── ocaml/       # OCaml language & constant-folding lab (Dune)
├── lean4/       # Lean 4 programming & proof lab (Lake)
├── shell/       # Host utilities, Docker, FIO, MySQL scripts (read before running)
├── cmake/       # Shared CMake dependency helpers
├── tools/       # Repo maintenance & CI guards (healthcheck.sh, test_*.py, check_formatting.py)
└── docs/        # Obsidian vault: design/ systems/ playbooks/ notes/ archive/
```

## Project Placement

One directory answers one organizing dimension. Decide the home before creating a path:

| The work is about … | Home | Test |
| --- | --- | --- |
| a language: syntax, standard library, toolchain | `cc/`, `python/`, `rust/`, `go/`, `java/`, `ocaml/`, `lean4/`, `shell/` | the exercise loses meaning in another language |
| a mechanism, system or product | `labs/<topic>/` | the topic survives a rewrite in another language |
| knowledge without runnable code | `docs/` | the content survives deleting all code |
| the repository itself | `tools/` | it serves the repo, not a topic |

Rules for `labs/` (details in [labs/README.md](labs/README.md)):

- **No language layer at topic level**: `labs/linux/` holds experiments directly; a `c/`, `rust/`, or `python/` subdirectory appears only when one experiment has a second implementation.
- **Self-contained units**: each experiment carries its own sources and run notes; `labs/<topic>/Makefile` only dispatches.
- **Shared code moves up, never sideways**: same-topic sharing goes to `labs/<topic>/common/`, cross-topic sharing to `labs/libs/`. Cross-topic relative paths (`../python/...`) fail `tools/test_lab_isolation.py`.
- **Apps stay in language trees**: single-language applications (`python/projects/py-toydb`, `strata-review`) stay in their language tree; reproducing a system's mechanism belongs in `labs/` even when one language suffices (`labs/k8s-lab/`).

Moving, adding, or removing a lab also updates `labs/README.md`, `PROJECTS.md`, and every CI path filter that names the old location.

## Migrated Project Routing

Use the current homes below for builds and edits. Follow the scoped guides and build manifests of each topic lab or external repository.

| Former xlab path | Current home |
| --- | --- |
| `liminalis/` | [lyra](https://github.com/LiShuMing/lyra/tree/main) |
| `panming/` | [carina](https://github.com/LiShuMing/carina/tree/main) |
| `python/projects/tech-radar/` | [carina/modules/tech-radar](https://github.com/LiShuMing/carina/tree/main/modules/tech-radar) |
| `cc/projects/kv-store/` | [labs/tinykv](labs/tinykv) |
| `cc/projects/query-engine/` | [vela/execution](https://github.com/LiShuMing/vela/tree/main/backends/cpp/execution) |
| `optimizer-learning/` | [labs/query-optimizer](labs/query-optimizer) |
| `swift/projects/daylog/` | [carina/apps/daylog](https://github.com/LiShuMing/carina/tree/main/apps/daylog) |
| `python/projects/py-cli/` | [lyra/modules/developer-tools](https://github.com/LiShuMing/lyra/tree/main/modules/developer-tools) |
| `python/projects/py-tools/` | [lyra/modules/developer-tools](https://github.com/LiShuMing/lyra/tree/main/modules/developer-tools) |
| `python/projects/py-optimizer1/` | [labs/optimizer-research/optimizer-evidence](labs/optimizer-research/optimizer-evidence) |
| `python/projects/py-optimizer2/` | [labs/optimizer-research/optimizer-scanner](labs/optimizer-research/optimizer-scanner) |
| `python/projects/py-pia/` | [carina/modules/product-intelligence](https://github.com/LiShuMing/carina/tree/main/modules/product-intelligence) |
| `python/projects/py-report/` | [carina/modules/research-report](https://github.com/LiShuMing/carina/tree/main/modules/research-report) |
| `python/projects/py-email/` | [lyra/modules/email-digest](https://github.com/LiShuMing/lyra/tree/main/modules/email-digest) |
| `python/projects/py-learn/` | [lyra/modules/daily-learning](https://github.com/LiShuMing/lyra/tree/main/modules/daily-learning) |

## Local Toolchain & Cross-Repo Conventions

- **Unified non-secret toolchains (`$HOME/.ENVS/`)**: When `$HOME/.ENVS/env.sh` is present, source it in non-interactive commands before invoking `python3`, `pyenv`, `jupyter`, `go`, `cargo`, `node`, `tsc`, `tsx`, `pnpm`, `duckdb`, `jq`, or `shellcheck`. Check `$HOME/.ENVS/README.md` for installed versions and roots.
- **Strict secret separation**: `$HOME/.ENVS/` holds toolchains and non-secret metadata only; runtime credentials and API keys remain exclusively in `$HOME/.env`.
- **Cross-repository registry (`$HOME/.PROJECTS`)**: Whenever a repo is added, cloned, renamed, or removed under `$HOME/work/`, update `$HOME/.PROJECTS` (strictly non-secret).
- **Isolated learning tools**: Activate OCaml / Lean 4 via `source tools/learning-env.sh`.
- **Per-language build & test commands**: See [docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md), [README.md](README.md#build-and-ci-scope), and [WINDOWS.md](WINDOWS.md).

## Code Style & Engineering Standards

### Style authority (mandatory)

Every code change — design, naming, error handling, comments, and file layout — must follow the authoritative style guide of its language.

| Language | Authoritative guide | Local enforcement |
| --- | --- | --- |
| C/C++ | [Google C++ Style Guide](https://google.github.io/styleguide/cppguide.html) | nearest `.clang-format` (Google base), `.clang-tidy` |
| Python | [PEP 8](https://peps.python.org/pep-0008/) + [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) | module pyproject (Ruff) |
| Go | [Effective Go](https://go.dev/doc/effective_go) | `gofmt`, `golangci-lint` |
| Rust | [Rust API Guidelines](https://rust-lang.github.io/api-guidelines/) | `cargo fmt --check`, `cargo clippy` |
| Java | [Google Java Style Guide](https://google.github.io/styleguide/javaguide.html) | module build plugins |
| JS/TS | [Google JS/TS Style Guide](https://google.github.io/styleguide/) | module Prettier/ESLint |
| Shell | [Google Shell Style Guide](https://google.github.io/styleguide/shellguide.html) | `bash -n`, `shellcheck` where available |
| OCaml / Lean 4 | language and library conventions (Dune / Lake layout) | `dune build`, `lake build` |

Precedence when sources disagree: [RULES.md](RULES.md) > module `AGENTS.md` > nearest formatter configuration > the guide above. A module may tighten naming or layout; it must not relax correctness, safety, or the column limit. Report style work honestly — if a tool is unavailable, check by hand and say so. Per-language naming, coding, and testing details live in [docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md).

### Prefer direct code over speculative abstraction

- Write the concrete algorithm first; introduce a template, callback, functor, or wrapper only when at least two real call sites need the variation.
- Prefer a plain loop or standard algorithm over a new layer; prefer a named local struct over a five-field tuple; prefer explicit parameters over captured state.
- No speculative generality: no empty virtual methods, "future extension" hooks, or single-value config flags.
- Name things after what they hold (`pressures`, `parent_`), not after the pattern that produced them (`helper`, `manager`, `impl`).
- Comments explain why, invariants, and pitfalls; they do not restate the line. No incomplete snippets; include explicit error handling.

## Git Submodules

`.gitmodules` contains exactly two pinned gitlinks: GoogleTest and Google Benchmark. Preserve their hashes and URLs. Do not invent source revisions or restore orphan declarations. Legacy consumers must use explicit package/source inputs and fail clearly when prerequisites are absent. Validate with `bash tools/healthcheck.sh` (a metadata pass is not whole-repository build certification). An empty `git submodule status` is not evidence of healthy dependencies — compare declarations and tracked gitlinks before discussing initialization.

## Documentation Standards

Use [docs/README.md](docs/README.md) for section routing and Cygnus routes. Write from a senior database kernel engineer perspective: source-code anchored claims (class names, file paths), honest about gaps and limitations, grounded comparisons with industry implementations, and concrete improvement directions. English for external reports, Chinese for internal docs. All former `docs/books/` source roots are retired without stubs; do not recreate them in `xlab`.

## Security Considerations

- Follow [RULES.md](RULES.md) for Gmail-only Author/Committer identity and mandatory checks against non-public corporate content and credentials. Inspect actual staged Git objects before committing and every outgoing commit before pushing.
- Never commit secrets under any name (`.env`, `.env.*`, `.secrect_key`, tokens, keys).
- **Runtime data must never be committed**: SQLite databases, fetched HTML/JSON caches, `.local/` artifacts, and model weights belong in `.gitignore`. When a project starts writing local state, add its data directory to `.gitignore` in the same change.
- **Compiled binaries must never be committed**: build outputs belong in `build*/` or `target/`. Add explicit `.gitignore` entries for extensionless binaries inside source directories.
- Packaged installers (`.deb`, `.rpm`, `.pkg`) are fetched from upstream, not vendored.

## Important Files & Context

- [RULES.md](RULES.md) — Mandatory Gmail commit identity and public-content/credential safety policy
- [FORMATTING.md](FORMATTING.md) — Path, placeholder, and lightweight formatting checks (`tools/check_formatting.py`)
- [PROJECTS.md](PROJECTS.md) — Complete project discovery and routing table
- [docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md) — Per-language stack, build, style, and test details
- `.clang-format` / `.clang-tidy` — C++ formatting and linting rules
- `CLAUDE.md` / `QWEN.md` — Compatibility pointers to this file
- `**/AGENTS.md` — Subtree-specific guidance (one per module; may refine local workflows, never relax `RULES.md`; holds module rules and open backlog instead of separate `RULES.md`/`TODOS.md`)
- **Author**: Li ShuMing (`ming.moriarty@gmail.com`) — Database kernels, OLAP, query optimization, materialized views, IVM, StarRocks Committer.
