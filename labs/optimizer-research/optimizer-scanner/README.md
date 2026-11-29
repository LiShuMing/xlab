# Optimizer source scanner research

An independent source-scanning, task-queue, and model-assisted comparison experiment.
Imported from `LiShuMing/xlab`, `python/projects/py-optimizer2`, source commit
`f3510a9d05848e02e01eb07dbf3d5b295522cabb`. The import retains its language-specific
extractors, task models, prompt templates, engine configurations, analysis harness,
and name-comparison pipeline. It is separate from Vela's executable optimizer
algorithms and from the other research package.

The eight engine configurations are historical starting templates. They have not
been validated against live upstream source checkouts. Extracted candidates and
LLM text are research evidence for human review, not proof of optimizer coverage,
correctness, semantic equivalence, engine maturity, or measured performance.

## Install

Python 3.10+ is required. From this directory:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
vela-optimizer-scanner --help
```

The distribution is `vela-optimizer-scanner`, the import namespace is
`vela_optimizer_scanner`, and the console entry point is `vela-optimizer-scanner`.
`python run.py` remains a compatibility shim; `python -m vela_optimizer_scanner`
also works. Engine YAML and prompt files are packaged, so an installed command
works outside the checkout. Runtime dependencies are PyYAML, javalang, Pydantic,
pydantic-settings, and python-dotenv. Live analysis additionally requires
`python -m pip install -e '.[llm]'` for the OpenAI/Anthropic clients. The authoritative
dependency declarations are in `pyproject.toml`; `requirements.txt` installs the
base package.

## Explicit paths and configuration

Every command requires `--output-dir`. Enumeration also requires `--source-root`
and `--engines`; no user's checkout is assumed. Packaged paths are relative to
one engine's checkout root. Scan different engine checkouts with separate commands
into the same output directory. Use `--engines-dir /path/to/configs` for custom
`<engine_id>.yaml` files. Multiple engines in one command are useful only when the
selected configurations genuinely share a source root.

```sh
vela-optimizer-scanner enumerate --engines calcite \
  --source-root /path/to/calcite --output-dir /tmp/optimizer-research
vela-optimizer-scanner enumerate --engines postgres \
  --source-root /path/to/postgres --output-dir /tmp/optimizer-research
```

Each config needs `engine_id`, `display_name`, `version`, `language`,
`optimizer_framework`, `optimizer_root`, and a nonempty `patterns` mapping.
Supported category keys are `rbo_rules`, `cbo_rules`, `scalar_rules`, `post_opt`,
`properties`, and `statistics`. Active entries require a relative `glob` and the
scanner's extractor (`class_pattern`, `func_pattern`, or `dsl_rule_pattern`).
An unsupported entry must have an explicit `disabled_reason`. Invalid regexes,
unknown categories, missing roots, and source path/symlink escapes fail clearly.
Paths cannot be absolute or contain `..`. Globs preserve directory boundaries and
`**` recursion; `{cpp,h}` brace alternatives are expanded deterministically.

Enumeration writes `data/task_queue.json`, per-engine cached tasks, and scan
provenance under the selected output directory. Caches preserve category enums,
language, framework, DSL fields, scanner metadata, and priorities. The cache key
covers configuration, source root, matching files, and generated Go siblings;
new or changed matching files invalidate it. `--force-rescan` bypasses the cache.
Re-enumeration replaces that engine's candidate set and preserves analysis state
only when all analysis inputs are unchanged. A separate fingerprint covers the
configuration, source root/path/snippet, DSL, framework/language, and scanner metadata. Other engines' tasks remain untouched. Do not use multiple
writers against one output directory simultaneously.

## Offline pipeline

Enumeration, normalization, comparison, and reports require no network. Explicit
mock analysis exercises the pipeline without reading API configuration:

```sh
vela-optimizer-scanner analyze --engine calcite --mock \
  --output-dir /tmp/optimizer-research
vela-optimizer-scanner normalize --output-dir /tmp/optimizer-research
vela-optimizer-scanner compare --output-dir /tmp/optimizer-research
vela-optimizer-scanner report --output-dir /tmp/optimizer-research
```

Or run all stages for an explicitly supplied source tree:

```sh
vela-optimizer-scanner runall --engines calcite \
  --source-root /path/to/calcite --output-dir /tmp/optimizer-research --mock
```

Mock records carry `provenance.mode = "mock"`, `model_version = "mock-offline"`,
and `needs_review`; they never count as genuine engine analysis. Injected test
clients are similarly marked. No client/key/model silently falls back to mock.

## Optional live analysis

Running live analysis transmits selected source snippets and prompt context to the
configured API provider, can incur charges, and requires appropriate authorization
for those source files. It is not used by tests or by the migration verification.
Install `[llm]`, then supply process environment variables or a deliberately selected
dotenv file. No `.env` file is discovered from HOME, the working directory, or
`ENV_PATH`, and importing the package does not load credentials.

Relevant values are `LLM_API_KEY`, `LLM_MODEL`, `LLM_PROVIDER` (`openai` or
`anthropic`), `LLM_BASE_URL`, and `LLM_TIMEOUT`. No model identifier is invented as
a default. CLI `--model`, `--provider`, and `--base-url` override those settings.
Secrets should remain outside the repository; no CLI API-key argument is needed.

```sh
vela-optimizer-scanner analyze --engine calcite --max-tasks 5 \
  --env-file /path/to/explicit.env --output-dir /tmp/optimizer-research
```

Pending tasks run first; failed tasks are retried up to the queue retry limit.
`--no-resume` skips failed-task retries, and `--max-tasks 0` runs none. Completed
and review-needed tasks are not silently rerun. A filtered engine analysis updates
only that engine's tasks and retains unknown queue fields. Failed tasks cause a
nonzero CLI exit. All LLM responses are unverified hypotheses regardless of model
confidence; `done` means a response was saved, not independently validated.

## Outputs and interpretation

- `data/<engine>/<category>_rules.jsonl`: analysis records with model and provenance
- `data/canonical_name_map.json`: deterministic string normalization, not semantic alignment
- `data/diff_matrix.json`: observed name groups and engine presence; semantic equivalence is `null`
- `data/scoring.json`: observed-name coverage and mean model confidence only; no engine-quality ranking
- `report.md`: task inventory, analysis modes, skipped categories, config/input fingerprints,
  and SHA-256 hashes of report inputs

Repeated records are deduplicated by task ID and analysis time. When a task queue
exists, removed tasks and records from changed analysis inputs are excluded from
comparison/report analysis counts. Missing analysis files or a missing report
queue fail rather than printing a false success. Empty scans remain possible and
do not imply an engine has no optimizer rules.

## Extraction limits

The scanners are heuristics, not complete C/C++/Java/Go compilers. Java uses javalang
when enabled, with regex fallback for unsupported syntax; both paths apply the
configured class filter. C/C++ and DSL extraction use regexes and brace matching.
Comments, raw strings, macros, overloads, nested syntax, newer Java syntax, and
out-of-line definitions can cause incomplete or missed snippets. Duplicate task
IDs fail instead of overwriting candidates. Snippets use a rough 2,000-token
character cap. Registry metadata and most historical scanner hints are contextual
only; complete registry resolution, compiler/type analysis, and semantic validation
are not implemented. Optgen supports configured DSL rule categories and optional
generated-Go snippets, not general Go source analysis.

Java statistics entries now have named-class extractors. Unsupported template
categories are explicitly disabled and listed in reports:

- CockroachDB: post-opt, properties, statistics
- PostgreSQL: properties, statistics
- Columbia: scalar, post-opt, statistics
- GPDB/Orca: post-opt, statistics
- ClickHouse: properties, statistics

ClickHouse's template root is `src`, so `Processors/QueryPlan` and `Interpreters`
patterns share a valid root. Template version labels are not assertions about the
checkout passed to the CLI. Correct selectors for a real source revision still
require human review.

## Validate

```sh
python -m pytest tests -q
ruff check .
ruff format --check .
python -m pip wheel --no-deps . --wheel-dir /tmp/vela-scanner-wheels
```

The synthetic tests isolate HOME/config, clear model credentials, and block socket
connections. They cover Java AST/regex filters, C/C++/Optgen extraction, globs,
configuration/path failures, caching, two-engine queue preservation, explicit
environment loading, mocked/injected clients, comparison, and generated reports.
A wheel smoke test should install into a separate environment and run from outside
this checkout, including package-data-dependent enumeration and prompt loading.
Live API calls and scans of real upstream engine checkouts are deliberately untested.

## Migration and licensing

Source `src/` moved to `vela_optimizer_scanner/`, `engines/` moved into the package,
and the old CLI was repaired into `vela_optimizer_scanner/cli.py` with a root shim.
All original runtime `data/`, JSONL records, and generated `output/` reports were
excluded before any commit. The original Chinese [DESIGN.md](DESIGN.md) is retained
as a historical proposal, explicitly labeled as such, not an implementation claim.

The original README's unsupported MIT assertion was removed. This migration adds
no license grant. Consult the repository's provenance and licensing guidance before
redistribution.
