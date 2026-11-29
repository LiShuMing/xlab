"""Offline harness contracts use invented SQL, never private benchmark text."""

import contextlib
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import duckdb
from vela_dbsp.tpc.tpc_validation import epochs, inventory, read_sql, run_benchmark
from vela_dbsp.verify.workload import Workload


class BenchmarkHarnessTests(unittest.TestCase):
    def test_inventory_retains_original_hash_and_unsupported_queries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sql = "SELECT a.id FROM a ORDER BY a.id LIMIT 2; -- invented test SQL\n"
            for n in range(1, 23):
                path = root / "benchmark_case/tpch/query" / f"q{n:02d}_invented.sql"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(sql)
            for n in range(1, 100):
                path = root / "benchmark_case/tpcds_1g/query" / f"query{n}.sql"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("SELECT MEDIAN(id) FROM a" if n == 99 else sql)
            records = inventory(root, {s: {"a": {"id": "BIGINT"}} for s in ("tpch", "tpcds")})
            self.assertEqual(len(records), 121)
            self.assertEqual(sum(r["status"] == "compiles" for r in records), 120)
            self.assertEqual(records[0]["sql_sha256"], hashlib.sha256(sql.encode()).hexdigest())
            self.assertEqual(records[-1]["status"], "unsupported")
            with self.assertRaises(ValueError):
                read_sql(root, "../outside.sql")

    def test_executed_failure_is_not_reported_as_unexecuted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for suite, numbers in (("tpch", range(1, 23)), ("tpcds_1g", range(1, 100))):
                for n in numbers:
                    name = f"q{n:02d}_invented.sql" if suite == "tpch" else f"query{n}.sql"
                    path = root / "assets/benchmark_case" / suite / "query" / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("SELECT id FROM a")
            database = root / "generated.duckdb"
            with duckdb.connect(str(database)) as connection:
                connection.execute("CREATE TABLE a(id BIGINT)")
                connection.execute("INSERT INTO a VALUES(1)")
            with (
                patch(
                    "vela_dbsp.tpc.tpc_validation.verify",
                    side_effect=ValueError("injected verification failure"),
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                report = run_benchmark(
                    root / "assets",
                    root / "out",
                    generated_tpch=database,
                    generated_tpcds=database,
                    queries=["tpch_q1"],
                )
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["coverage"][0]["e2e_status"], "failed")
            self.assertEqual(report["summary"]["e2e"], {"failed": 1, "not_executed": 120})

    def test_lifecycle_handles_duplicates_nulls_empty_and_restore(self):
        schema = {"lineitem": {"l_extendedprice": "DECIMAL(15,2)", "id": "BIGINT"}}
        initial = {"lineitem": [["0.01", 1], ["0.01", 1]]}
        changes = epochs(initial, schema, 7, 14)
        work = Workload(
            {
                "catalog": {"lineitem": list(schema["lineitem"])},
                "types": {"lineitem": list(schema["lineitem"].values())},
                "initial": initial,
                "epochs": changes,
            }
        )
        self.assertEqual(len(initial["lineitem"]), 2)
        self.assertFalse(work.states[6]["lineitem"])
        self.assertEqual(work.states[8], work.states[0])
        with self.assertRaises(ValueError):
            epochs(initial, schema, 7, 1)


class JoinedSamplingTests(unittest.TestCase):
    def test_join_keys_predicates_and_physical_duplicates(self):
        from vela_dbsp.tpc.tpc_sampling import joined_sample

        with duckdb.connect() as connection:
            connection.execute("CREATE TABLE a(k BIGINT,v BIGINT)")
            connection.execute("CREATE TABLE b(k BIGINT)")
            connection.execute("INSERT INTO a VALUES (0,0),(8,10),(8,10)")
            connection.execute("INSERT INTO b VALUES (1),(8),(8)")
            schema = {"a": {"k": "BIGINT", "v": "BIGINT"}, "b": {"k": "BIGINT"}}
            initial, metadata = joined_sample(
                connection,
                "SELECT x.k,SUM(x.v) AS s FROM a x JOIN b y ON x.k=y.k "
                "WHERE x.v>5 GROUP BY x.k HAVING SUM(x.v)>0 ORDER BY s DESC LIMIT 1",
                schema,
                20,
            )
        self.assertEqual(metadata["kind"], "generator_joined")
        self.assertEqual(metadata["selected_join_tuples"], 4)
        self.assertEqual(initial, {"a": [[8, 10], [8, 10]], "b": [[8], [8]]})

    def test_empty_or_complex_sampling_retains_explanation(self):
        from vela_dbsp.tpc.tpc_sampling import joined_sample

        with duckdb.connect() as connection:
            connection.execute("CREATE TABLE a(k BIGINT)")
            connection.execute("INSERT INTO a VALUES (1)")
            for sql in (
                "SELECT k FROM a WHERE k>5",
                "WITH x AS (SELECT k FROM a) SELECT k FROM x",
                "SELECT x.k FROM a x LEFT JOIN a y ON x.k=y.k",
            ):
                rows, metadata = joined_sample(connection, sql, {"a": {"k": "BIGINT"}}, 2)
                self.assertEqual(rows, {"a": [[1]]})
                self.assertEqual(metadata["kind"], "generator_prefix")
                self.assertTrue(metadata["reason"])

    def test_empty_scalar_aggregate_is_not_effective_coverage(self):
        from vela_dbsp.tpc.tpc_sampling import coverage_metrics

        records = [
            {"epoch": i, "oracle_rows": [[0, None]], "optimized": {"delta": []}} for i in range(7)
        ]
        result = coverage_metrics(records)
        self.assertTrue(result["has_nonempty_result"])
        self.assertFalse(result["differs_from_empty_input"])
        self.assertFalse(result["has_output_changes"])
        records[0]["oracle_rows"] = [[3, 9]]
        records[1]["optimized"]["delta"] = [{"row": [4, 10], "weight": 1}]
        result = coverage_metrics(records)
        self.assertTrue(result["differs_from_empty_input"])
        self.assertEqual(result["changed_maintenance_epochs"], [1])


class CorrelatedWitnessTests(unittest.TestCase):
    def test_targeted_retractions_restore_valid_source_state(self):
        from vela_dbsp.tpc.tpc_validation import SCHEMAS, witnesses
        from vela_dbsp.tpc.tpc_witnesses import CORRELATED

        for query in CORRELATED:
            tables = (
                ("part", "lineitem")
                if query == "tpch_q17"
                else ("part", "supplier", "partsupp", "nation", "region")
                if query == "tpch_q2"
                else ("part", "supplier", "partsupp", "nation", "lineitem")
            )
            schema = {table: SCHEMAS[table] for table in tables}
            initial = witnesses(query, schema, 7)
            changes = epochs(initial, schema, 7, 12, query=query)
            workload = Workload(
                {
                    "catalog": {t: list(c) for t, c in schema.items()},
                    "types": {t: list(c.values()) for t, c in schema.items()},
                    "initial": initial,
                    "epochs": changes,
                }
            )
            with self.subTest(query=query):
                self.assertTrue(any(changes[3].values()))
                self.assertTrue(all(not rows for rows in workload.states[6].values()))
                self.assertEqual(workload.states[0], workload.states[8])
                # Fixture mutation and epoch generation cannot alter caller input.
                self.assertEqual(initial, witnesses(query, schema, 7))
