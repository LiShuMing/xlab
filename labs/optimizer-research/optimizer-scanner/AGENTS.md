# Optimizer scanner guidance

Read this scope's README and the root guidance first. This research package is
independent of Vela's optimizer algorithms and the other research package. Keep
imports under `vela_optimizer_scanner`; do not restore generic `src` imports.

- Preserve source-scanning, task-queue, and comparison responsibilities. Do not
  replace original extractors with fabricated rule inventories or toy benchmarks.
- Never read live credentials or private source trees for tests. Require explicit
  source/output paths; never discover HOME/CWD dotenv files. Mock analysis must be
  opt-in, labeled, and review-needed. Missing client configuration must fail closed.
- A pattern, normalization match, or model confidence is not evidence of complete
  engine coverage, semantic equivalence, correctness, maturity, or measured speed.
  Mark unsupported template categories explicitly and propagate that to reports.
- Keep enumeration/cache serialization type-safe and metadata-preserving. Filtered
  queue operations must preserve other engines and unknown fields. Use atomic queue
  replacement and document single-writer operation. Exclude stale-source analyses.
- Keep configured paths relative to the supplied source root; reject traversal and
  symlink escapes. Do not silently change glob semantics or ignore invalid regexes.
- Package engine YAML and prompt text, and verify the installed CLI away from the
  checkout. `run.py` is a compatibility shim only. Keep dependency declarations in
  pyproject.toml, including optional live clients.
- Do not commit runtime data, JSONL, generated reports, caches, wheels, credentials,
  or package build artifacts. Historical DESIGN.md is a proposal, not a status report.
- Do not invent or restore a license grant without authorization.

Run nonempty `python -m pytest tests -q`, `ruff check .`, and
`ruff format --check .` after changes. Tests must block network and isolate HOME,
configuration and environment credentials. Include regressions for both engines
when changing queue logic and for cache restoration when changing task models.
Validate wheel installation, packaged configs/prompts, console and module entry
points from outside the repository. Report real-engine and live-API checks as
unexecuted unless expressly authorized and actually performed.
