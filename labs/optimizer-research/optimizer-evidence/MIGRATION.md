# Source mapping and transformation record

Source: `LiShuMing/xlab`, commit `f3510a9d05848e02e01eb07dbf3d5b295522cabb`,
`python/projects/py-optimizer1`. Parent migration work verified the fetched source
blobs against that live tree. This module does not assign a license.

## Retained

- `optimizer_analysis/**` maps to `vela_optimizer_evidence/**`, except its runtime
  artifact directory. All internal/test imports use the descriptive new namespace.
- All original test functions remain. Typed evidence, framework, rules, properties,
  statistics/cost, observability, comparison and extensibility models, prompts,
  repository mapping, lifecycle, miners, verifiers, registry and comparison APIs
  are retained. Formatting/import cleanup follows the root Ruff policy.
- DESIGN.md, CHANGES_LOG.md, and design plans under docs/superpowers remain with
  prominent historical-status warnings and portable placeholder paths. Current
  USAGE and IMPLEMENTATION documentation supersede unsafe/stale instructions.

## Excluded before any publication

- Every `analysis_output/**` generated report, including fabricated/unreviewed
  engine comparisons, Chinese detailed reports, and comprehensive reports.
- `optimizer_analysis/artifacts/**`, including the tracked `.gitkeep`: runtime
  outputs have no place in an installable package.
- Caches, compiled Python, virtual environments, build/egg metadata and generated
  reports. The original report-template bodies are not preserved in this target.

## Behavior repairs

- `run_analysis.py` is a compatibility shim to the new installed CLI. Source root,
  engine label, and output are required. Old private root discovery, implicit output,
  multiple preset assumptions, and automatic comparison of incompatible agent
  result dictionaries were removed.
- `generate_reports.py` mixed source scanning with fixed engine-architecture and
  capability prose. `generate_detailed_reports.py` assigned algebra/SQL/benefits by
  rule-name templates. `generate_comprehensive_reports.py` used model/template
  narratives without validated source grounding. All three are now shims to one
  evidence-only, explicitly named input/output renderer; none of their unsupported
  factual templates are executable or shipped here.
- Added install metadata, two console commands, README, module AGENTS, ignore rules,
  and a versioned initial source inventory with exact-byte SHA-256 fingerprints.
- Config only reads the process environment or a specifically named file. It never
  discovers home `.env`, mutates environment values, or serializes/reprs the key.
- Offline lifecycle phases/boundaries are empty/unknown. Candidate rule dependencies
  and implementation type, property type, statistics granularity, and observability
  support fields do not pretend to establish engine semantics. Source candidate
  references are retained and evidence defaults to unverified. Optional LLM results
  require manual review too. Verifier output declares structural-only scope.
- Scans reject blank roots, use stable ordering and strict UTF-8, and skip Java file
  symlinks/out-of-root paths. CLI rejects stale output and overlapping source/output.
- Original live-secret/network test setup now uses explicit temporary config and
  mocked HTTP. Every ordinary test has isolated HOME and blocked sockets/DNS.
  One silently passing private-root scanner test now uses a synthetic Java tree.
  Eleven optional real-engine tests require `VELA_TEST_STARROCKS_ROOT` and otherwise
  explicitly skip. New tests cover offline output honesty, malformed/missing inputs,
  provenance, env isolation, unsafe path handling, and evidence-only reports.

Machine-readable per-source mapping/exclusions are in MIGRATION.json. Validation
uses synthetic data; no actual engine capabilities or live LLM analysis are claimed.

## Executed validation (2026-10-14)

- All 327 original test functions retained (AST name/path comparison); 11 added.
- Python 3.13.5, pytest 8.4.2, Pydantic 2.12.3, HTTPX 0.28.1: 327 passed and
  11 explicitly skipped external-source tests. Repeated against the non-editable
  wheel from `/tmp` with pytest importlib mode, without checkout import injection.
- Ruff 0.17.0 check and format check pass under the root E4/E7/E9/F/I/UP policy.
- Non-editable wheel built and installed into a separate environment. From outside
  the checkout, both installed CLI commands completed an actual synthetic scan
  and report with HOME isolated and socket/DNS access denied. Imports resolved
  to site-packages. No live LLM request or private engine source was used.
- Initial offline dependency resolution for Python 3.12 was blocked because the
  cache lacked that interpreter's Pydantic core wheel. Validation used the cached
  Python 3.13 dependencies instead; this is not a Python 3.12 execution claim.
