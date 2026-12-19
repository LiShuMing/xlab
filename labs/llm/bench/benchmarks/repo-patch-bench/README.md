# Multi-File Repository Patch Benchmark (`repo-patch-bench`)

Self-contained mini-repository bugfix tasks executed via `llm-bench repo-patch`.
Each task provides:

- `fixtures/<task>/src/` — multi-file Python codebase with coupled cross-file bugs.
- `fixtures/<task>/tests_visible/` — visible regression tests available to the agent.
- `fixtures/<task>/tests_holdout/` — hidden edge-case & invariant tests executed ONLY
  after the agent finishes (never copied into the agent workspace).
