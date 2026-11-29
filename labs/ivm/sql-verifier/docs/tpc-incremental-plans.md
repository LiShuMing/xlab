# DBSP Incremental Plan Reference (TPC-H & Representative TPC-DS Patterns)

Generated directly by `vela-dbsp explain` (`planner/explain.py`, design
[0019](https://github.com/LiShuMing/vela/blob/d11f53bbf58b408d66c990c4f31cb76d16de1da8/docs/design/0019-dbsp-plan-explain.md)) using `CascadesPlanner`
(`Convention.DBSP`), `DBSPCostEstimator`, `JoinReorderRule` (`budget=2000`),
and built-in `tpch` / `tpcds` schema + illustrative `TableStats` presets.

> Note: Estimated work numbers (`rows`, `maint`, `state`, `score`) are heuristic
> logical work estimates from `DBSPCostEstimator`, not measured wall-clock
> milliseconds or official TPC certification. TPC-H plans below are compiled
> directly from the [archived Vela SQL fixtures](https://github.com/LiShuMing/vela/tree/d11f53bbf58b408d66c990c4f31cb76d16de1da8/backends/rust/veladb/bench/tpch). TPC-DS
> plans below use representative queries over the repository's TPC-DS schema
> preset (`planner/explain.py`) without bundling external benchmark assets.

## Reproduce a plan

From the xlab root, provide `TPCH_SQL_DIR` explicitly for the archived query files.
The bundled revenue case only needs the installed verifier and planner.

```sh
vela-dbsp explain --sql "$TPCH_SQL_DIR/q5.sql" --preset tpch
vela-dbsp explain --sql "$TPCH_SQL_DIR/q2.sql" --preset tpch --verbose
vela-dbsp explain --case labs/ivm/sql-verifier/cases/revenue.json
```

## TPC-H Q01–Q22 Compilation & Cascades Optimization Matrix

21 of 22 archived TPC-H queries compile, optimize through Cascades, and emit
incremental DBSP plans (`Q15` is explicitly rejected because the file contains
three statements: `CREATE VIEW`, `SELECT`, `DROP VIEW`).

| Query | Status | Memo Groups | Rewrites | Join Reorders | Aggregate Algorithms | Est. Work Score (`orig -> sel`) |
| --- | --- | ---: | ---: | ---: | --- | --- |
| Q01 | OK | 5 | 0 | 0 | `retractable_exact` | 195.70M -> 15.57M |
| Q02 | OK | 76 | 11 | 14 | `group_rescan, retractable_extrema` | 1924436858.49M -> 24.01M |
| Q03 | OK | 13 | 2 | 0 | `retractable_exact` | 11512598.75M -> 306.71M |
| Q04 | OK | 10 | 1 | 0 | `retractable_exact` | 3240963.43M -> 29.15M |
| Q05 | OK | 32 | 7 | 5 | `retractable_exact` | 11590443.12M -> 26.78M |
| Q06 | OK | 4 | 0 | 0 | `retractable_exact` | 14.98M -> 13.52M |
| Q07 | OK | 35 | 11 | 5 | `retractable_exact` | 12493449.09M -> 20.67M |
| Q08 | OK | 61 | 17 | 12 | `retractable_exact` | 14417040913.51M -> 25.70M |
| Q09 | OK | 37 | 6 | 5 | `retractable_exact` | 14410368127.69M -> 29.73M |
| Q10 | OK | 22 | 6 | 4 | `retractable_exact` | 11512931.26M -> 341.57M |
| Q11 | OK | 43 | 9 | 7 | `group_rescan, retractable_exact` | 28988.25M -> 21.40M |
| Q12 | OK | 8 | 1 | 0 | `retractable_exact` | 10803110.89M -> 15.59M |
| Q13 | OK | 9 | 1 | 0 | `retractable_exact` | 258887.87M -> 129.93M |
| Q14 | OK | 7 | 1 | 0 | `retractable_exact` | 1380415.68M -> 16.72M |
| Q15 | REJECT | - | - | - | - | `expected one query; split multiple statements explicitly` |
| Q16 | OK | 12 | 1 | 0 | `retractable_exact` | 187346.59M -> 3340.85M |
| Q17 | OK | 23 | 3 | 2 | `retractable_exact` | 3001068.81M -> 104.85M |
| Q18 | OK | 14 | 1 | 0 | `retractable_exact` | 15162627.97M -> 3858.01M |
| Q19 | OK | 7 | 1 | 1 | `retractable_exact` | 4200917.94M -> 1380346.89M |
| Q20 | OK | 36 | 4 | 2 | `retractable_exact` | 627658.22M -> 39.69M |
| Q21 | OK | 23 | 2 | 1 | `retractable_exact` | 76090396.57M -> 171.17M |
| Q22 | OK | 20 | 2 | 1 | `group_rescan, retractable_exact` | 270030.09M -> 9.71M |

## Selected TPC-H Incremental Plans

### TPC-H Q01 — Single-Table Filter + Grouped `retractable_exact`

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 5 groups | Rewrites: 0 | Join reorders: 0 | Aggregates: retractable_exact=1
Estimated work (not ms): original(boot=13.80M, maint=1.81M, state=9.60M, score=195.70M) -> selected(boot=13.80M, maint=13.8K, state=7.80M, score=15.57M)

Selected Incremental Plan:
RootOrderRender(order=[l_returnflag ASC NULLS LAST, l_linestatus ASC NULLS LAST])  [order_only]  est(rows=6, maint=13.8K, state=7.80M)
└─ IncrementalProject(cols=10: [l_returnflag, l_linestatus, sum_qty, sum_base_price, ...+6])  [stateless O(Δ)]  est(rows=6, maint=13.8K, state=7.80M)
   └─ RetractableAggregate[retractable_exact](group=[__q1_group_0, __q1_group_1], aggs=[SUM(__q2.l_quantity) AS __q3_agg, SUM(__q2.l_extendedprice) AS __q4_a...])  [state:group_accumulators O(Δ)]  est(rows=6, maint=13.8K, state=7.80M)
      └─ IncrementalFilter(pred=(__q2.l_shipdate <= TIMESTAMP '1998-09-02T00:00:00'))  [stateless O(Δ)]  est(rows=1.80M, maint=12.0K, state=7.80M)
         └─ SourceScan(lineitem AS __q2, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
```

### TPC-H Q02 — Correlated Scalar `MIN` (`retractable_extrema`) + 5-Table Join Reorder + TopK

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 76 groups | Rewrites: 11 | Join reorders: 14 | Aggregates: group_rescan=1, retractable_extrema=1
Estimated work (not ms): original(boot=1603556060.55M, maint=3208097.97M, state=1420018.22M, score=1924436858.49M) -> selected(boot=18.92M, maint=42.1K, state=17.65M, score=24.01M)

Selected Incremental Plan:
TopKPartitionRescan(limit=100, offset=0, order=[s_acctbal DESC NULLS LAST, n_name ASC NULLS LAST, s_name ASC NULLS LAST, ...+1])  [state:partition_trace]  est(rows=0.01, maint=42.1K, state=17.65M)
└─ IncrementalProject(cols=8: [s_acctbal, s_name, n_name, p_partkey, ...+4])  [stateless O(Δ)]  est(rows=0.01, maint=42.1K, state=17.65M)
   └─ IncrementalFilter(pred=((((__q2.p_size = 15) AND (__q2.p_type LIKE '%BRASS')) AND (__q6.r_name = 'EUROPE...)  [stateless O(Δ)]  est(rows=0.01, maint=42.1K, state=17.65M)
      └─ IncrementalJoin[left, indexed](keys=[__q2.p_partkey=__scalar__q7.key0])  [state:keyed_partition_rescan]  est(rows=800.0K, maint=37.6K, state=17.65M)
         ├─ IncrementalJoin[inner, nested_loop](cross)  [state:full_trace_scan O(Δ·N)]  est(rows=800.0K, maint=23.2K, state=11.85M)
         │  ├─ IncrementalJoin[inner, indexed](keys=[__q3.s_nationkey=__q5.n_nationkey])  [state:keyed_indexes O(Δ)]  est(rows=800.0K, maint=15.3K, state=9.43M)
         │  │  ├─ IncrementalProject(cols=21: [__q2.p_partkey, __q2.p_name, __q2.p_mfgr, __q2.p_brand, ...+17])  [stateless O(Δ)]  est(rows=800.0K, maint=10.2K, state=7.03M)
         │  │  │  └─ IncrementalJoin[inner, indexed](keys=[__q4.ps_suppkey=__q3.s_suppkey])  [state:keyed_indexes O(Δ)]  est(rows=800.0K, maint=8611, state=6.23M)
         │  │  │     ├─ IncrementalJoin[inner, indexed](keys=[__q2.p_partkey=__q4.ps_partkey])  [state:keyed_indexes O(Δ)]  est(rows=800.0K, maint=4200.40, state=3.80M)
         │  │  │     │  ├─ SourceScan(part AS __q2, cols=9)  [state:source_bag O(Δ)]  est(rows=200.0K, maint=100, state=200.0K)
         │  │  │     │  └─ SourceScan(partsupp AS __q4, cols=5)  [state:source_bag O(Δ)]  est(rows=800.0K, maint=800, state=800.0K)
         │  │  │     └─ SourceScan(supplier AS __q3, cols=7)  [state:source_bag O(Δ)]  est(rows=10.0K, maint=5, state=10.0K)
         │  │  └─ IncrementalJoin[inner, indexed](keys=[__q5.n_regionkey=__q6.r_regionkey])  [state:keyed_indexes O(Δ)]  est(rows=25, maint=0.02, state=115)
         │  │     ├─ SourceScan(nation AS __q5, cols=4)  [state:source_bag O(Δ)]  est(rows=25, maint=0.00, state=25)
         │  │     └─ SourceScan(region AS __q6, cols=3)  [state:source_bag O(Δ)]  est(rows=5, maint=0.00, state=5)
         │  └─ IncrementalProject(cols=1: [__scalar__q7.empty_value])  [stateless O(Δ)]  est(rows=1, maint=1605.00, state=820.1K)
         │     └─ RetractableAggregate[retractable_extrema](global, aggs=[MIN(__q15.ps_supplycost) AS __q19_agg])  [state:group_extrema_heap O(Δ log D)]  est(rows=1, maint=1605.00, state=820.1K)
         │        └─ IncrementalJoin[inner, nested_loop](cross)  [state:full_trace_scan O(Δ·N)]  est(rows=0, maint=1605.00, state=820.1K)
         │           ├─ IncrementalJoin[inner, nested_loop](cross)  [state:full_trace_scan O(Δ·N)]  est(rows=0, maint=1605.00, state=820.0K)
         │           │  ├─ IncrementalJoin[inner, nested_loop](cross)  [state:full_trace_scan O(Δ·N)]  est(rows=0, maint=1605, state=820.0K)
         │           │  │  ├─ IncrementalFilter(pred=FALSE)  [stateless O(Δ)]  est(rows=0, maint=1600, state=800.0K)
         │           │  │  │  └─ SourceScan(partsupp AS __q15, cols=5)  [state:source_bag O(Δ)]  est(rows=800.0K, maint=800, state=800.0K)
         │           │  │  └─ SourceScan(supplier AS __q16, cols=7)  [state:source_bag O(Δ)]  est(rows=10.0K, maint=5, state=10.0K)
         │           │  └─ SourceScan(nation AS __q17, cols=4)  [state:source_bag O(Δ)]  est(rows=25, maint=0.00, state=25)
         │           └─ SourceScan(region AS __q18, cols=3)  [state:source_bag O(Δ)]  est(rows=5, maint=0.00, state=5)
         └─ IncrementalProject(cols=3: [__scalar__q7.group_value, __scalar__q7.present, __scalar__q7.key0])  [stateless O(Δ)]  est(rows=160.0K, maint=2974.32, state=3.08M)
            └─ GroupRescanAggregate[group_rescan](group=[__q8_group_0], aggs=[MIN(__q9.ps_supplycost) AS __q13_agg])  [state:group_trace_rescan O(Δ·G)]  est(rows=160.0K, maint=2702.32, state=2.92M)
               └─ IncrementalJoin[inner, indexed](keys=[__q9.ps_suppkey=__q10.s_suppkey])  [state:keyed_indexes O(Δ)]  est(rows=160.0K, maint=2158.32, state=2.60M)
                  ├─ SourceScan(partsupp AS __q9, cols=5)  [state:source_bag O(Δ)]  est(rows=800.0K, maint=800, state=800.0K)
                  └─ IncrementalJoin[inner, indexed](keys=[__q10.s_nationkey=__q11.n_nationkey])  [state:keyed_indexes O(Δ)]  est(rows=2000, maint=12.81, state=32.1K)
                     ├─ SourceScan(supplier AS __q10, cols=7)  [state:source_bag O(Δ)]  est(rows=10.0K, maint=5, state=10.0K)
                     └─ IncrementalJoin[inner, nested_loop](keys=[__q11.n_regionkey=__q12.r_regionkey])  [state:full_trace_scan O(Δ·N)]  est(rows=5, maint=0.01, state=62)
                        ├─ SourceScan(nation AS __q11, cols=4)  [state:source_bag O(Δ)]  est(rows=25, maint=0.00, state=25)
                        └─ IncrementalFilter(pred=(__q12.r_name = 'EUROPE'))  [stateless O(Δ)]  est(rows=1, maint=0.00, state=6)
                           └─ SourceScan(region AS __q12, cols=3)  [state:source_bag O(Δ)]  est(rows=5, maint=0.00, state=5)
```

### TPC-H Q03 — 3-Table Join + `retractable_exact` + TopK

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 13 groups | Rewrites: 2 | Join reorders: 0 | Aggregates: retractable_exact=1
Estimated work (not ms): original(boot=9226845.68M, maint=22857.52M, state=24.84M, score=11512598.75M) -> selected(boot=23.56M, maint=2.82M, state=15.55M, score=306.71M)

Selected Incremental Plan:
TopKPartitionRescan(limit=10, offset=0, order=[revenue DESC NULLS LAST, o_orderdate ASC NULLS LAST])  [state:partition_trace]  est(rows=10, maint=2.82M, state=15.55M)
└─ IncrementalProject(cols=4: [l_orderkey, revenue, o_orderdate, o_shippriority])  [stateless O(Δ)]  est(rows=162.0K, maint=19.6K, state=15.38M)
   └─ RetractableAggregate[retractable_exact](group=[__q1_group_0, __q1_group_1, __q1_group_2], aggs=[SUM((__q4.l_extendedprice * (1 - __q4.l_discount))) AS __q5_agg])  [state:group_accumulators O(Δ)]  est(rows=162.0K, maint=19.2K, state=15.22M)
      └─ IncrementalJoin[inner, indexed](keys=[__q3.o_orderkey=__q4.l_orderkey])  [state:keyed_indexes O(Δ)]  est(rows=162.0K, maint=18.8K, state=15.06M)
         ├─ IncrementalJoin[inner, indexed](keys=[__q2.c_custkey=__q3.o_custkey])  [state:keyed_indexes O(Δ)]  est(rows=135.0K, maint=4020.07, state=3.23M)
         │  ├─ IncrementalFilter(pred=(__q2.c_mktsegment = 'BUILDING'))  [stateless O(Δ)]  est(rows=30.0K, maint=150, state=180.0K)
         │  │  └─ SourceScan(customer AS __q2, cols=8)  [state:source_bag O(Δ)]  est(rows=150.0K, maint=75, state=150.0K)
         │  └─ IncrementalFilter(pred=(__q3.o_orderdate < CAST('1995-03-15' AS DATE)))  [stateless O(Δ)]  est(rows=450.0K, maint=3000, state=1.95M)
         │     └─ SourceScan(orders AS __q3, cols=9)  [state:source_bag O(Δ)]  est(rows=1.50M, maint=1500, state=1.50M)
         └─ IncrementalFilter(pred=(__q4.l_shipdate > CAST('1995-03-15' AS DATE)))  [stateless O(Δ)]  est(rows=1.80M, maint=12.0K, state=7.80M)
            └─ SourceScan(lineitem AS __q4, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
```

### TPC-H Q05 — 6-Table Join Reorder (Connected Subset DP)

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 32 groups | Rewrites: 7 | Join reorders: 5 | Aggregates: retractable_exact=1
Estimated work (not ms): original(boot=9286857.98M, maint=23035.84M, state=31.53M, score=11590443.12M) -> selected(boot=23.71M, maint=19.5K, state=22.34M, score=26.78M)

Selected Incremental Plan:
RootOrderRender(order=[revenue DESC NULLS LAST])  [order_only]  est(rows=5, maint=19.5K, state=22.34M)
└─ IncrementalProject(cols=2: [n_name, revenue])  [stateless O(Δ)]  est(rows=5, maint=19.5K, state=22.34M)
   └─ RetractableAggregate[retractable_exact](group=[__q1_group_0], aggs=[SUM((__q4.l_extendedprice * (1 - __q4.l_discount))) AS __q8_agg])  [state:group_accumulators O(Δ)]  est(rows=5, maint=19.5K, state=22.34M)
      └─ IncrementalJoin[inner, indexed](keys=[__q2.c_custkey=__q3.o_custkey, __q2.c_nationkey=__q5.s_nationkey])  [state:keyed_indexes O(Δ)]  est(rows=4320.87, maint=19.4K, state=22.34M)
         ├─ SourceScan(customer AS __q2, cols=8)  [state:source_bag O(Δ)]  est(rows=150.0K, maint=75, state=150.0K)
         └─ IncrementalJoin[inner, indexed](keys=[__q4.l_suppkey=__q5.s_suppkey])  [state:keyed_indexes O(Δ)]  est(rows=108.0K, maint=19.0K, state=21.67M)
            ├─ IncrementalJoin[inner, indexed](keys=[__q3.o_orderkey=__q4.l_orderkey])  [state:keyed_indexes O(Δ)]  est(rows=540.1K, maint=17.3K, state=20.45M)
            │  ├─ IncrementalFilter(pred=((__q3.o_orderdate >= CAST('1994-01-01' AS DATE)) AND (__q3.o_orderdate < TIMESTA...)  [stateless O(Δ)]  est(rows=135.0K, maint=3000, state=1.64M)
            │  │  └─ SourceScan(orders AS __q3, cols=9)  [state:source_bag O(Δ)]  est(rows=1.50M, maint=1500, state=1.50M)
            │  └─ SourceScan(lineitem AS __q4, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
            └─ IncrementalJoin[inner, indexed](keys=[__q5.s_nationkey=__q6.n_nationkey])  [state:keyed_indexes O(Δ)]  est(rows=2000, maint=12.81, state=32.1K)
               ├─ SourceScan(supplier AS __q5, cols=7)  [state:source_bag O(Δ)]  est(rows=10.0K, maint=5, state=10.0K)
               └─ IncrementalJoin[inner, nested_loop](keys=[__q6.n_regionkey=__q7.r_regionkey])  [state:full_trace_scan O(Δ·N)]  est(rows=5, maint=0.01, state=62)
                  ├─ SourceScan(nation AS __q6, cols=4)  [state:source_bag O(Δ)]  est(rows=25, maint=0.00, state=25)
                  └─ IncrementalFilter(pred=(__q7.r_name = 'ASIA'))  [stateless O(Δ)]  est(rows=1, maint=0.00, state=6)
                     └─ SourceScan(region AS __q7, cols=3)  [state:source_bag O(Δ)]  est(rows=5, maint=0.00, state=5)
```

### TPC-H Q08 — 8-Table Join Reorder (Connected Greedy Fallback >7 Tables) + CASE Aggregate

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 61 groups | Rewrites: 17 | Join reorders: 12 | Aggregates: retractable_exact=1
Estimated work (not ms): original(boot=12012336384.69M, maint=24047043.25M, state=4081.74M, score=14417040913.51M) -> selected(boot=22.83M, maint=18.1K, state=21.23M, score=25.70M)

Selected Incremental Plan:
RootOrderRender(order=[o_year ASC NULLS LAST])  [order_only]  est(rows=173.21, maint=18.1K, state=21.23M)
└─ IncrementalProject(cols=2: [o_year, mkt_share])  [stateless O(Δ)]  est(rows=173.21, maint=17.2K, state=21.23M)
   └─ RetractableAggregate[retractable_exact](group=[__q1_group_0], aggs=[SUM(CASE WHEN (__q2.nation = 'BRAZIL') THEN __q2.volume ELSE 0 END) A...])  [state:group_accumulators O(Δ)]  est(rows=173.21, maint=17.2K, state=21.23M)
      └─ IncrementalProject(cols=3: [__q2.o_year, __q2.volume, __q2.nation])  [stateless O(Δ)]  est(rows=30.0K, maint=17.1K, state=21.23M)
         └─ IncrementalJoin[inner, indexed](keys=[__q5.s_nationkey=__q10.n_nationkey])  [state:keyed_indexes O(Δ)]  est(rows=30.0K, maint=17.0K, state=21.20M)
            ├─ IncrementalJoin[inner, indexed](keys=[__q7.o_custkey=__q8.c_custkey])  [state:keyed_indexes O(Δ)]  est(rows=30.0K, maint=16.6K, state=21.11M)
            │  ├─ IncrementalJoin[inner, indexed](keys=[__q6.l_orderkey=__q7.o_orderkey])  [state:keyed_indexes O(Δ)]  est(rows=40.0K, maint=16.1K, state=20.46M)
            │  │  ├─ IncrementalProject(cols=32: [__q4.p_partkey, __q4.p_name, __q4.p_mfgr, __q4.p_brand, ...+28])  [stateless O(Δ)]  est(rows=40.0K, maint=12.6K, state=18.44M)
            │  │  │  └─ IncrementalJoin[inner, indexed](keys=[__q6.l_suppkey=__q5.s_suppkey])  [state:keyed_indexes O(Δ)]  est(rows=40.0K, maint=12.6K, state=18.40M)
            │  │  │     ├─ IncrementalJoin[inner, indexed](keys=[__q4.p_partkey=__q6.l_partkey])  [state:keyed_indexes O(Δ)]  est(rows=40.0K, maint=12.3K, state=18.25M)
            │  │  │     │  ├─ IncrementalFilter(pred=(__q4.p_type = 'ECONOMY ANODIZED STEEL'))  [stateless O(Δ)]  est(rows=1333.33, maint=200, state=201.3K)
            │  │  │     │  │  └─ SourceScan(part AS __q4, cols=9)  [state:source_bag O(Δ)]  est(rows=200.0K, maint=100, state=200.0K)
            │  │  │     │  └─ SourceScan(lineitem AS __q6, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
            │  │  │     └─ SourceScan(supplier AS __q5, cols=7)  [state:source_bag O(Δ)]  est(rows=10.0K, maint=5, state=10.0K)
            │  │  └─ IncrementalFilter(pred=((__q7.o_orderdate >= CAST('1995-01-01' AS DATE)) AND (__q7.o_orderdate <= CAST('...)  [stateless O(Δ)]  est(rows=135.0K, maint=3000, state=1.64M)
            │  │     └─ SourceScan(orders AS __q7, cols=9)  [state:source_bag O(Δ)]  est(rows=1.50M, maint=1500, state=1.50M)
            │  └─ IncrementalJoin[inner, indexed](keys=[__q8.c_nationkey=__q9.n_nationkey])  [state:keyed_indexes O(Δ)]  est(rows=30.0K, maint=192.01, state=480.1K)
            │     ├─ SourceScan(customer AS __q8, cols=8)  [state:source_bag O(Δ)]  est(rows=150.0K, maint=75, state=150.0K)
            │     └─ IncrementalJoin[inner, nested_loop](keys=[__q9.n_regionkey=__q11.r_regionkey])  [state:full_trace_scan O(Δ·N)]  est(rows=5, maint=0.01, state=62)
            │        ├─ SourceScan(nation AS __q9, cols=4)  [state:source_bag O(Δ)]  est(rows=25, maint=0.00, state=25)
            │        └─ IncrementalFilter(pred=(__q11.r_name = 'AMERICA'))  [stateless O(Δ)]  est(rows=1, maint=0.00, state=6)
            │           └─ SourceScan(region AS __q11, cols=3)  [state:source_bag O(Δ)]  est(rows=5, maint=0.00, state=5)
            └─ SourceScan(nation AS __q10, cols=4)  [state:source_bag O(Δ)]  est(rows=25, maint=0.00, state=25)
```

### TPC-H Q13 — `LEFT JOIN` Barrier + Nested Two-Level `retractable_exact`

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 9 groups | Rewrites: 1 | Join reorders: 0 | Aggregates: retractable_exact=2
Estimated work (not ms): original(boot=225004.29M, maint=338.83M, state=5.10M, score=258887.87M) -> selected(boot=7.44M, maint=1.22M, state=6.00M, score=129.93M)

Selected Incremental Plan:
RootOrderRender(order=[custdist DESC NULLS LAST, c_count DESC NULLS LAST])  [order_only]  est(rows=75.0K, maint=1.22M, state=6.00M)
└─ IncrementalProject(cols=2: [c_count, custdist])  [stateless O(Δ)]  est(rows=75.0K, maint=7313.25, state=5.85M)
   └─ RetractableAggregate[retractable_exact](group=[__q1_group_0], aggs=[COUNT(*) AS __q7_agg])  [state:group_accumulators O(Δ)]  est(rows=75.0K, maint=7200.75, state=5.78M)
      └─ IncrementalProject(cols=2: [__q2.c_custkey, __q2.expr_2])  [stateless O(Δ)]  est(rows=150.0K, maint=6975.75, state=5.70M)
         └─ RetractableAggregate[retractable_exact](group=[__q3_group_0], aggs=[COUNT(__q5.o_orderkey) AS __q6_agg])  [state:group_accumulators O(Δ)]  est(rows=150.0K, maint=6750.75, state=5.55M)
            └─ IncrementalJoin[left, indexed](keys=[__q4.c_custkey=__q5.o_custkey], residual=[NOT (__q5.o_comment LIKE '%special%requests%')])  [state:keyed_partition_rescan]  est(rows=450.0K, maint=6075.75, state=5.40M)
               ├─ SourceScan(customer AS __q4, cols=8)  [state:source_bag O(Δ)]  est(rows=150.0K, maint=75, state=150.0K)
               └─ SourceScan(orders AS __q5, cols=9)  [state:source_bag O(Δ)]  est(rows=1.50M, maint=1500, state=1.50M)
```

### TPC-H Q17 — Equality-Correlated Scalar `AVG` Decorrelation

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 23 groups | Rewrites: 3 | Join reorders: 2 | Aggregates: retractable_exact=3
Estimated work (not ms): original(boot=2400552.61M, maint=6005.13M, state=67.21M, score=3001068.81M) -> selected(boot=85.22M, maint=162.7K, state=67.41M, score=104.85M)

Selected Incremental Plan:
IncrementalProject(cols=1: [avg_yearly])  [stateless O(Δ)]  est(rows=1, maint=162.7K, state=67.41M)
└─ RetractableAggregate[retractable_exact](global, aggs=[SUM(__q2.l_extendedprice) AS __q11_agg])  [state:group_accumulators O(Δ)]  est(rows=1, maint=162.7K, state=67.41M)
   └─ IncrementalProject(cols=26: [__q2.l_orderkey, __q2.l_partkey, __q2.l_suppkey, __q2.l_linenumber, ...+22])  [stateless O(Δ)]  est(rows=3.60, maint=162.7K, state=67.41M)
      └─ IncrementalFilter(pred=(((__q3.p_brand = 'Brand#23') AND (__q3.p_container = 'MED BOX')) AND (__q2.l_qua...)  [stateless O(Δ)]  est(rows=3.60, maint=162.7K, state=67.41M)
         └─ IncrementalJoin[left, indexed](keys=[__q3.p_partkey=__scalar__q4.key0])  [state:keyed_partition_rescan]  est(rows=6.00M, maint=141.7K, state=67.41M)
            ├─ IncrementalJoin[inner, nested_loop](cross)  [state:full_trace_scan O(Δ·N)]  est(rows=6.00M, maint=72.2K, state=42.61M)
            │  ├─ IncrementalJoin[inner, indexed](keys=[__q2.l_partkey=__q3.p_partkey])  [state:keyed_indexes O(Δ)]  est(rows=6.00M, maint=30.2K, state=24.60M)
            │  │  ├─ SourceScan(lineitem AS __q2, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
            │  │  └─ SourceScan(part AS __q3, cols=9)  [state:source_bag O(Δ)]  est(rows=200.0K, maint=100, state=200.0K)
            │  └─ IncrementalProject(cols=1: [__scalar__q4.empty_value])  [stateless O(Δ)]  est(rows=1, maint=12.0K, state=6.00M)
            │     └─ RetractableAggregate[retractable_exact](global, aggs=[AVG(__q9.l_quantity) AS __q10_agg])  [state:group_accumulators O(Δ)]  est(rows=1, maint=12.0K, state=6.00M)
            │        └─ IncrementalFilter(pred=FALSE)  [stateless O(Δ)]  est(rows=0, maint=12.0K, state=6.00M)
            │           └─ SourceScan(lineitem AS __q9, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
            └─ IncrementalProject(cols=3: [__scalar__q4.group_value, __scalar__q4.present, __scalar__q4.key0])  [stateless O(Δ)]  est(rows=200.0K, maint=12.2K, state=6.40M)
               └─ RetractableAggregate[retractable_exact](group=[__q5_group_0], aggs=[AVG(__q6.l_quantity) AS __q7_agg])  [state:group_accumulators O(Δ)]  est(rows=200.0K, maint=12.0K, state=6.20M)
                  └─ SourceScan(lineitem AS __q6, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
```

### TPC-H Q21 — Multi-Table + `EXISTS` Semi-Join + `NOT EXISTS` Anti-Join + TopK

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 23 groups | Rewrites: 2 | Join reorders: 1 | Aggregates: retractable_exact=1
Estimated work (not ms): original(boot=55881012.93M, maint=202093.78M, state=104.08M, score=76090396.57M) -> selected(boot=131.19M, maint=338.1K, state=123.62M, score=171.17M)

Selected Incremental Plan:
TopKPartitionRescan(limit=100, offset=0, order=[numwait DESC NULLS LAST, s_name ASC NULLS LAST])  [state:partition_trace]  est(rows=0.31, maint=338.1K, state=123.62M)
└─ IncrementalProject(cols=2: [s_name, numwait])  [stateless O(Δ)]  est(rows=0.31, maint=338.1K, state=123.62M)
   └─ RetractableAggregate[retractable_exact](group=[__q1_group_0], aggs=[COUNT(*) AS __q12_agg])  [state:group_accumulators O(Δ)]  est(rows=0.31, maint=338.1K, state=123.62M)
      └─ IncrementalFilter(pred=(((__q4.o_orderstatus = 'F') AND (__q3.l_receiptdate > __q3.l_commitdate)) AND (_...)  [stateless O(Δ)]  est(rows=0.31, maint=338.1K, state=123.62M)
         └─ IncrementalJoin[anti, indexed](keys=[__q3.l_orderkey=__q11.0], residual=[(__q11.2 <> __q3.l_suppkey)])  [state:keyed_partition_rescan]  est(rows=3.84M, maint=320.4K, state=123.62M)
            ├─ IncrementalJoin[semi, indexed](keys=[__q3.l_orderkey=__q8.0], residual=[(__q8.2 <> __q3.l_suppkey)])  [state:keyed_partition_rescan]  est(rows=6.00M, maint=232.4K, state=94.58M)
            │  ├─ IncrementalProject(cols=36: [__q2.s_suppkey, __q2.s_name, __q2.s_address, __q2.s_nationkey, ...+32])  [stateless O(Δ)]  est(rows=6.00M, maint=90.7K, state=52.57M)
            │  │  └─ IncrementalJoin[inner, indexed](keys=[__q3.l_orderkey=__q4.o_orderkey])  [state:keyed_indexes O(Δ)]  est(rows=6.00M, maint=75.1K, state=46.57M)
            │  │     ├─ IncrementalJoin[inner, indexed](keys=[__q2.s_suppkey=__q3.l_suppkey])  [state:keyed_indexes O(Δ)]  est(rows=6.00M, maint=31.2K, state=24.06M)
            │  │     │  ├─ IncrementalJoin[inner, indexed](keys=[__q2.s_nationkey=__q5.n_nationkey])  [state:keyed_indexes O(Δ)]  est(rows=10.0K, maint=22.01, state=40.1K)
            │  │     │  │  ├─ SourceScan(supplier AS __q2, cols=7)  [state:source_bag O(Δ)]  est(rows=10.0K, maint=5, state=10.0K)
            │  │     │  │  └─ SourceScan(nation AS __q5, cols=4)  [state:source_bag O(Δ)]  est(rows=25, maint=0.00, state=25)
            │  │     │  └─ SourceScan(lineitem AS __q3, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
            │  │     └─ SourceScan(orders AS __q4, cols=9)  [state:source_bag O(Δ)]  est(rows=1.50M, maint=1500, state=1.50M)
            │  └─ IncrementalProject(cols=16: [__q8.0, __q8.1, __q8.2, __q8.3, ...+12])  [stateless O(Δ)]  est(rows=6.00M, maint=12.0K, state=12.00M)
            │     └─ SourceScan(lineitem AS __q7, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
            └─ IncrementalProject(cols=16: [__q11.0, __q11.1, __q11.2, __q11.3, ...+12])  [stateless O(Δ)]  est(rows=1.80M, maint=13.8K, state=9.60M)
               └─ IncrementalFilter(pred=(__q10.l_receiptdate > __q10.l_commitdate))  [stateless O(Δ)]  est(rows=1.80M, maint=12.0K, state=7.80M)
                  └─ SourceScan(lineitem AS __q10, cols=16)  [state:source_bag O(Δ)]  est(rows=6.00M, maint=6001.22, state=6.00M)
```


## Representative TPC-DS Schema Incremental Plans

### TPC-DS Star Join + TopK (Q3/Q42/Q52/Q55 pattern)

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 13 groups | Rewrites: 2 | Join reorders: 1 | Aggregates: retractable_exact=1
Estimated work (not ms): original(boot=262269.52M, maint=314.47M, state=14.59M, score=293717.54M) -> selected(boot=8.89M, maint=38.9K, state=8.77M, score=13.22M)

Selected Incremental Plan:
TopKPartitionRescan(limit=100, offset=0, order=[d_year ASC NULLS LAST, sum_agg DESC NULLS LAST, i_brand_id ASC NULLS LAST])  [state:partition_trace]  est(rows=100, maint=38.9K, state=8.77M)
└─ IncrementalProject(cols=4: [d_year, i_brand_id, i_brand, sum_agg])  [stateless O(Δ)]  est(rows=2880.40, maint=5825.43, state=8.77M)
   └─ RetractableAggregate[retractable_exact](group=[__q1_group_0, __q1_group_1, __q1_group_2], aggs=[SUM(__q3.ss_ext_sales_price) AS __q5_agg])  [state:group_accumulators O(Δ)]  est(rows=2880.40, maint=5820.83, state=8.76M)
      └─ IncrementalJoin[inner, indexed](keys=[__q2.d_date_sk=__q3.ss_sold_date_sk])  [state:keyed_indexes O(Δ)]  est(rows=2880.40, maint=5816.22, state=8.76M)
         ├─ IncrementalFilter(pred=(__q2.d_moy = 11))  [stateless O(Δ)]  est(rows=6087.42, maint=14.61, state=79.1K)
         │  └─ SourceScan(date_dim AS __q2, cols=6)  [state:source_bag O(Δ)]  est(rows=73.0K, maint=7.30, state=73.0K)
         └─ IncrementalJoin[inner, indexed](keys=[__q3.ss_item_sk=__q4.i_item_sk])  [state:keyed_indexes O(Δ)]  est(rows=2880.40, maint=5787.46, state=8.66M)
            ├─ SourceScan(store_sales AS __q3, cols=16)  [state:source_bag O(Δ)]  est(rows=2.88M, maint=2880.40, state=2.88M)
            └─ IncrementalFilter(pred=(__q4.i_manufact_id = 989))  [stateless O(Δ)]  est(rows=18, maint=18, state=18.0K)
               └─ SourceScan(item AS __q4, cols=12)  [state:source_bag O(Δ)]  est(rows=18.0K, maint=9, state=18.0K)
```

### TPC-DS Web Sales Window Revenue Share (Q12 pattern)

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 15 groups | Rewrites: 2 | Join reorders: 1 | Aggregates: retractable_exact=1
Estimated work (not ms): original(boot=65502.69M, maint=104.26M, state=3.90M, score=75929.12M) -> selected(boot=10.38M, maint=64.24M, state=4.04M, score=6434.60M)

Selected Incremental Plan:
TopKPartitionRescan(limit=100, offset=0, order=[i_category ASC NULLS LAST, i_class ASC NULLS LAST, i_item_id ASC NULLS LAST, ...+2])  [state:partition_trace]  est(rows=100, maint=64.24M, state=4.04M)
└─ IncrementalProject(cols=7: [i_item_id, i_item_desc, i_category, i_class, ...+3])  [stateless O(Δ)]  est(rows=195.0K, maint=60.81M, state=3.84M)
   └─ WindowPartitionRescan([SUM(partition) AS __q6_window])  [state:partition_trace]  est(rows=195.0K, maint=60.81M, state=3.65M)
      └─ RetractableAggregate[retractable_exact](group=[__q1_group_0, __q1_group_1, __q1_group_2, __q1_group_3, ...+1], aggs=[SUM(__q2.ws_ext_sales_price) AS __q5_agg])  [state:group_accumulators O(Δ)]  est(rows=195.0K, maint=3287.66, state=3.26M)
         └─ IncrementalJoin[inner, indexed](keys=[__q2.ws_sold_date_sk=__q4.d_date_sk])  [state:keyed_indexes O(Δ)]  est(rows=195.0K, maint=2975.74, state=3.06M)
            ├─ IncrementalJoin[inner, indexed](keys=[__q2.ws_item_sk=__q3.i_item_sk])  [state:keyed_indexes O(Δ)]  est(rows=195.0K, maint=2044.16, state=2.39M)
            │  ├─ SourceScan(web_sales AS __q2, cols=5)  [state:source_bag O(Δ)]  est(rows=719.4K, maint=719.38, state=719.4K)
            │  └─ IncrementalFilter(pred=(((__q3.i_category = 'Women') OR (__q3.i_category = 'Children')) OR (__q3.i_categ...)  [stateless O(Δ)]  est(rows=4878, maint=18, state=22.9K)
            │     └─ SourceScan(item AS __q3, cols=12)  [state:source_bag O(Δ)]  est(rows=18.0K, maint=9, state=18.0K)
            └─ IncrementalFilter(pred=((__q4.d_date >= CAST('2002-05-05' AS DATE)) AND (__q4.d_date <= CAST('2002-06-04...)  [stateless O(Δ)]  est(rows=6574.41, maint=14.61, state=79.6K)
               └─ SourceScan(date_dim AS __q4, cols=6)  [state:source_bag O(Δ)]  est(rows=73.0K, maint=7.30, state=73.0K)
```

### TPC-DS 4-Table Selective Star Count (Q96 pattern)

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 23 groups | Rewrites: 3 | Join reorders: 3 | Aggregates: retractable_exact=1
Estimated work (not ms): original(boot=269654.88M, maint=321.54M, state=20.35M, score=301810.35M) -> selected(boot=8.95M, maint=5916.96, state=8.86M, score=9.99M)

Selected Incremental Plan:
TopKPartitionRescan(limit=100, offset=0, order=[cnt ASC NULLS LAST])  [state:partition_trace]  est(rows=1, maint=5916.96, state=8.86M)
└─ IncrementalProject(cols=1: [cnt])  [stateless O(Δ)]  est(rows=1, maint=5916.96, state=8.86M)
   └─ RetractableAggregate[retractable_exact](global, aggs=[COUNT(*) AS __q6_agg])  [state:group_accumulators O(Δ)]  est(rows=1, maint=5916.95, state=8.86M)
      └─ IncrementalJoin[inner, nested_loop](keys=[__q2.ss_store_sk=__q5.s_store_sk])  [state:full_trace_scan O(Δ·N)]  est(rows=300.04, maint=5916.56, state=8.86M)
         ├─ IncrementalProject(cols=22: [__q2.ss_sold_date_sk, __q2.ss_sold_time_sk, __q2.ss_item_sk, __q2.ss_customer_sk, ...+18])  [stateless O(Δ)]  est(rows=3600.50, maint=5911.49, state=8.86M)
         │  └─ IncrementalJoin[inner, indexed](keys=[__q2.ss_hdemo_sk=__q3.hd_demo_sk])  [state:keyed_indexes O(Δ)]  est(rows=3600.50, maint=5907.17, state=8.85M)
         │     ├─ IncrementalJoin[inner, indexed](keys=[__q2.ss_sold_time_sk=__q4.t_time_sk])  [state:keyed_indexes O(Δ)]  est(rows=36.0K, maint=5857.41, state=8.77M)
         │     │  ├─ SourceScan(store_sales AS __q2, cols=16)  [state:source_bag O(Δ)]  est(rows=2.88M, maint=2880.40, state=2.88M)
         │     │  └─ IncrementalFilter(pred=((__q4.t_hour = 8) AND (__q4.t_minute >= 30)))  [stateless O(Δ)]  est(rows=1080, maint=17.28, state=87.5K)
         │     │     └─ SourceScan(time_dim AS __q4, cols=3)  [state:source_bag O(Δ)]  est(rows=86.4K, maint=8.64, state=86.4K)
         │     └─ IncrementalFilter(pred=(__q3.hd_dep_count = 5))  [stateless O(Δ)]  est(rows=720, maint=1.44, state=7920)
         │        └─ SourceScan(household_demographics AS __q3, cols=3)  [state:source_bag O(Δ)]  est(rows=7200, maint=0.72, state=7200)
         └─ IncrementalFilter(pred=(__q5.s_store_name = 'ese'))  [stateless O(Δ)]  est(rows=1, maint=0.00, state=13)
            └─ SourceScan(store AS __q5, cols=4)  [state:source_bag O(Δ)]  est(rows=12, maint=0.00, state=12)
```

### TPC-DS Multi-Channel FULL OUTER JOIN Comparison (Q97 pattern)

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 21 groups | Rewrites: 4 | Join reorders: 0 | Aggregates: retractable_exact=3
Estimated work (not ms): original(boot=349361.96M, maint=421.63M, state=16.11M, score=391525.45M) -> selected(boot=37.78M, maint=45.1K, state=37.64M, score=44.17M)

Selected Incremental Plan:
IncrementalProject(cols=3: [store_only, catalog_only, store_and_catalog])  [stateless O(Δ)]  est(rows=1, maint=45.1K, state=37.64M)
└─ RetractableAggregate[retractable_exact](global, aggs=[SUM(CASE WHEN (NOT __q8.customer_sk IS NULL AND __q9.customer_sk IS N...])  [state:group_accumulators O(Δ)]  est(rows=1, maint=45.1K, state=37.64M)
   └─ IncrementalJoin[full, indexed](keys=[__q8.customer_sk=__q9.customer_sk, __q8.item_sk=__q9.item_sk])  [state:keyed_partition_rescan]  est(rows=2.88M, maint=38.8K, state=37.64M)
      ├─ IncrementalProject(cols=2: [__q8.customer_sk, __q8.item_sk])  [stateless O(Δ)]  est(rows=2.88M, maint=18.5K, state=17.38M)
      │  └─ RetractableAggregate[retractable_exact](group=[__q1_group_0, __q1_group_1], aggs=[])  [state:group_accumulators O(Δ)]  est(rows=2.88M, maint=15.3K, state=14.49M)
      │     └─ IncrementalJoin[inner, indexed](keys=[__q2.ss_sold_date_sk=__q3.d_date_sk])  [state:keyed_indexes O(Δ)]  est(rows=2.88M, maint=12.1K, state=11.61M)
      │        ├─ SourceScan(store_sales AS __q2, cols=16)  [state:source_bag O(Δ)]  est(rows=2.88M, maint=2880.40, state=2.88M)
      │        └─ IncrementalFilter(pred=((__q3.d_month_seq >= 1194) AND (__q3.d_month_seq <= 1205)))  [stateless O(Δ)]  est(rows=6574.41, maint=14.61, state=79.6K)
      │           └─ SourceScan(date_dim AS __q3, cols=6)  [state:source_bag O(Δ)]  est(rows=73.0K, maint=7.30, state=73.0K)
      └─ IncrementalProject(cols=2: [__q9.customer_sk, __q9.item_sk])  [stateless O(Δ)]  est(rows=1.44M, maint=9241.32, state=8.74M)
         └─ RetractableAggregate[retractable_exact](group=[__q4_group_0, __q4_group_1], aggs=[])  [state:group_accumulators O(Δ)]  est(rows=1.44M, maint=7655.62, state=7.30M)
            └─ IncrementalJoin[inner, indexed](keys=[__q5.cs_sold_date_sk=__q6.d_date_sk])  [state:keyed_indexes O(Δ)]  est(rows=1.44M, maint=6069.91, state=5.86M)
               ├─ SourceScan(catalog_sales AS __q5, cols=5)  [state:source_bag O(Δ)]  est(rows=1.44M, maint=1441.55, state=1.44M)
               └─ IncrementalFilter(pred=((__q6.d_month_seq >= 1194) AND (__q6.d_month_seq <= 1205)))  [stateless O(Δ)]  est(rows=6574.41, maint=14.61, state=79.6K)
                  └─ SourceScan(date_dim AS __q6, cols=6)  [state:source_bag O(Δ)]  est(rows=73.0K, maint=7.30, state=73.0K)
```

### TPC-DS Hierarchical ROLLUP Aggregation (Q36/Q70/Q86 pattern)

```text
DBSP Incremental Plan (cascades.planner.CascadesPlanner / Convention.DBSP)
Memo: 48 groups | Rewrites: 11 | Join reorders: 0 | Aggregates: retractable_extrema=3
Estimated work (not ms): original(boot=786808.61M, maint=943.46M, state=43.85M, score=881156.38M) -> selected(boot=41.56M, maint=51.7K, state=34.97M, score=48.48M)

Selected Incremental Plan:
TopKPartitionRescan(limit=100, offset=0, order=[lochierarchy DESC NULLS LAST, total_profit DESC NULLS LAST])  [state:partition_trace]  est(rows=100, maint=51.7K, state=34.97M)
└─ IncrementalUnionAll()  [stateless O(Δ)]  est(rows=1011, maint=41.6K, state=34.97M)
   ├─ IncrementalProject(cols=6: [i_category, i_class, total_profit, min_price, ...+2])  [stateless O(Δ)]  est(rows=1010, maint=26.7K, state=23.31M)
   │  └─ IncrementalUnionAll()  [stateless O(Δ)]  est(rows=1010, maint=26.7K, state=23.31M)
   │     ├─ IncrementalProject(cols=6: [i_category, i_class, total_profit, min_price, ...+2])  [stateless O(Δ)]  est(rows=1000, maint=12.6K, state=11.66M)
   │     │  └─ RetractableAggregate[retractable_extrema](group=[__q3_group_0, __q3_group_1], aggs=[SUM(__q4.ss_net_profit) AS __q7_agg, MIN(__q4.ss_sales_price) AS __q8...])  [state:group_extrema_heap O(Δ log D)]  est(rows=1000, maint=12.6K, state=11.66M)
   │     │     └─ IncrementalJoin[inner, indexed](keys=[__q4.ss_item_sk=__q6.i_item_sk])  [state:keyed_indexes O(Δ)]  est(rows=577.1K, maint=9544.98, state=11.08M)
   │     │        ├─ IncrementalJoin[inner, indexed](keys=[__q4.ss_sold_date_sk=__q5.d_date_sk])  [state:keyed_indexes O(Δ)]  est(rows=577.1K, maint=7045.13, state=9.29M)
   │     │        │  ├─ SourceScan(store_sales AS __q4, cols=16)  [state:source_bag O(Δ)]  est(rows=2.88M, maint=2880.40, state=2.88M)
   │     │        │  └─ IncrementalFilter(pred=(__q5.d_year = 2001))  [stateless O(Δ)]  est(rows=365.25, maint=14.61, state=73.4K)
   │     │        │     └─ SourceScan(date_dim AS __q5, cols=6)  [state:source_bag O(Δ)]  est(rows=73.0K, maint=7.30, state=73.0K)
   │     │        └─ SourceScan(item AS __q6, cols=12)  [state:source_bag O(Δ)]  est(rows=18.0K, maint=9, state=18.0K)
   │     └─ IncrementalProject(cols=6: [i_category, i_class, total_profit, min_price, ...+2])  [stateless O(Δ)]  est(rows=10, maint=14.1K, state=11.65M)
   │        └─ RetractableAggregate[retractable_extrema](group=[__q10_group_0], aggs=[SUM(__q11.ss_net_profit) AS __q14_agg, MIN(__q11.ss_sales_price) AS _...])  [state:group_extrema_heap O(Δ log D)]  est(rows=10, maint=14.1K, state=11.65M)
   │           └─ IncrementalJoin[inner, indexed](keys=[__q11.ss_item_sk=__q13.i_item_sk])  [state:keyed_indexes O(Δ)]  est(rows=577.1K, maint=9544.98, state=11.08M)
   │              ├─ IncrementalJoin[inner, indexed](keys=[__q11.ss_sold_date_sk=__q12.d_date_sk])  [state:keyed_indexes O(Δ)]  est(rows=577.1K, maint=7045.13, state=9.29M)
   │              │  ├─ SourceScan(store_sales AS __q11, cols=16)  [state:source_bag O(Δ)]  est(rows=2.88M, maint=2880.40, state=2.88M)
   │              │  └─ IncrementalFilter(pred=(__q12.d_year = 2001))  [stateless O(Δ)]  est(rows=365.25, maint=14.61, state=73.4K)
   │              │     └─ SourceScan(date_dim AS __q12, cols=6)  [state:source_bag O(Δ)]  est(rows=73.0K, maint=7.30, state=73.0K)
   │              └─ SourceScan(item AS __q13, cols=12)  [state:source_bag O(Δ)]  est(rows=18.0K, maint=9, state=18.0K)
   └─ IncrementalProject(cols=6: [i_category, i_class, total_profit, min_price, ...+2])  [stateless O(Δ)]  est(rows=1, maint=14.9K, state=11.65M)
      └─ RetractableAggregate[retractable_extrema](global, aggs=[SUM(__q18.ss_net_profit) AS __q21_agg, MIN(__q18.ss_sales_price) AS _...])  [state:group_extrema_heap O(Δ log D)]  est(rows=1, maint=14.9K, state=11.65M)
         └─ IncrementalJoin[inner, indexed](keys=[__q18.ss_item_sk=__q20.i_item_sk])  [state:keyed_indexes O(Δ)]  est(rows=577.1K, maint=9544.98, state=11.08M)
            ├─ IncrementalJoin[inner, indexed](keys=[__q18.ss_sold_date_sk=__q19.d_date_sk])  [state:keyed_indexes O(Δ)]  est(rows=577.1K, maint=7045.13, state=9.29M)
            │  ├─ SourceScan(store_sales AS __q18, cols=16)  [state:source_bag O(Δ)]  est(rows=2.88M, maint=2880.40, state=2.88M)
            │  └─ IncrementalFilter(pred=(__q19.d_year = 2001))  [stateless O(Δ)]  est(rows=365.25, maint=14.61, state=73.4K)
            │     └─ SourceScan(date_dim AS __q19, cols=6)  [state:source_bag O(Δ)]  est(rows=73.0K, maint=7.30, state=73.0K)
            └─ SourceScan(item AS __q20, cols=12)  [state:source_bag O(Δ)]  est(rows=18.0K, maint=9, state=18.0K)
```
