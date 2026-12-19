# AGENTS.md — AI Coding Agent Guide

Canonical root instruction entry point for AI coding agents working in `xlab`
(https://github.com/LiShuMing/xlab).

## Read Order & Mandatory Rules

1. Read [RULES.md](RULES.md) first (and re-read before any commit, amend, rewrite, or push).
   Gmail-only identity (`shuming.li <ming.moriarty@gmail.com>`) and public-content/credential
   safety apply to every agent, worker, and subtree; local guides may only tighten them.
2. Read this file for repo-wide placement, reuse, tier contracts, and verification rules.
3. Read the nearest nested `<module>/AGENTS.md` and `<module>/README.md` before editing code.

### Task Routes

| Task or path | Read before editing |
| --- | --- |
| Adding or restructuring a lab | [labs/README.md](labs/README.md), [tools/modules.toml](tools/modules.toml), [.ai/skills/new-lab/SKILL.md](.ai/skills/new-lab/SKILL.md) |
| Auditing or upgrading a lab's quality / tier | [.ai/skills/lab-quality-audit/SKILL.md](.ai/skills/lab-quality-audit/SKILL.md), [.ai/skills/tier-promotion/SKILL.md](.ai/skills/tier-promotion/SKILL.md) |
| Changing toolchains, linters, or language versions | [docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md), [tools/modules.toml](tools/modules.toml) |
| Editing `docs/` or formatting prose/paths | [docs/README.md](docs/README.md), [FORMATTING.md](FORMATTING.md) |
| Editing `tools/` or CI scope routing | [tools/ci_scope.py](tools/ci_scope.py), [tools/lab.py](tools/lab.py), [tools/test_lab_contracts.py](tools/test_lab_contracts.py) |
| Finding which directory owns a topic | [PROJECTS.md](PROJECTS.md) (**sole project index**) |

## Document Role & Single Source of Truth

- [RULES.md](RULES.md) — Mandatory commit identity and public-content/credential safety.
- `AGENTS.md` — Repo-wide governance, routing, reuse, and verification discipline (this file).
- [PROJECTS.md](PROJECTS.md) — Sole project index (do not duplicate trees here; sync on add/move/remove).
- [README.md](README.md) — Human-facing overview, quick start, and [build/CI scope](README.md#build-and-ci-scope).
- [ROADMAP.md](ROADMAP.md) — Multi-language architecture & learning roadmap.
- [tools/modules.toml](tools/modules.toml) — Machine-readable module tiers, languages, offline test commands, Ruff/CI scopes, and allowed cross-lab dependencies.
- Keep `README.md` / `Makefile` as the source of run commands; do not duplicate long command catalogues into `AGENTS.md`. Keep long-term backlogs in `ROADMAP.md` or `docs/design/`, not inside `AGENTS.md`.

## Language Policy & Shared Capability Reuse

- **Primary engineering languages**: **Python, Rust, Go, TypeScript**. Default to these four for all
  new projects, tools, and mechanism labs.
- **C++ (`cc/`)**: historical reference, algorithm practice, and low-level/hardware labs only; do
  not choose C++ for new engineering work unless explicitly requested.
- **Other / learning languages**: Java (`java/`), OCaml (`ocaml/`), Lean 4 (`lean4/`), Shell
  (`shell/`). Haskell was owner-retired; do not restore its roots.
- **Reuse before hand-rolling**:
  - For LLM clients/retries/usage ledgers, SQLite/vector persistence, retrieval fusion, URL
    canonicalization, redaction, atomic writes, or circuit breakers, depend directly on the public
    library `norma` (`https://github.com/LiShuMing/norma`) rather than writing dual-track fallbacks
    or local SDK wrappers.
  - For cross-lab benchmark envelopes (`bench-report-v1`) and offline HTML/Markdown reports, reuse
    [labs/libs/](labs/libs/) and [labs/lab-viewer/](labs/lab-viewer/).
  - **Zero-dependency exception**: hand-rolling stdlib-only mechanisms is allowed only when teaching
    or benchmarking the mechanism itself is the lab's core goal (e.g. `labs/k8s-lab`, `labs/tinykv`,
    `labs/counting`, `labs/cache`, `labs/hashmap`) and is declared in that lab's `AGENTS.md`.

## Project Placement & Module Tier Contracts

One directory answers one organizing dimension — decide the home before creating a path:

| The work is about … | Home | Test |
| --- | --- | --- |
| a language: syntax, standard library, toolchain | `cc/`, `python/`, `rust/`, `go/`, `typescript/`, `java/`, `ocaml/`, `lean4/`, `shell/` | the exercise loses meaning in another language |
| a mechanism, system, or product | `labs/<topic>/` | the topic survives a rewrite in another language |
| knowledge without runnable code | `docs/` | the content survives deleting all code |
| the repository itself | `tools/` | it serves the repo, not a topic |

Rules for `labs/` (details in [labs/README.md](labs/README.md), mechanically enforced by
[tools/test_lab_isolation.py](tools/test_lab_isolation.py) and
[tools/test_lab_contracts.py](tools/test_lab_contracts.py)):

- Language names never appear at topic level (`c/`/`rust/`/`python/` only at leaf level for
  multi-language implementations of one topic).
- Shared code moves up (`labs/<topic>/common/` or `labs/libs/`), never sideways; undeclared cross-lab
  or sibling-language relative imports fail `test_lab_isolation.py`.
- Adding, moving, or removing a lab must update [labs/README.md](labs/README.md),
  [PROJECTS.md](PROJECTS.md), [tools/modules.toml](tools/modules.toml), and affected CI scopes.
- **Tier contracts** (declared in `tools/modules.toml`, enforced by `test_lab_contracts.py`):
  - **Tier 1 (Core foundation)**: `README.md` + `AGENTS.md` (≤ 150 lines) + `offline_test` + strict
    formatting (`ruff_format = true` / `rustfmt` / `gofmt` / `tsc --strict`) + declared `layers` where applicable.
  - **Tier 2 (Offline-reproducible lab)**: `README.md` + `AGENTS.md` (≤ 150 lines) + `offline_test`
    + `network_policy` declared (`forbidden` by default) + all runtime artifacts under `.local/`.
  - **Tier 3 (Hardware / GPU / kernel / cloud lab)**: `README.md` (explicit host prerequisites) +
    `AGENTS.md` (≤ 150 lines, offline mock/static boundary) + `doctor` command.
  - **Tier 4 (Historical / practice archive)**: untouched unless explicitly requested.

## Local Toolchain, Build & Verification

- **Activation**: run `source "$HOME/.ENVS/env.sh"` for host toolchains and shared caches
  (`CARGO_TARGET_DIR`, `UV_CACHE_DIR`, `UV_LINK_MODE=hardlink`, `GOMODCACHE`). Keep secrets strictly
  in `$HOME/.env`, never in `$HOME/.ENVS/`. OCaml/Lean 4 activate via `source tools/learning-env.sh`
  (no `sorry`, `admit`, or custom axioms; warnings fail builds).
- **Unified lab & tree dispatcher** ([tools/lab.py](tools/lab.py)):
  ```bash
  python3 tools/lab.py env               # audit all compilers, linters, runtimes & submodules
  python3 tools/lab.py list --all        # inspect labs + language trees, tiers, and contracts
  python3 tools/lab.py test <target>     # run manifest offline_test (lab or tree, e.g. typescript)
  python3 tools/lab.py doctor <target>   # run host/env diagnostics (Tier 3 labs & language trees)
  python3 tools/lab.py lint <target>     # run configured formatter/linter checks
  ```
- **Repository guards (run before committing)**:
  ```bash
  python3 -B -m unittest discover -s tools -p 'test_*.py' -v
  python3 tools/check_formatting.py
  python3 tools/check_repo_hygiene.py
  bash tools/healthcheck.sh --fast
  ```
- **Git submodules**: `.gitmodules` pins **exactly two gitlinks** (`cc/thirdparty/googletest` and
  `cc/thirdparty/benchmark`). Preserve hashes/URLs and never restore orphan declarations.

## Engineering, Testing & Review Discipline

Precedence: [RULES.md](RULES.md) > module `AGENTS.md` > nearest formatter config >
[docs/playbooks/tools/agent-toolchains.md](docs/playbooks/tools/agent-toolchains.md).

- **Explicit > implicit**: resolve defaults at a boundary (`resolve(request) -> Spec`), never hide
  magic fallbacks deep in execution paths; fail loud on misconfiguration.
- **Direct code over speculative abstraction**: write the concrete algorithm first; extract helpers
  only when ≥ 2 real call sites need the variation. Cut uncalled options, flags, and dead wrappers.
- **No silent error swallowing**: never add bare `except: pass`; name the specific exception and
  explain why when suppressing it. Keep comments focused on *why* and invariants, not narrating code.
- **Testing discipline**:
  - Answer four questions before writing tests: module responsibility, I/O contract, failure guarded,
    and cheapest layer that catches it. Extend existing suites before creating new files.
  - Tests must be deterministic and offline by default: bind loopback (`127.0.0.1:0` / `[::1]:0`),
    inject clocks/fakes instead of `sleep`-then-assert, and never read real `$HOME/.env` or call
    live APIs/clouds unless explicitly opt-in.
  - **Truthful verification**: report `passed`, `failed`, `skipped`, `blocked`, and `never-run`
    separately. Never report skipped suites or formatting alone as passing behavior checks.
- **Pre-commit maintainer self-review**: inspect `git diff --stat` and full staged diff; verify
  every modified lab's `README.md`/`AGENTS.md` still matches actual directories, flags, and commands.

## Security, Artifacts & Repository Skills

- **Never commit runtime state, binaries, or secrets**: `.env*`, `.secrect_key`, `.local/`, `.venv/`,
  `target/`, `build*/`, SQLite/model weights, IDE state (`.obsidian/`, `.vscode/`), and packaged
  installers must stay untracked. New labs write all runtime outputs under `.local/`.
- **One `AGENTS.md` per lab/module**: do not add root `TEAMS.md` or duplicate `RULES.md` / `TODOS.md`.
- **Retired roots**: former `docs/books/` (76 files) and migrated apps ([README.md](README.md#migrated-projects))
  are retired without stubs; do not recreate them in `xlab`.
- **Repo-local skills (`.ai/skills/`)**: invoke when matching a task —
  [`new-lab`](.ai/skills/new-lab/SKILL.md),
  [`lab-quality-audit`](.ai/skills/lab-quality-audit/SKILL.md),
  [`tier-promotion`](.ai/skills/tier-promotion/SKILL.md).
