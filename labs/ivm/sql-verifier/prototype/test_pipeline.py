"""End-to-end generic SQL/optimizer/DBSP qualification on unseen schemas."""

import random
import sqlite3
import unittest

from backend import compile_plan
from experiment import assert_bags, oracle_add, oracle_bag
from optimizer import Optimizer, TableStats
from optimizer_experiment import assert_rendering, selective_join_experiment
from sql_frontend import parse_sql


class GenericPipelineTests(unittest.TestCase):
    def test_seeded_unseen_queries_and_multitable_epochs(self):
        catalog = {
            "events": ("id", "account_id", "amount"),
            "accounts": ("id", "region_id", "active"),
            "regions": ("id", "label"),
        }
        sqls = (
            """SELECT r.label, SUM(e.amount) AS revenue, COUNT(*) AS n
               FROM events e INNER JOIN accounts a ON e.account_id=a.id
               INNER JOIN regions r ON a.region_id=r.id
               WHERE a.active=1 AND (e.amount>0 OR e.amount IS NULL)
               GROUP BY r.label ORDER BY revenue DESC,r.label LIMIT 3""",
            """SELECT a.id AS a_id,b.id AS b_id FROM accounts a
               JOIN accounts b ON a.region_id=b.region_id WHERE a.id<b.id
               ORDER BY a_id,b_id LIMIT 8""",
            """SELECT COUNT(*) AS n,SUM(amount) AS total,COUNT(DISTINCT account_id) AS ndv
               FROM events WHERE NOT (amount<0) OR amount IS NULL""",
            """SELECT id,-id/2 AS half FROM accounts
               WHERE active IS NOT NULL ORDER BY id,half LIMIT 8""",
        )
        stats = {
            name: TableStats(30, {column: 5 for column in columns})
            for name, columns in catalog.items()
        }
        pairs = []
        for sql in sqls:
            original = parse_sql(sql, catalog)
            selected = Optimizer(stats).optimize(original)
            self.assertEqual(original.schema, selected.plan.schema)
            pairs.append(
                (sql, compile_plan(original, catalog), compile_plan(selected.plan, catalog))
            )
        domains = {
            "events": [
                (i, None if i % 7 == 0 else i % 5, None if i % 6 == 0 else float(i - 8))
                for i in range(16)
            ],
            "accounts": [(i, None if i % 7 == 0 else i % 4, i % 2) for i in range(-2, 9)],
            "regions": [(i, None if i == 0 else "region" + str(i)) for i in range(5)],
        }
        conn = sqlite3.connect(":memory:")
        conn.executescript(
            "CREATE TABLE events(id INTEGER,account_id INTEGER,amount REAL);"
            "CREATE TABLE accounts(id INTEGER,region_id INTEGER,active INTEGER);"
            "CREATE TABLE regions(id INTEGER,label TEXT)"
        )
        tables = {name: {} for name in catalog}
        previous = [oracle_bag(conn.execute(sql).fetchall()) for sql in sqls]
        for (_sql, before, after), expected in zip(pairs, previous, strict=True):
            assert_bags(before.state, expected, "initial original")
            assert_bags(after.state, expected, "initial selected")
        rng = random.Random(20261029)
        for epoch in range(100):
            changes = {}
            for name in catalog:
                if epoch and rng.random() < 0.25:
                    continue
                row = rng.choice(domains[name])
                sign = -1 if tables[name].get(row, 0) and rng.random() < 0.45 else 1
                changes[name] = {row: sign}
                tables[name] = oracle_add(tables[name], changes[name])
            for name, columns in catalog.items():
                conn.execute(f'DELETE FROM "{name}"')
                rows = [row for row, count in tables[name].items() for _ in range(count)]
                conn.executemany(
                    f'INSERT INTO "{name}" VALUES ({",".join("?" for _ in columns)})', rows
                )
            for index, (sql, before, after) in enumerate(pairs):
                expected_rows = conn.execute(sql).fetchall()
                expected = oracle_bag(expected_rows)
                delta = oracle_add(expected, previous[index], -1)
                for label, executable in (("original", before), ("selected", after)):
                    with self.subTest(epoch=epoch, query=index, plan=label):
                        assert_bags(executable.step(changes), delta, label + "/delta")
                        assert_bags(executable.state, expected, label + "/contents")
                        assert_rendering(executable, expected_rows, label)
                previous[index] = expected
        conn.close()

    def test_measured_selectivity_reduction_and_complete_results(self):
        report = selective_join_experiment(size=1000, changed=100)
        epoch = report["measurements"][1]
        self.assertEqual(epoch["original_work"]["join_pair_visits"], 400)
        self.assertEqual(epoch["optimized_work"]["join_pair_visits"], 2)
        self.assertTrue(epoch["verified_against_sqlite"])


if __name__ == "__main__":
    unittest.main()
