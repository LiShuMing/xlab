"""Bounded Cascades inner-join reordering, barrier safety, and budget tests."""

import time
import unittest

from vela_dbsp.duckdb_frontend import parse
from vela_dbsp.planner.cascades_backend import plan_circuit
from vela_dbsp.planner.optimizer import TableStats
from vela_dbsp.verify.duckdb_runner import run


class CascadesJoinReorderTests(unittest.TestCase):
    def test_star_join_reorders_selective_dimension_before_large_fact_join(self):
        # Write the worst-case FROM order: big1 x big2 first, selective small_dim last.
        # Every big1/big2 row shares join key k=1 so joining big1 and big2 first
        # produces 60 * 60 = 3600 pairs, whereas filtering small_dim first produces 1 row.
        data = {
            "catalog": {
                "big1": ["id", "k", "dim_id", "val"],
                "big2": ["id", "k", "amt"],
                "small_dim": ["id", "keep"],
            },
            "types": {
                "big1": ["BIGINT", "BIGINT", "BIGINT", "BIGINT"],
                "big2": ["BIGINT", "BIGINT", "BIGINT"],
                "small_dim": ["BIGINT", "BOOLEAN"],
            },
            "initial": {
                "big1": [[i, 1, 1 if i == 0 else 2, i] for i in range(60)],
                "big2": [[i, 1, i * 2] for i in range(60)],
                "small_dim": [[1, True], [2, False]],
            },
            "epochs": [
                {
                    "big1": [{"row": [60, 1, 1, 60], "weight": 1}],
                    "big2": [{"row": [0, 1, 0], "weight": -1}],
                },
                {
                    "small_dim": [
                        {"row": [1, True], "weight": -1},
                        {"row": [1, False], "weight": 1},
                    ]
                },
            ],
        }
        sql = (
            "SELECT big1.id, big2.id AS b2, big1.val + big2.amt AS total "
            "FROM big1 "
            "JOIN big2 ON big1.k = big2.k "
            "JOIN small_dim ON big1.dim_id = small_dim.id "
            "WHERE small_dim.keep = TRUE"
        )
        report = run(sql, data)
        self.assertEqual(report["status"], "verified")
        self.assertGreater(report["explain"]["join_reorder_candidates"], 0)
        self.assertLess(
            report["explain"]["cost"]["score"],
            report["explain"]["original_cost"]["score"],
        )
        # Reordered plan avoids materializing the 60x60 big1-big2 intermediate product.
        first = report["epochs"][0]
        self.assertLess(
            first["optimized"]["metrics"]["join_pair_visits"],
            first["original"]["metrics"]["join_pair_visits"] // 10,
        )

    def test_self_join_three_table_residual_and_constant_false_predicate(self):
        data = {
            "catalog": {"a": ["id", "x"], "b": ["id", "y"], "c": ["id", "z"]},
            "initial": {
                "a": [[1, 2], [2, 5], [1, 3]],
                "b": [[1, 3], [2, 1]],
                "c": [[1, 5], [2, 6]],
            },
            "epochs": [
                {
                    "a": [{"row": [1, 2], "weight": -1}, {"row": [2, 4], "weight": 1}],
                    "c": [{"row": [2, 5], "weight": 1}],
                }
            ],
        }
        sql_three_way = (
            "SELECT a.id, a.x, b.y, c.z FROM a "
            "JOIN b ON a.id = b.id "
            "JOIN c ON b.id = c.id "
            "WHERE a.x + b.y = c.z"
        )
        self.assertEqual(run(sql_three_way, data)["status"], "verified")

        sql_self = (
            "SELECT a1.id AS id1, a2.id AS id2, b.y FROM a a1 "
            "JOIN a a2 ON a1.id = a2.id "
            "JOIN b ON a2.id = b.id "
            "WHERE a1.x < a2.x"
        )
        self.assertEqual(run(sql_self, data)["status"], "verified")

        sql_const_false = "SELECT a.id, b.y FROM a JOIN b ON a.id = b.id WHERE 1 = 0"
        false_report = run(sql_const_false, data)
        self.assertEqual(false_report["status"], "verified")
        self.assertEqual(false_report["epochs"][0]["oracle_rows"], [])

    def test_disconnected_cross_join_and_non_inner_barriers_remain_exact(self):
        data = {
            "catalog": {
                "a": ["id", "k"],
                "b": ["id", "k"],
                "c": ["id", "k"],
                "d": ["id", "k"],
            },
            "initial": {
                "a": [[1, 10], [2, 20], [3, None]],
                "b": [[1, 10], [4, 40]],
                "c": [[10, 1], [30, 3]],
                "d": [[10, 1]],
            },
            "epochs": [
                {
                    "b": [{"row": [1, 10], "weight": -1}, {"row": [2, 20], "weight": 1}],
                    "d": [{"row": [10, 1], "weight": -1}, {"row": [20, 2], "weight": 1}],
                }
            ],
        }
        queries = (
            # Two disconnected inner-join components combined by cross join.
            "SELECT a.id AS aid, b.id AS bid, c.id AS cid, d.id AS did "
            "FROM a JOIN b ON a.id = b.id CROSS JOIN c JOIN d ON c.id = d.id",
            # Outer join barrier must not be crossed by inner-join reordering.
            "SELECT a.id AS aid, b.id AS bid, c.id AS cid "
            "FROM a LEFT JOIN b ON a.id = b.id "
            "JOIN c ON a.k = c.id",
            # Semi / anti subquery barriers.
            "SELECT a.id AS aid, c.id AS cid FROM a JOIN c ON a.k = c.id "
            "WHERE a.id NOT IN (SELECT b.id FROM b)",
            # Aggregate barrier inside derived table.
            "SELECT g.k, c.id AS cid FROM "
            "(SELECT a.k, COUNT(*) AS n FROM a JOIN b ON a.id = b.id GROUP BY a.k) g "
            "JOIN c ON g.k = c.id",
        )
        for sql in queries:
            with self.subTest(sql=sql):
                report = run(sql, data)
                self.assertEqual(report["status"], "verified")

    def test_large_eight_and_ten_table_joins_finish_quickly_within_budget(self):
        for table_count in (8, 10):
            with self.subTest(tables=table_count):
                names = [f"t{i}" for i in range(table_count)]
                catalog = {name: ["k", "v"] for name in names}
                types = {name: {"k": "BIGINT", "v": "BIGINT"} for name in names}
                # Star schema centered on t0, written with large tables first.
                joins = " ".join(f"JOIN t{i} ON t0.k = t{i}.k" for i in range(1, table_count))
                sql = f"SELECT t0.k, t{table_count - 1}.v FROM t0 {joins}"
                plan, _ = parse(sql, catalog, types)
                stats = {
                    f"t{i}": TableStats(10_000 if i < 3 else 50, {"k": 100})
                    for i in range(table_count)
                }
                start = time.perf_counter()
                planned = plan_circuit(plan, stats, budget=2000, source_types=types)
                elapsed = time.perf_counter() - start
                self.assertLess(elapsed, 2.0)
                self.assertGreater(planned.explain["join_reorder_candidates"], 0)
                self.assertLessEqual(
                    planned.explain["cost"]["score"],
                    planned.explain["original_cost"]["score"],
                )

                # budget=0 must disable join reordering while still producing a valid plan.
                zero = plan_circuit(plan, stats, budget=0, source_types=types)
                self.assertEqual(zero.explain["join_reorder_candidates"], 0)
                self.assertEqual(zero.explain["normalized_candidates"], 0)
