# Optimizer evidence research

An independent, experimental Python library for collecting reviewable optimizer
source observations. It was migrated from xlab's `python/projects/py-optimizer1`
at `f3510a9d05848e02e01eb07dbf3d5b295522cabb`.

This is not Vela's executable optimizer. It does not execute queries, verify Java
semantics, benchmark engines, or establish engine feature support. No external
engine checkout or LLM account is required for the default workflow.

## Install and test

Python 3.10 or newer is required. From this directory:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q
ruff check .
ruff format --check .
```

The distribution is `vela-optimizer-evidence`; imports use only
`vela_optimizer_evidence`. Runtime dependencies are Pydantic 2 and HTTPX. The
`dev` extra includes pytest, Ruff, and the wheel-build frontend. The `test` extra
is also available. There are no dependencies on Vela's `optimizer`, `volcano`, or
`cascades` imports. No license grant was present in the selected upstream project;
this migration does not assign one.

## Explicit offline analysis

`--source-root` is the exact Java subtree you want scanned, not an engine name or
an automatically discovered checkout. `--engine` is merely a label supplied by
you. Both input and output are required. Choose a new or empty output directory
outside, and not containing, the source tree:

```sh
vela-optimizer-evidence --engine Example \
  --source-root /absolute/path/to/optimizer-java \
  --output /absolute/path/to/new-analysis
vela-optimizer-evidence-report \
  --input /absolute/path/to/new-analysis/analysis.json \
  --output /absolute/path/to/new-report.md
```

The commands work after installation from any working directory. The scripts
`run_analysis.py`, `generate_reports.py`, `generate_detailed_reports.py`, and
`generate_comprehensive_reports.py` remain compatibility filenames. They use the
new explicit arguments above. Their former private paths, default output paths,
engine narratives, and algebra/SQL fabrication templates are not supported.

`analysis.json` contains a versioned envelope, user-supplied engine label, resolved
source root, initial source inventory with SHA-256 digests, lexical name matches,
scan errors, agent artifact paths, and limitations. A digest fingerprints the exact
bytes read for the inventory; it is not a repository revision or a statement that
an external engine was verified. Agent passes reread that selected tree, so keep
it unchanged during a run. Output includes the retained typed rule, property,
statistics, cost, observability, repository-map, and lifecycle artifacts.

Exit code 0 means the collection ran without recorded errors, not that semantic
claims were verified. Code 1 indicates recorded scan/agent errors. Invalid CLI
arguments, missing/empty roots, overlapping input/output, and nonempty output
produce code 2. Java file symlinks are not read. Invalid UTF-8 is reported, not
silently discarded. Empty and missing source roots produce no report.

## What the results mean

- Regexes identify candidate files and lexical text matches. Comments and strings
  can match; this is not a Java parser. Candidate counts are not engine rule counts.
- Offline rule implementation and dependency fields, property classification, and
  statistics granularity remain unknown. The source file is retained as a candidate
  reference. Dependency `null` means unknown, not false.
- Lifecycle generation returns an empty, explicitly unverified structure. It does
  not invent parsing/planning/execution phases for the engine label.
- Observability lexical matches are hints. Word co-occurrence does not establish
  memo-dump support; absent observations do not establish feature absence.
- Evidence records default to `verification_status="unverified"`. File paths and
  optional line references provided by an LLM are claims requiring independent
  review, not verified citations. `source_sha256` is optional for callers who have
  actually fingerprinted the referenced material.
- The original typed framework, rule, property, statistics/cost, extensibility,
  observability, and comparison schemas, lifecycle agent, verifiers, registry,
  comparison machinery, prompts, and tests are retained. `unknown` enum values
  and nullable dependency/support fields extend the original schemas.
- Engine presets are historical layout/classification hints. The CLI does not
  turn them into findings or infer capabilities from an engine's name.
- The legacy verifier checks structural completeness, such as the presence of
  evidence metadata and lifecycle fields. Its `passed` flag does not prove file
  existence, line accuracy, or semantic truth. Its output declares this scope.
- Comparison library APIs summarize caller-supplied typed analyses and can inherit
  their errors. They are not automatically invoked for unreviewed CLI candidates.
- The report command only renders the versioned file observations. It neither
  authenticates input JSON nor invents algebra, performance benefits, SQL examples,
  or engine-level factual conclusions.

## Optional LLM use

The default path never constructs an LLM client or reads a credential file. No
`.env` file is discovered in the checkout or home directory. When deliberately
using `--llm`, source snippets are sent to the configured OpenAI-compatible
service, and that service may charge for them. Obtain authorization for source
transmission and use an appropriate service before enabling it.

Supply `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, and optionally `LLM_TIMEOUT` in
the process environment, or name one specific env file:

```sh
vela-optimizer-evidence --engine Example \
  --source-root /absolute/path/to/optimizer-java \
  --output /absolute/path/to/new-llm-analysis \
  --llm --env-file /absolute/path/to/explicit-llm.env
```

`--env-file` requires `--llm`; missing files are errors. Env-file values override
matching process settings without mutating the process environment. The parser
supports plain `KEY=VALUE` and matching quotes, not shell expansion. API keys are
excluded from configuration serialization and repr. LLM outputs remain unverified;
manual review is always required. Live network/LLM execution is not part of the
migration validation.

## Validation and optional external sources

The normal test fixture isolates HOME, removes LLM settings, and fails on real
socket or DNS access. LLM tests use mocked HTTP responses; parser/miner/integration
coverage uses synthetic code or typed fixtures. The original scanner test that
silently returned without a private checkout now scans a temporary Java fixture.

Eleven retained external StarRocks tests require an explicit source checkout:

```sh
VELA_TEST_STARROCKS_ROOT=/absolute/path/to/starrocks python -m pytest -q
```

They skip when no root is supplied and do not fetch anything. They were not run
against a real engine in this migration. These are optional layout/integration
checks, not guarantees about current StarRocks versions.

To verify a non-editable install separately:

```sh
python -m build --wheel --outdir /tmp/evidence-wheels
python -m venv /tmp/evidence-installed
/tmp/evidence-installed/bin/python -m pip install /tmp/evidence-wheels/*.whl
cd /tmp
/tmp/evidence-installed/bin/vela-optimizer-evidence --help
```

See [migration transformations](MIGRATION.md) and the machine-readable
[MIGRATION.json](MIGRATION.json) for retained/excluded source mapping. `DESIGN.md`,
`CHANGES_LOG.md`, and `docs/superpowers/` are historical plans and records, clearly
marked as such; their assertions are not validation results.
