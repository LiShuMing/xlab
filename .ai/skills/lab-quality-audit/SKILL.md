---
name: lab-quality-audit
description: Audit an existing labs/<topic>/ module for architectural layering, offline test determinism, dependency hygiene, reuse discipline, and documentation drift.
---

# Auditing an `xlab` Lab

Use this checklist when reviewing a lab PR or raising an existing lab's engineering quality.

## 1. Load Contract & Evidence

```bash
python3 tools/lab.py info <topic>
```

Read `labs/<topic>/AGENTS.md`, `labs/<topic>/README.md`, and the `[labs.<topic>]` entry in
`tools/modules.toml`. Never report a finding without checking the actual source files.

## 2. Six Audit Dimensions

1. **Architecture & Layering**:
   - Are responsibilities split cleanly (domain/model <- engine/adapter <- CLI/report)?
   - Should `layers` and `forbidden_imports` be added to `tools/modules.toml` so `test_lab_contracts.py` guards them permanently?
   - Any cross-lab or sibling-language coupling? Any duplicated code that belongs in `norma` or `labs/libs/`?
2. **Offline Determinism & Safety**:
   - Does `python3 tools/lab.py test <topic>` run with zero network, zero `$HOME/.env` reads, and zero mutations outside temp dirs / `.local/`?
   - Are there `sleep`-then-assert flakiness hazards, wildcard socket binds (`0.0.0.0`), or bare `except:` blocks?
3. **Code Quality & Minimal Surface**:
   - Are defaults resolved explicitly at boundaries (`resolve(req) -> Spec`) rather than hidden deep in execution paths?
   - Are there dead wrappers, dual-track fallbacks, uncalled flags, or speculative abstractions?
   - Does static lint/formatting pass (`python3 tools/lab.py lint <topic>`)?
4. **Testing Signal-to-Noise**:
   - Do tests verify observable behavior and failure/boundary paths rather than mirroring private internals?
   - Are benchmarks kept separate from unit tests?
5. **Runtime Hygiene**:
   - Are `.venv/`, `.local/`, SQLite/DBs, weights, logs, and build outputs strictly gitignored and untracked?
6. **Documentation Freshness**:
   - Does `AGENTS.md` stay <= 150 lines with no stale directory tree, outdated commands, or mixed-in TODO lists?
   - Do `README.md`, `labs/README.md`, `PROJECTS.md`, and `tools/modules.toml` agree?

## 3. Output Format

Group findings strictly by severity with exact `file:line` references and concrete fixes:
- **Must-fix**: correctness bugs, layer/isolation violations, security/credential leaks, flaky or network-dependent default tests.
- **Suggestion**: maintainability, missing `layers` guard, reuse opportunities (`norma`/`labs/libs`), missing edge-case tests.
- **Nit**: wording, minor naming, formatting polish.

Always separate `passed`, `failed`, `skipped`, `blocked`, and `never-run` checks honestly.
