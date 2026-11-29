# DBSP verification guide

Follow the root guide and README. `vela-dbsp` / `vela_dbsp` is the installed
integration package; `vela-optimizer` is an independently installed planner package.
Use relative imports inside this package. Do not add `prototype/` to `sys.path` in
integration commands: that shadows the public `optimizer` package.

The original Stream algebra and its pytest examples live in the sibling `dbsp/`
lab. Legacy operator tests and SQLite experiments live in `prototype/`, whose `ivm`,
`relational`, `backend` and `optimizer` aliases re-export the live package
implementations so the frozen flat imports stay runnable. Their original blob
identities are recorded in `provenance.json`. They are not DuckDB/Iceberg
acceptance evidence.

Sources are grouped by responsibility along the compilation flow: `core/`
(relational IR, circuit primitives, value encodings), `frontend/` (SQL text,
binding, types, evaluation), `engine/` (operators and IR compilation), `planner/`
(rule and Cascades planning), `verify/` (workloads, Iceberg sources, runner,
publication) and `tpc/`. The package root keeps only entry points and facades
(`cli.py`, `duckdb_frontend.py`, `run_sql.py`). Put new modules in the matching
directory instead of the root, and keep imports pointing down that flow.

Run the integration tests in a separate interpreter invocation from legacy
test discovery, and test the installed CLI outside the repository. Preserve
source multiplicity, aliases, NULLs, bound types and simultaneous table epochs.
Every optimized source delta must match independent fixed-snapshot scans;
every circuit result and signed delta must match original SQL in DuckDB.

Generated catalogs, snapshots, reports and virtual environments stay outside
Git. Source fixtures must be synthetic. Never auto-discover external TPC/source
checkouts. Reject unsupported SQL, types, delete encodings and broken ancestry.
Keep cold reconstruction separate from persistent operator checkpoints.

Apply the root Google-inspired readability rules to the current integration.
Keep SQL text normalization, query/scalar binding, type inference and incremental
evaluation in modules with explicit dependencies. Query compilation owns its
fresh column identities; nested binders must share that allocator without global
mutable state. Keep `duckdb_frontend` imports compatible when extracting helpers.
Compare plans/types/rejections as well as DuckDB results and signed deltas after
a frontend refactor. Do not apply a formatting sweep to preserved prototypes.

Do not spawn agents. Record actual dependency versions and process exits;
commit/publish only within the root guide's established task authorization.
