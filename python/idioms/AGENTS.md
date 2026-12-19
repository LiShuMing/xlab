# python/idioms — Agent Guidelines

Canonical rules: [RULES.md](../../RULES.md), [AGENTS.md](../../AGENTS.md), and [python/AGENTS.md](../AGENTS.md).

## Invariants

- **Pure Python 3.11+ stdlib**: zero third-party dependencies in `pyproject.toml`.
- **Strict formatting**: must pass `ruff check python/idioms` and `ruff format --check python/idioms`.
- **Deterministic tests**: all `unittest` / `IsolatedAsyncioTestCase` suites run offline
  without wall-clock `sleep` assertions or network access.
- **Rosetta parity**: `py_idioms.typing_protocols.fold_expr` must preserve `UnboundVarError`
  on `0 * missing`, matching `ocaml/`, `lean4/`, `go/golab/`, `typescript/`, and `rust/rlab/`.
