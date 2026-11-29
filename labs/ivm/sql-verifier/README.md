# DBSP end-to-end verification

DBSP (Database Stream Processor) represents changes as rows with signed integer
weights. `vela-dbsp` verifies the existing incremental operators against original
SQL executed independently by DuckDB. It plans each query with
`cascades.planner.CascadesPlanner` from the installed `vela-optimizer` package.
This is an educational, local single-writer verifier, independent of VelaDB.

## Install and run

Use Python 3.11 or 3.12 in a virtual environment. Python's SQLite must be new
enough for SQLAlchemy/PyIceberg (the tested interpreter has SQLite 3.41.2).
From the xlab repository root:

```sh
python -m pip install --require-hashes -r labs/ivm/sql-verifier/requirements.lock
python -m pip install --no-deps --no-build-isolation ./labs/query-optimizer ./labs/ivm/sql-verifier
vela-dbsp verify --case labs/ivm/sql-verifier/cases/revenue.json --output /tmp/vela-dbsp-revenue
# Restart: loads the committed operator trace checkpoint with zero source replay.
vela-dbsp verify --case labs/ivm/sql-verifier/cases/revenue.json --output /tmp/vela-dbsp-revenue
# Text EXPLAIN for incremental plans (supports --case, --schema, or --preset tpch|tpcds):
vela-dbsp explain --case labs/ivm/sql-verifier/cases/revenue.json
vela-dbsp explain --sql labs/ivm/sql-verifier/tests/fixtures/top_customers.sql --preset tpch
```

Both distributions are built from this xlab checkout. The planner dependency is
`vela-optimizer==0.1.0`; its public imports are `cascades` and `optimizer`.
The verifier uses its own SQLGlot binder and incremental circuits. See the
[IVM topic](../README.md) for the Python and Rust experiments.

Archived text `EXPLAIN` trees for the repository's TPC-H queries (`Q01`–`Q22`)
and representative TPC-DS patterns live in
[TPC incremental plans](docs/tpc-incremental-plans.md)
([design 0019](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0019-dbsp-plan-explain.md)).

The first run creates real Iceberg v2 tables, six snapshot vectors, and verifies
all six epochs. The second runs zero new epochs and retains the commit ID.
Use a fresh output directory for changed SQL, workload, versions or implementation.
An interrupted source preparation is retained for inspection and requires a new
output directory; recovery applies after source preparation is complete.
The packaged fixture can also be found with `importlib.resources.files("vela_dbsp")
/ "cases" / "revenue.json"` when running outside the checkout.

The locked runtime versions are DuckDB 1.1.3, PyIceberg 0.8.1, PyArrow 14.0.2,
NumPy 1.26.4 and SQLGlot 25.34.1. SQLite stores catalog metadata only.
The lock includes development/build dependencies and hashes; it does not download
or vendor private datasets or source trees. Build both local wheels to distribute
this integration together with its planner.

## What is verified

SQLGlot binds the typed SQL subset into structured relational nodes. Cascades
searches predicate/projection normalization, bounded inner-join reordering
(connected subset DP up to 7 leaves per component with deterministic connected
greedy fallback beyond that), nested-loop/indexed join choices, and physical
aggregate implementations (`retractable_exact`, `retractable_extrema`,
`group_rescan`), using an algorithm-aware estimated initial/maintenance/state
objective. The estimate is work, not measured time. The original nested-loop
circuit and selected circuit receive the same whole multitable epoch.

PyIceberg creates append and Copy-on-Write updates. `snapshot` mode differences
full pinned snapshot scans; `files` mode reads added/removed Parquet files, including
content-equivalent rewrites whose net row delta is zero. Each source delta is
compared with independent snapshot scans and independently generated source state.
Both circuits' full result bags and signed output deltas must equal DuckDB's
original SQL results on explicitly typed inputs. Arrow inputs are materialized
in DuckDB temporary tables before executing original SQL: DuckDB 1.1.3 with
Arrow 14 decimal predicate pushdown can otherwise drop qualifying rows.
Materialization is included in the reference loading time. Duplicate rows and NULLs
are retained. DuckDB uses one thread.

The output directory contains:

- `source/`: local catalog, warehouse, source identities and pinned vectors.
- `NNNNN-<identity>.arrow`, `.trace.json` and `.arrow.json`: immutable results,
  persistent operator traces and epoch reports.
- `committed.json`: fsynced, atomically replaced pointer with checksums and identity.
- `verification.json`: latest invocation's timings, selected plan and versions.

Readers follow `committed.json`; candidate files alone are not committed results.
Results use explicit ordered columns and exact decimal256 storage for DuckDB's
128-bit SUM. A process lock excludes concurrent writers. Restart loads the
committed operator trace checkpoint (`vela-dbsp-trace-v1`) directly without
replaying source snapshots (`resumed_from_checkpoint: true`,
`replayed_source_rows: 0`), validates every header/topology field, and checks
restored circuit states against the committed Arrow result. Pass
`--resume-mode replay` to run the reference cold-replay path explicitly.
Orphaned candidates and historical source/trace files are retained, not
automatically deleted. Fault tests terminate actual subprocesses at
computation/trace/publication boundaries.

Reports separate source extraction/validation, DuckDB loading/query, original and
selected operator time, publication, compilation and cold reconstruction.
Physical file counters measure the file path; full-scan byte counts are unknown.
The latest invocation report includes publication/total time; immutable epoch
reports are written before publication finishes. Source fixture preparation is
outside these per-epoch timings. Full validation scans and full output writing
remain part of this verifier. No end-to-end speedup or performance matrix is claimed.

## Supported contract

Source types are BIGINT, VARCHAR, BOOLEAN, DATE, DECIMAL(p,s) and NULL.
INTEGER/TEXT are compatibility spellings; omitted declarations default to BIGINT.
DATE uses year-month-day strings; decimal values use exact strings/integers with
precision up to 38 and no scale loss. Floating point source data remains rejected.

The typed frontend supports:

- Projections, filters, CASE, COALESCE/NULLIF, constant-list IN/NOT IN, BETWEEN,
  LIKE, SUBSTRING, concatenation, LOWER/UPPER/LENGTH, ABS, ROUND and date EXTRACT.
  CASE and COALESCE evaluate only the selected branch and bind a common type.
- Checked numeric +, -, *, finite DOUBLE division, explicit supported casts,
  DATE constants and constant day/month/year intervals. Integer SUM uses signed
  128-bit bounds; decimal arithmetic binds widths on empty DuckDB columns and
  executes independently with Python Decimal. AVG returns DOUBLE. Nonfinite
  results remain explicitly rejected; comparisons use exact bags, without a
  floating-point tolerance that could hide mismatches.
- COUNT/SUM/AVG/MIN/MAX, single-argument DISTINCT and aggregate FILTER; GROUP BY
  expressions/aliases/positions and HAVING. ROLLUP/CUBE/GROUPING SETS expand to
  ordinary aggregates and UNION ALL, including GROUPING bits and real NULLs.
  Expansion is bounded to 64 sets.
- SELECT DISTINCT; positional UNION/INTERSECT/EXCEPT with ALL and distinct forms.
  Set inputs bind common output types before incremental multiplicity handling.
- Base tables, scoped nonrecursive CTEs with repeated references, derived tables,
  INNER/CROSS/LEFT/RIGHT/FULL/SEMI/ANTI joins, and predicate residuals in ON.
  Indexed joins retain changed-key partitions; non-equi joins use a nested-loop
  reference path. WHERE remains outside outer joins.
- WHERE conjunct IN/NOT IN subqueries, uncorrelated EXISTS and a bounded
  decorrelation of correlated EXISTS. NOT IN preserves NULL and empty-set
  semantics. Uncorrelated scalar subqueries produce NULL when empty and reject
  more than one row. Equality-correlated scalar global aggregates lower to inner
  grouping and left joins, including multiple expression keys, DISTINCT/FILTER
  and scalar expressions over aggregates. Missing groups preserve empty COUNT,
  SUM/AVG and CASE/COALESCE behavior; NULL equality keys do not match. Correlation
  must occur in top-level WHERE equality conjuncts. Correlated GROUP BY/HAVING,
  LIMIT, non-equality predicates and aggregate arguments referencing outer columns
  remain explicitly unsupported.
- ROW_NUMBER/RANK/DENSE_RANK and aggregate windows over retained partitions.
  Supported frames are full partition, or UNBOUNDED PRECEDING through CURRENT ROW
  in ROWS/RANGE mode. Default RANGE includes ordering peers. Bounded frames,
  named windows, window DISTINCT/FILTER and unsupported modifiers reject.
- Root ORDER BY selected expressions/aliases/positions with NULLS FIRST/LAST,
  literal LIMIT/OFFSET, and nested TopK membership. Boundary ties must still match
  DuckDB's chosen result membership; differences fail verification.

Use distinct output names/aliases. Computed unnamed columns use internal names;
the report retains original DuckDB display names and positional types. Column
identities remain scoped through CTE/derived boundaries. SQL text compatibility
quotes backtick identifiers and the legacy `returns` identifier; literal strings,
comments and dollar-quoted bodies are preserved. Reports retain both original
SQL identity and the SQL hash actually executed by DuckDB.

Recursive CTEs, arbitrary correlated subqueries, subquery predicates inside OR or
CASE, unrestricted functions/collations, unordered LIMIT and multiple statements
in one verification case remain unsupported. This is a growing tested SQL subset,
not complete SQL conformance. The historical prototype has a separate contract.

Iceberg is local v2 with stable schema and Copy-on-Write only; delete manifests,
missing snapshots, broken ancestry, UUID/schema changes and paths outside the
warehouse stop verification. There is no remote catalog, object-storage commit,
multi-writer service or snapshot expiry support.

The JSON-only runner keeps the old arguments, using DuckDB and Cascades now:

```sh
python labs/ivm/sql-verifier/run_sql.py --sql query.sql --input workload.json --output report.json --budget 2000
```

JSON uses `catalog: {table: [columns]}`, optional `types: {table: [types]}`,
`initial: {table: [[values]]}`, and `epochs: [{table: [{row: [values], weight: -1}]}]`.
An update is a retraction and insertion in the same epoch. Retraction underflow
is rejected. The Iceberg case adds `sql` (relative file), `read_mode` and optional
`rewrite_epochs` (zero-based epoch indices). Inputs are synthetic, no account needed.

## Tests and provenance

After installation, run in separate interpreters because the preserved prototype
imports its dependencies as flat modules and must not share the installed package's
module names:

```sh
python -m unittest discover -s labs/ivm/sql-verifier/tests -v
python -m unittest discover -s labs/ivm/sql-verifier/prototype -p 'test_*.py' -v
```

Integration coverage includes five SQL shapes, two seeds and 100 changes per seed
on actual Iceberg snapshots, independent file/snapshot deltas, Arrow batches of
1/2/7 rows, indexed-path work counters, overflow, zero optimization budget,
actual process exits, idempotent cold restart and corruption/source rejection.
`tests/` is the current DuckDB/Iceberg acceptance suite. Legacy operator/SQLite
experiments live in `prototype/` and are labelled historical in `VERIFICATION.md`;
their original staged blob identities are in `provenance.json`. `dbsp.py` and
`test_dbsp.py` are preserved in the [Stream algebra lab](../dbsp/).
External TPC fixtures require explicit `--asset-root` / `VELA_TPC_ASSET_ROOT` and
are never discovered from sibling checkouts. They are not official TPC validation.

Design and actual validation: [design 0005](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0005-dbsp-iceberg-e2e.md).

## Frontend module boundaries

`duckdb_frontend.py` retains `parse`, `Binder`, `integer`, `infer`, `types_of`,
`evaluate` and `make_evaluator` as compatible imports. Responsibilities are split
along the compilation flow:

| Module | Responsibility |
| --- | --- |
| `duckdb_frontend.py` | Normalize and parse exactly one query; expose the compatible entry points |
| `frontend/query_binder.py` | CTE/query recursion, set operations and compilation-local column identities |
| `frontend/select_binder.py` | One SELECT's source, subquery, join/filter, projection and ordering phases |
| `frontend/scalar_binder.py` | Resolve scalar/grouped columns and bind aggregates/windows |
| `frontend/grouping.py` | Bounded ROLLUP/CUBE/GROUPING SETS expansion without binding state |
| `frontend/expression_types.py` | Validate bound expression and relational output types |
| `frontend/expression_evaluator.py` | Independently evaluate typed expressions, preserving lazy branches |
| `frontend/sql_text.py` | Quote-compatible SQL text normalization and hashing input |

Each SELECT owns its scope and aggregate/window registries. Nested query blocks
share the parent compilation's fresh-name allocator; separate compilations share
no mutable binding state. Type/evaluation modules consume relational IR and do
not import SQL binders. The incremental operators and DuckDB oracle retain their
existing responsibilities. All extracted sources participate in the implementation
identity used to reject restart with changed code; use a fresh verification output
directory after changing implementations.

The root and module `AGENTS.md` record the Google-inspired readability/review
rules. Ruff remains the formatter, and the frozen prototype modules stay excluded
from it. Design and compatibility validation:
[design 0008](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0008-dbsp-frontend-refactor.md).

## Module layout

Directories follow the compilation flow, from shared data model to end-to-end
runner. Imports point in one direction: `core` ← `frontend` ← `engine` ←
`planner` ← `verify`, with `tpc` on top of `cli`.

| Directory | Responsibility |
| --- | --- |
| `core/` | Relational IR, incremental circuit primitives, typed value and SQL literal encodings |
| `frontend/` | SQL text normalization, binding, type inference and independent evaluation |
| `engine/` | Operator implementations and relational-IR compilation |
| `planner/` | Rule normalization and the Cascades physical-planning adapter |
| `verify/` | Workloads, Iceberg sources, the reference DuckDB runner and result publication |
| `tpc/` | Explicit external TPC SQL audit and bounded-data validation |
| `prototype/` | Frozen historical prototype and its flat-import aliases; not packaged |
| `tests/` | Installed-package acceptance suite, including the `run_sql.py` subprocess contract |

The package root keeps only entry points and facades: `__init__.py`,
`__main__.py`, `cli.py` (`vela-dbsp`), `duckdb_frontend.py` (stable frontend
imports) and `run_sql.py` (JSON runner script). `implementation_identity` hashes
these modules by dotted name, so a changed layout rejects an existing committed
output: use a fresh verification directory. Design:
[design 0013](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0013-dbsp-module-layout.md).


## External TPC SQL validation

The external benchmark checkout is read only and must be named explicitly.
The verifier does not bundle the external TPC benchmark suite or generated data. Audit includes
TPC-H Q1–Q22 and TPC-DS 1g-directory Q1–Q99, preserving original SQL hashes and
unsupported reasons. Extra TPCH Q23 is a table sink and is outside the 22-query set.

```sh
vela-dbsp-tpc --asset-root "$TPC_ASSET_ROOT" --output /tmp/vela-tpc-run \
  --generated-tpch /tmp/tpch.duckdb --generated-tpcds /tmp/tpcds.duckdb
```

Use a new output directory for each benchmark run. The equivalent module entry
is `python -m vela_dbsp.tpc.tpc_validation`. `--epochs 14 --seeds 7,19` is the default.
The optional database arguments select existing DuckDB generator databases with
TPC tables in `main`. Prepare them explicitly with installed community extensions:

```python
import duckdb
for suite, call, sf, path in [
    ("tpch", "dbgen", 0.001, "/tmp/tpch.duckdb"),
    ("tpcds", "dsdgen", 0.01, "/tmp/tpcds.duckdb"),
]:
    with duckdb.connect(path, config={"threads": 1}) as connection:
        connection.execute("LOAD " + suite)  # Extensions must already be installed.
        connection.execute(f"CALL {call}(sf={sf})")
```

Default selection executes complete original TPCH Q2/Q3/Q5/Q6/Q10/Q17/Q20
and TPCDS Q3/Q42/Q52/Q55/Q96. Each uses two adversarial seeds and optionally a
generator sample. The original nine include 125 groups to cross LIMIT boundaries;
Q2/Q17/Q20 use small predicate-matching rows and targeted inner retractions. Every case runs real
Iceberg appends/COW/rewrite, both circuits, DuckDB full results/deltas and cold
restart. It never dispatches a handwritten query-specific circuit. Data factories
and bounded source sampling depend on query identity; planning does not.

TPCH Q6 uses all 6,005 lineitems at generator SF 0.001. Join samples cap selected
keys/facts (`--sample-rows 40`), then retain their referenced dimensions. Some
samples select qualifying joins; tiny TPCDS data may lack manufacturer 989 or
store name ese, so generated cases may be empty even when adversarial cases
change results. The report separates input row counts and case kind; bounded
samples are not an entire scale-factor database execution. Generator INTEGER keys
are losslessly declared BIGINT to match benchmark schemas. Maintenance epochs are
custom duplicate/delete/update/NULL/empty/restore changes, not official TPC refreshes.

`report.json` contains all 121 compiler results, executed cases, original SQL
hashes, versions and per-case evidence directories. `first-run.json` retains the
initial invocation before `verification.json` becomes a zero-epoch restart report.
Compiler acceptance alone is not an E2E pass. No standard TPC performance claim is made.
See [design 0006](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0006-dbsp-tpc-validation.md) for actual results.

### Extended SQL iteration

To audit the same 121 files and execute every compiler-accepted file against
bounded generator inputs, use the opt-in extended run:

```sh
vela-dbsp-tpc --asset-root "$TPC_ASSET_ROOT" --output /tmp/vela-tpc-extended \
  --generated-tpch /tmp/tpch.duckdb --generated-tpcds /tmp/tpcds.duckdb \
  --all-supported --sample-rows 8 --epochs 12 --budget 0
```

`--queries tpch_q1,tpcds_q7` restricts the extended run to named compiler-accepted
files. Default selection runs twelve witness-backed queries.
New flat inner-join queries select qualifying joined physical row identities,
bounded by `--sample-rows` join tuples and a five-second selection deadline.
Each selected physical source row is retained once, preserving real duplicates
without multiplying them by join fanout. CTEs, subqueries, outer joins and missing
qualifying rows use explicitly labelled `generator_prefix` fallback with a reason.
These bounded samples are not semantic branch-coverage proof. The original nine keep their adversarial
witnesses and bounded join sampling. Q2/Q17/Q20 add witnessed minimum replacement,
AVG threshold crossing and last qualifying SUM-match deletion; each targeted
transition must emit a delta or its case fails. Their generator inputs retain
labelled fallback when the sampling shape is unsupported. All cases compare original/selected full
bags and signed deltas, actual Iceberg file/snapshot differences and cold restart.
Runtime failures remain in the report and cause a nonzero CLI exit.

`--budget 0` disables normalization rewrites while retaining Cascades physical
implementation/cost selection, including indexed joins; both circuits still run.
It bounds this correctness experiment's planning work for large expanded queries.
`vela-dbsp verify` also accepts `--budget`. No planning or runtime speedup is claimed.
See [design 0007](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0007-dbsp-sql-semantics.md) for actual evidence and
remaining SQL gaps. Compilation acceptance alone remains separate from E2E.

Coverage fields separate `has_nonempty_result` (which includes COUNT=0),
`differs_from_empty_input` (bag differs from the actual all-empty lifecycle epoch),
and `has_output_changes` with `changed_maintenance_epochs`. Summary counts reflect
executed cases only. A one-row empty scalar aggregate does not by itself prove
an effective workload. See [design 0009](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0009-dbsp-effective-incremental.md).


### Retractable aggregate state

The selected circuit maintains retractable state for typed COUNT/SUM/AVG groups
(including DISTINCT and FILTER) and ordered MIN/MAX extrema over comparable
SQL types. DISTINCT retains value multiplicities so deleting one duplicate does
not remove a still-present value; MIN/MAX maintain a per-group multiplicity map
and lazy-deletion heap with tombstone compaction (`len(heap) <= 2*D + 64`).
Removing the last non-NULL value restores SQL NULL for SUM/AVG/MIN/MAX; global
empty COUNT remains zero. Checks apply to the consolidated epoch result. The
original circuit independently rescans retained groups, and both still compare
full bags and signed deltas with DuckDB.

`physical_nodes` identifies `retractable_exact`, `retractable_extrema`, and
`group_rescan` aggregates. `aggregate_argument_evaluations` counts argument
evaluations per changed distinct tuple; `aggregate_value_updates` includes
COUNT(*). These counters describe the retractable path only; reference
retained-row work is in `trace_rows_visited`. A thousand-row global group with
one deletion scans 999 retained rows on the reference path and zero on the
retractable path (both for exact sums and for MIN/MAX). This is operator-work
evidence, not a measured end-to-end speedup: source validation and output
materialization still run.

Floating SUM/AVG, scalar cardinality checks, and untyped callers keep rescan
semantics. Window aggregates and TopK remain partition recomputation.

Source snapshot: Vela `d11f53bbf58b408d66c990c4f31cb76d16de1da8`, directory `dbsp/`.
