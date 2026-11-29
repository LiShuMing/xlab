"""Cascades DBSP cost model, aggregate selection, and rewrite deduplication tests."""

import unittest

from vela_dbsp.core import relational as r
from vela_dbsp.duckdb_frontend import make_evaluator, parse
from vela_dbsp.engine.backend import Executable
from vela_dbsp.planner.cascades_backend import logical_view, optimize, plan_circuit
from vela_dbsp.planner.cost_model import DBSPCostEstimator
from vela_dbsp.planner.optimizer import TableStats
from vela_dbsp.verify.duckdb_runner import run


class CascadesCostModelTests(unittest.TestCase):
    def test_cost_model_ranks_retractable_exact_below_extrema_below_rescan(self):
        catalog = {"t": ["v"]}
        types = {"t": {"v": "BIGINT"}}
        plan, _ = parse("SELECT SUM(v), MIN(v) FROM t", catalog, types)
        agg = plan.child
        self.assertIsInstance(agg, r.Aggregate)
        estimator = DBSPCostEstimator({"t": TableStats(10_000, {"v": 5_000}, change_rate=0.01)})
        exact = estimator.estimate_plan(plan, {agg: "retractable_exact"}).cost
        extrema = estimator.estimate_plan(plan, {agg: "retractable_extrema"}).cost
        rescan = estimator.estimate_plan(plan, {agg: "group_rescan"}).cost
        self.assertLess(exact.maintenance, extrema.maintenance)
        self.assertLess(extrema.maintenance, rescan.maintenance)
        self.assertLess(exact.score, extrema.score)
        self.assertLess(extrema.score, rescan.score)

    def test_cascades_selects_aggregate_algorithms_and_matches_execution(self):
        cases = (
            ("SELECT SUM(v), COUNT(*) FROM t", "retractable_exact"),
            ("SELECT SUM(v), MIN(v), MAX(v) FROM t", "retractable_extrema"),
            ("SELECT SUM(CAST(v AS DOUBLE)) FROM t", "group_rescan"),
        )
        data = {
            "catalog": {"t": ["v"]},
            "initial": {"t": [[i] for i in range(100)]},
            "epochs": [{"t": [{"row": [50], "weight": -1}, {"row": [200], "weight": 1}]}],
        }
        for sql, expected_algorithm in cases:
            with self.subTest(sql=sql):
                report = run(sql, data)
                self.assertEqual(
                    list(report["explain"]["aggregate_algorithms"].values()),
                    [expected_algorithm],
                )
                self.assertLessEqual(
                    report["explain"]["cost"]["score"],
                    report["explain"]["original_cost"]["score"],
                )
                for epoch in report["epochs"]:
                    agg_node = next(
                        n
                        for n in epoch["optimized"]["physical_nodes"]
                        if n["operator"] == "aggregate"
                    )
                    self.assertEqual(agg_node["algorithm"], expected_algorithm)

    def test_empty_initial_table_still_selects_retractable_aggregate(self):
        data = {
            "catalog": {"t": ["v"]},
            "initial": {"t": []},
            "epochs": [
                {"t": [{"row": [10], "weight": 1}, {"row": [20], "weight": 1}]},
                {"t": [{"row": [10], "weight": -1}]},
            ],
        }
        for sql, expected in (
            ("SELECT SUM(v), COUNT(*) FROM t", "retractable_exact"),
            ("SELECT MIN(v), MAX(v) FROM t", "retractable_extrema"),
        ):
            with self.subTest(sql=sql):
                report = run(sql, data)
                self.assertEqual(
                    list(report["explain"]["aggregate_algorithms"].values()), [expected]
                )
                last = report["epochs"][-1]
                self.assertEqual(last["optimized"]["metrics"]["trace_rows_visited"], 0)

    def test_logical_view_deduplicates_rewrites_and_preserves_optimize_api(self):
        catalog = {"a": ["id", "flag"], "b": ["id", "val"]}
        types = {
            "a": {"id": "BIGINT", "flag": "BOOLEAN"},
            "b": {"id": "BIGINT", "val": "BIGINT"},
        }
        sql = (
            "SELECT a.id, SUM(b.val) AS s FROM a JOIN b ON a.id = b.id "
            "WHERE a.flag = TRUE GROUP BY a.id"
        )
        plan, _ = parse(sql, catalog, types)
        stats = {"a": TableStats(500, {"id": 500, "flag": 2}), "b": TableStats(500, {"id": 500})}
        planned = plan_circuit(plan, stats, budget=2000, source_types=types)
        lowered, explain = optimize(plan, stats, budget=2000, source_types=types)
        self.assertEqual(lowered, planned.plan)
        self.assertEqual(explain["aggregate_algorithms"], planned.explain["aggregate_algorithms"])
        # Logical view must strip physical algorithms recursively.
        stripped = logical_view(lowered)
        self.assertNotIn("indexed", repr(stripped))
        self.assertNotIn("nested_loop", repr(stripped))
        # Deduplication prevents repeated rewrite firings on the same logical shape.
        self.assertLess(explain["normalized_candidates"], 20)

    def test_executable_rejects_ineligible_aggregate_algorithm_override(self):
        catalog = {"t": ["v"]}
        types = {"t": {"v": "BIGINT"}}
        plan, _ = parse("SELECT SUM(CAST(v AS DOUBLE)) FROM t", catalog, types)
        agg = plan.child
        with self.assertRaisesRegex(ValueError, "ineligible physical aggregate algorithm"):
            Executable(
                plan,
                catalog,
                evaluator=make_evaluator(plan, types),
                checked_aggregates=True,
                source_types=types,
                incremental_aggregates=True,
                aggregate_algorithms={agg: "retractable_exact"},
            )
