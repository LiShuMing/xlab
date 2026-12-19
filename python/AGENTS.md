# python — Agent Guidelines

Canonical rules: [RULES.md](../RULES.md) and root [AGENTS.md](../AGENTS.md).

## Directory Boundaries

- **Active**: `idioms/` (Tier 2 stdlib idioms), `projects/py-toydb/` (Tier 1),
  `projects/strata-review/` (Tier 2).
- **Archive (Tier 4)**: `pylab/` and `tools/` — keep untouched unless explicitly requested.
- **Topic labs**: systems/AI/optimizer experiments belong in `labs/<topic>/`, not `python/`.

## Non-Negotiable Invariants

- **Minimum runtime**: Python 3.11+ (`target-version = "py311"` in root `ruff.toml`).
- **Formatting & lint**: all code in `idioms/` and `projects/strata-review/` must pass
  `ruff check` and `ruff format --check`.
- **No bare `except:`**: always name specific exceptions; never swallow errors silently.
- **Offline deterministic tests**: `python/idioms` stays stdlib-only and runnable with
  plain `python3 -m unittest` (no virtualenv or network required).
- **Runtime state**: keep `.venv/`, `.pytest_cache/`, `__pycache__/`, and `.local/` untracked.

## Commands

```bash
make -C python doctor
make -C python test-idioms
make -C python lint
```
