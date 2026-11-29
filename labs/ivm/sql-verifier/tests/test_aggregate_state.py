"""Exact retractable state must match rescan results and DuckDB signed deltas."""

import random
import unittest

from vela_dbsp.duckdb_frontend import make_evaluator, parse
from vela_dbsp.engine.aggregate_nodes import ExtremaAccumulator
from vela_dbsp.engine.backend import Executable
from vela_dbsp.verify.duckdb_runner import run


def randomized(seed):
    rng = random.Random(seed)
    initial = [[1, 10], [1, 10], [None, None], [2, -5]]
    rows = list(initial)
    epochs = []
    for _ in range(30):
        delta = []
        if rows:
            row = rows.pop(rng.randrange(len(rows)))
            delta.append({"row": row, "weight": -1})
        for _ in range(2):
            row = [rng.choice([None, 1, 2]), rng.choice([None, -5, 0, 10])]
            rows.append(row)
            delta.append({"row": row, "weight": 1})
        epochs.append({"t": delta})
    epochs.append({"t": [{"row": row, "weight": -1} for row in rows]})
    epochs.append({"t": [{"row": row, "weight": 1} for row in initial]})
    return {"catalog": {"t": ["k", "v"]}, "initial": {"t": initial}, "epochs": epochs}


class AggregateStateTests(unittest.TestCase):
    def test_distinct_filtered_nullable_randomized_and_empty_groups(self):
        projections = (
            "COUNT(*),COUNT(v),SUM(v),AVG(v)",
            "COUNT(DISTINCT v),SUM(DISTINCT v),AVG(DISTINCT v)",
            "COUNT(*) FILTER(WHERE v IS NULL),SUM(v) FILTER(WHERE v>0),"
            "AVG(DISTINCT v) FILTER(WHERE v>0)",
        )
        for seed in (7, 19):
            for projection in projections:
                for grouping in ("", " GROUP BY k HAVING COUNT(*)>0"):
                    with self.subTest(seed=seed, projection=projection, grouping=grouping):
                        result = run(f"SELECT {projection} FROM t{grouping}", randomized(seed))
                        for epoch in result["epochs"]:
                            nodes = epoch["optimized"]["physical_nodes"]
                            self.assertTrue(
                                any(n.get("algorithm") == "retractable_exact" for n in nodes)
                            )
                            self.assertTrue(
                                all(
                                    n["algorithm"] == "group_rescan"
                                    for n in epoch["original"]["physical_nodes"]
                                    if n["operator"] == "aggregate"
                                )
                            )

    def test_retractable_extrema_randomized_mixed_distinct_and_filtered(self):
        projections = (
            "MIN(v),MAX(v)",
            "SUM(v),COUNT(*),MIN(v),MAX(v)",
            "MIN(DISTINCT v),MAX(DISTINCT v),MIN(v) FILTER(WHERE v>0),MAX(v) FILTER(WHERE v<10)",
        )
        for seed in (7, 19):
            for projection in projections:
                for grouping in ("", " GROUP BY k HAVING COUNT(*)>0"):
                    with self.subTest(seed=seed, projection=projection, grouping=grouping):
                        result = run(f"SELECT {projection} FROM t{grouping}", randomized(seed))
                        for epoch in result["epochs"]:
                            nodes = epoch["optimized"]["physical_nodes"]
                            self.assertTrue(
                                any(n.get("algorithm") == "retractable_extrema" for n in nodes)
                            )
                            self.assertTrue(
                                all(
                                    n["algorithm"] == "group_rescan"
                                    for n in epoch["original"]["physical_nodes"]
                                    if n["operator"] == "aggregate"
                                )
                            )

    def test_one_row_update_does_not_rescan_thousand_row_group(self):
        result = run(
            "SELECT SUM(v),COUNT(*),AVG(v) FROM t",
            {
                "catalog": {"t": ["v"]},
                "initial": {"t": [[v] for v in range(1000)]},
                "epochs": [{"t": [{"row": [500], "weight": -1}]}],
            },
        )
        last = result["epochs"][-1]
        self.assertEqual(last["original"]["metrics"]["trace_rows_visited"], 999)
        self.assertEqual(last["optimized"]["metrics"]["trace_rows_visited"], 0)
        self.assertEqual(last["optimized"]["metrics"]["aggregate_argument_evaluations"], 2)
        self.assertEqual(last["optimized"]["metrics"]["aggregate_value_updates"], 3)

    def test_extrema_one_row_update_does_not_rescan_thousand_row_group(self):
        result = run(
            "SELECT SUM(v),MIN(v),MAX(v) FROM t",
            {
                "catalog": {"t": ["v"]},
                "initial": {"t": [[v] for v in range(1000)]},
                "epochs": [
                    # Delete non-extrema row, then delete active MIN and MAX rows.
                    {"t": [{"row": [500], "weight": -1}]},
                    {"t": [{"row": [0], "weight": -1}, {"row": [999], "weight": -1}]},
                    {"t": [{"row": [-10], "weight": 1}, {"row": [2000], "weight": 1}]},
                ],
            },
        )
        for epoch in result["epochs"][1:]:
            nodes = epoch["optimized"]["physical_nodes"]
            aggregate = next(n for n in nodes if n["operator"] == "aggregate")
            self.assertEqual(aggregate["algorithm"], "retractable_extrema")
            self.assertEqual(epoch["optimized"]["metrics"]["trace_rows_visited"], 0)
        self.assertEqual(result["epochs"][1]["original"]["metrics"]["trace_rows_visited"], 999)
        self.assertEqual(result["epochs"][2]["oracle_rows"], [(498001, 1, 998)])
        self.assertEqual(result["epochs"][3]["oracle_rows"], [(499991, -10, 2000)])

    def test_extrema_multitype_decimal_varchar_date_bool_and_double(self):
        result = run(
            "SELECT MIN(d),MAX(d),MIN(s),MAX(s),MIN(dt),MAX(dt),MIN(b),MAX(b),"
            "MIN(CAST(n AS DOUBLE) / 2),MAX(CAST(n AS DOUBLE) / 2) FROM t",
            {
                "catalog": {"t": ["d", "s", "dt", "b", "n"]},
                "types": {"t": ["DECIMAL(38,2)", "VARCHAR", "DATE", "BOOLEAN", "BIGINT"]},
                "initial": {
                    "t": [
                        ["10.50", "beta", "2024-05-01", True, 0],
                        ["-2.25", "alpha", "2023-01-15", False, -2],
                        ["-2.25", "gamma", "2025-12-31", True, 4],
                        [None, None, None, None, None],
                    ]
                },
                "epochs": [
                    # Delete one duplicate minimum decimal; minimum must remain -2.25.
                    {
                        "t": [
                            {"row": ["-2.25", "alpha", "2023-01-15", False, -2], "weight": -1},
                            {"row": ["0.00", "alpha", "2024-01-01", False, 0], "weight": 1},
                        ]
                    },
                    # Remove remaining minimum decimal and maximum string/date.
                    {
                        "t": [
                            {"row": ["-2.25", "gamma", "2025-12-31", True, 4], "weight": -1},
                        ]
                    },
                    # Drain all non-NULL rows -> all extrema recover to SQL NULL.
                    {
                        "t": [
                            {"row": ["10.50", "beta", "2024-05-01", True, 0], "weight": -1},
                            {"row": ["0.00", "alpha", "2024-01-01", False, 0], "weight": -1},
                        ]
                    },
                ],
            },
        )
        self.assertEqual(result["status"], "verified")
        for epoch in result["epochs"]:
            aggregate = next(
                n for n in epoch["optimized"]["physical_nodes"] if n["operator"] == "aggregate"
            )
            self.assertEqual(aggregate["algorithm"], "retractable_extrema")
            self.assertEqual(epoch["optimized"]["metrics"]["trace_rows_visited"], 0)
        self.assertEqual(result["epochs"][-1]["oracle_rows"], [(None,) * 10])

    def test_extrema_heap_compacts_tombstones_under_churn(self):
        min_acc = ExtremaAccumulator(is_max=False)
        max_acc = ExtremaAccumulator(is_max=True)
        for i in range(500):
            min_acc.update(None, i, 1)
            max_acc.update(None, i, 1)
        for i in range(490):
            min_acc.update(None, i, -1)
            max_acc.update(None, i, -1)
        self.assertLessEqual(len(min_acc.heap), 2 * len(min_acc.counts) + 64)
        self.assertLessEqual(len(max_acc.heap), 2 * len(max_acc.counts) + 64)
        self.assertEqual(min_acc.result(None), 490)
        self.assertEqual(max_acc.result(None), 499)
        with self.assertRaisesRegex(ValueError, "underflow"):
            min_acc.update(None, 490, -2)

    def test_decimal_cancellation_wide_sum_and_null_recovery(self):
        result = run(
            "SELECT SUM(v),AVG(v),SUM(DISTINCT v),COUNT(v) FROM t",
            {
                "catalog": {"t": ["v"]},
                "types": {"t": ["DECIMAL(38,2)"]},
                "initial": {"t": [["99999999999999999999999999999999999.99"], ["-0.01"]]},
                "epochs": [
                    {
                        "t": [
                            {"row": ["99999999999999999999999999999999999.99"], "weight": -1},
                            {"row": [None], "weight": 1},
                        ]
                    },
                    {"t": [{"row": ["-0.01"], "weight": -1}]},
                    {"t": [{"row": ["0.02"], "weight": 1}]},
                ],
            },
        )
        self.assertEqual(result["status"], "verified")
        run(
            "SELECT SUM(v),AVG(v) FROM t",
            {"catalog": {"t": ["v"]}, "initial": {"t": [[2**63 - 1], [2**63 - 1]]}},
        )

    def test_floating_sum_avg_use_explicit_rescan_fallback(self):
        for sql in (
            "SELECT SUM(CAST(v AS DOUBLE)) FROM t",
            "SELECT AVG(CAST(v AS DOUBLE)),MIN(v) FROM t",
        ):
            with self.subTest(sql=sql):
                result = run(sql, randomized(7))
                nodes = result["epochs"][0]["optimized"]["physical_nodes"]
                aggregate = next(n for n in nodes if n["operator"] == "aggregate")
                self.assertEqual(aggregate["algorithm"], "group_rescan")

    def test_count_overflow_checks_consolidated_state(self):
        types = {"t": {"v": "BIGINT"}}
        catalog = {"t": ["v"]}
        plan, _ = parse("SELECT COUNT(*) FROM t", catalog, types)
        executable = Executable(
            plan,
            catalog,
            evaluator=make_evaluator(plan, types),
            checked_aggregates=True,
            source_types=types,
            incremental_aggregates=True,
        )
        with self.assertRaises(OverflowError):
            executable.step({"t": {(1,): 2**63}})
