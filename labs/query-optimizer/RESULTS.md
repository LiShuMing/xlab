# Query Optimizer Benchmark Results

> Hardware profile: x86_64 Intel Xeon Platinum 8163 (48C/96T), Python 3.11.7 (`python3 tools/lab.py bench query-optimizer`).
> Raw `bench-report-v1.1` JSON artifacts live under `.local/runs/<run_id>/` and longitudinal summaries append to `.local/ledger.jsonl`.

## Volcano vs Upgraded Cascades vs DP JoinReorderer (`quick` suite, `include_associate=True`)

| Workload | Volcano (ms) | Cascades (ms) | Speedup | Memo Groups / Dedup | LB Prunings | Best Cost (rows) | DP Match |
| --- | ---: | ---: | ---: | --- | ---: | ---: | --- |
| `three-table-join` | 23.25 | **9.14** | **2.54x** | 9 / 11 | 17 | 81,700 | — |
| `star-schema` | 142.82 | **47.87** | **2.98x** | 22 / 86 | 78 | **106,946.5** (vs Volcano 109,666.5) | — |
| `four-table-chain` | 37.45 | **16.79** | **2.23x** | 10 / 21 | 32 | 101,121,100 | — |
| `chain_n3` | 13.06 | **4.45** | **2.94x** | 6 / 3 | 9 | 500,211,000 | Exact |
| `chain_n4` | 37.97 | **12.58** | **3.02x** | 10 / 21 | 26 | 25,005,612,000 | Exact |
| `star_n4` | 24.11 | **14.00** | **1.72x** | 11 / 21 | 34 | 5,790,000 | Exact |
| **Total (13 cases)** | **310.15** | **124.43** | **2.49x** | **167 dedup hits** | **222** | **13/13 prune-exact** | **6/6 exact** |

## Key Engineering Improvements

1. **Group-ID Structural Memo Deduplication**: Keys `GroupExpression` by `(op, attrs, traits, impl, child_group_ids)` instead of concrete subtrees / Python `is`, eliminating exponential subtree blowup and achieving 167 dedup hits across the quick suite.
2. **Non-Destructive Child-Group Binding**: Clones `RelNode` on physical implementation passes instead of mutating logical Memo nodes in-place, fixing missed multi-level `FilterPushDown` (`star-schema` cost dropped from `180,805` → `106,946.5`, **-40.9%**).
3. **Admissible Lower Bounds & Top-Down Branch-and-Bound**: Real `get_lower_bound_cost()` (leaf scan lower bound + output cardinality) + `_subtract_budget()` propagation fires **222** pre-evaluation prunings with `13/13` exact optimality preservation.
4. **Semantically-Guarded `JoinAssociateRule` & Deterministic `RelSet` IDs**: Enables multi-way join associativity with strict predicate-scope guards while keeping Volcano `RelSet` IDs deterministic per planner instance.

## Verification

- `python3 tools/lab.py lint query-optimizer`: PASS (`ruff check` + `ruff format --check`)
- `python3 tools/lab.py test query-optimizer`: PASS (21 passed, 2 skipped due to optional `sqlglot`)
- `python3 tools/lab.py test ivm`: PASS (23/23 downstream regression tests)

## Reproduce & Compare

```bash
python3 tools/lab.py bench query-optimizer
python3 tools/lab.py diff query-optimizer --baseline <base.json> --candidate <cand.json>
cd labs/query-optimizer && python3 cli.py diff <base.json> <cand.json>
```
