# Vela optimizer tutorial

A small Python relational-algebra planner comparing two learning-oriented search
strategies. This is a planning simulator, not a SQL executor or a production
implementation of Calcite/Cascades. Python 3.10+ is required.

## Run and test

From the xlab repository root:

```sh
cd labs/query-optimizer
python cli.py list
python cli.py run volcano two-table-join
python cli.py run cascades two-table-join
python cli.py compare --all
python cli.py explain cascades two-table-join
python cli.py reorder four-table-chain
python cli.py prune-compare two-table-join
python -m unittest discover -s tests -v
```

These commands need only the Python standard library. Imports use this directory
as the Python import root: shared algebra is `optimizer.model`, planners are
`volcano.planner` and `cascades.planner`. These source-tree commands need no build step. Install the package to use the
console command from any directory:

```sh
# From the xlab repository root
python -m pip install -e './labs/query-optimizer[cli]'
vela-optimizer compare --all
```

The `cli` extra adds SQLGlot; omit it for a stdlib-only runtime. Rich is not used.

SQL parsing is optional:

```sh
python -m pip install -r requirements-sql.txt
python cli.py sql "SELECT o.o_orderkey FROM orders o JOIN customer c ON o.o_custkey = c.c_custkey"
python -m unittest discover -s tests -v
```

Without SQLGlot, the SQL tests are explicitly skipped; core optimizer tests still
run. SQL commands report the missing dependency. SQLGlot is isolated from the
stdlib-only example path.

## Layout

- `optimizer/model.py`: algebra nodes, traits, structural identity, cost tuple
- `optimizer/rules.py`: implementation and conservative rewrite rules
- `optimizer/cost.py`: exact costs under the illustrative cost model
- `optimizer/predicates.py`: conservative qualified-reference recognition
- `optimizer/join_reorder.py`: separate exhaustive subset DP demonstrator
- `optimizer/sql_parser.py`: optional SQLGlot conversion
- `volcano/planner.py`: bottom-up registration and priority/FIFO rule queue
- `cascades/planner.py`: groups and recursive optimization tasks
- `compare/engine.py`: recursive plan and cost comparison
- `examples/`, `tests/`: executable examples and regression tests

## Semantics and limits

Both planners preserve filter predicates, project expressions and aggregate
functions. Memo identity includes inputs and operator attributes; generated rule
alternatives are registered as equivalent to the matched expression. Logical
and physical nodes are separate alternatives. Derived row counts are recomputed
when inputs change. Plan comparison checks the entire physical tree, so alternate
join orientations can legitimately report different plans.

The cost model is intentionally illustrative: a lexicographic tuple of summed
row estimates, CPU and IO, not calibrated runtime. Filter CPU reflects input
rows examined. Physical aggregate cost reflects input processing. A global
aggregate estimates one output row even on empty input. Reported best cost is
the selected root plan's recursive cost.

Cascades prunes only fully implemented alternatives whose exact modeled cost is
no better than a known physical candidate. The generic lower bound is zero;
there is no claim of effective speculative lower-bound pruning. Pass
`enable_pruning=False` to disable candidate pruning. The comparison command
actually toggles this flag. Neither planner claims a globally optimal result
outside its deliberately limited rule search space.

Filter pushdown recognizes only qualified references belonging entirely to one
inner-join input. Unknown, unqualified, volatile/function, or ambiguous
expressions stay above the join. The default rules keep a distinct filter
operator instead of fusing it into a hash join. Outer joins are rejected.

The separate join reorderer enumerates every unordered bipartition of each
subset and both build/probe orientations. Every crossing edge is conjoined;
selectivities multiply. Disconnected subsets use a cross join. Complexity is
O(3^N), so use small examples. Its extraction helper accepts only bare inner-join
trees over distinct relation names/aliases with provable two-relation predicates.
It rejects filters, projections, aggregates, repeated unaliased relations and
ambiguous/multi-relation predicates rather than dropping them. Consequently
`reorder` intentionally rejects some richer examples accepted by the planners.

The optional SQL converter supports base tables/aliases, SELECT projections,
INNER/CROSS JOIN, WHERE, and simple GROUP BY/aggregates. It preserves the
full ON expression and SELECT aliases. ORDER BY, LIMIT/OFFSET, DISTINCT, outer
joins, USING/NATURAL joins, HAVING, CTEs, subqueries and window functions are rejected
because the algebra does not implement their semantics. TPC-H text is teaching
input, not evidence of full TPC-H support; unsupported queries report errors.

## Extending

Add node attributes to structural identity when adding operators. Add explicit
physical cost handling, a preserving implementation rule, and regression tests.
Do not silently ignore unsupported SQL clauses. New rewrite rules must preserve
all predicates and input relations; add both an identity regression and a
semantic counterexample. Prove a lower bound admissible before using it to prune
unimplemented alternatives.

DP extraction returns Relation records containing base-table names, row counts,
and optional aliases. JoinReorderer also accepts the original name-to-count input
for unaliased scans. Relation identity and predicate qualifiers survive reordering.


`CascadesPlanner(cost_fn=...)` accepts a recursive physical-tree cost function.
Custom extensions can supply `Cost(..., objective=...)` for a weighted objective;
the default lexicographic model remains unchanged. Custom speculative bounds
are zero. Nodes expose a hashable `semantic_key` for structured operator identity;
new attributes must be represented there. `Convention.DBSP` is used by the
independent [DBSP verifier](https://github.com/LiShuMing/vela/blob/8209b73480508977911c5463d080b3cf825e323e/dbsp/README.md), which lowers bound nodes and tests
both circuit results and deltas against DuckDB. Installing the planner alone
does not install or enable that executor.

Imported from Vela revision `8209b73480508977911c5463d080b3cf825e323e` (original directory `optimizer`).
