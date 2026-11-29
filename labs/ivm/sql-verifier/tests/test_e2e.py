"""Executable contracts for the DuckDB/Cascades/Iceberg integration."""

import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import duckdb
from vela_dbsp.cli import verify
from vela_dbsp.verify.commit import read_commit, result_bag, writer_lock
from vela_dbsp.verify.duckdb_runner import Verifier, run
from vela_dbsp.verify.iceberg_source import IcebergSource
from vela_dbsp.verify.workload import Workload


def workload(seed=7, epochs=6):
    rng = random.Random(seed)
    data = {
        "catalog": {
            "sales": ["id", "customer_id", "amount"],
            "customers": ["id", "region_id", "active"],
            "regions": ["id", "label"],
        },
        "types": {
            "sales": ["BIGINT"] * 3,
            "customers": ["BIGINT", "BIGINT", "BOOLEAN"],
            "regions": ["BIGINT", "VARCHAR"],
        },
        "initial": {
            "sales": [[1, 1, 10], [1, 1, 10], [2, None, None]],
            "customers": [[1, 1, True], [2, 2, False]],
            "regions": [[1, "east"], [2, "west"], [None, None]],
        },
        "epochs": [],
    }
    state = {name: list(rows) for name, rows in data["initial"].items()}
    for epoch in range(epochs):
        changes = {}
        for name in state:
            if name == "sales":
                row = [
                    rng.randrange(5),
                    rng.choice([None, 1, 2]),
                    rng.choice([None, -1, 0, 10, 20]),
                ]
            elif name == "customers":
                row = [
                    rng.choice([1, 2]),
                    rng.choice([None, 1, 2]),
                    rng.choice([True, False, None]),
                ]
            else:
                row = [rng.choice([None, 1, 2]), rng.choice([None, "east", "west"])]
            if state[name] and rng.random() < 0.45:
                old = state[name].pop(rng.randrange(len(state[name])))
                changes.setdefault(name, []).append({"row": old, "weight": -1})
            if rng.random() < 0.8:
                state[name].append(row)
                changes.setdefault(name, []).append({"row": row, "weight": 1})
        data["epochs"].append(changes)
    return data


SQLS = [
    "SELECT id,amount FROM sales WHERE amount > 0",
    "SELECT s.id AS sale,c.id AS customer FROM sales s JOIN customers c ON s.customer_id=c.id",
    "SELECT r.label,SUM(s.amount) AS revenue,COUNT(*) AS n FROM sales s "
    "JOIN customers c ON s.customer_id=c.id JOIN regions r ON c.region_id=r.id "
    "WHERE c.active=TRUE GROUP BY r.label",
    "SELECT COUNT(*) AS n,COUNT(amount) AS nn,SUM(amount) AS total FROM sales",
    "SELECT a.id AS a_id,b.id AS b_id FROM customers a JOIN customers b ON a.region_id=b.region_id "
    "WHERE a.id < b.id",
]


class DuckDBTests(unittest.TestCase):
    def test_real_sql_multitable_epochs(self):
        for seed in (7, 19):
            for sql in SQLS:
                report = run(sql, workload(seed, 100))
                self.assertEqual(len(report["epochs"]), 101)
                self.assertEqual(report["explain"]["planner"], "cascades.planner.CascadesPlanner")
                self.assertTrue(report["explain"]["rules"])

    def test_wide_sum_and_negative_source_rejection(self):
        data = {"catalog": {"t": ["v"]}, "initial": {"t": [[2**63 - 1], [2**63 - 1]]}}
        report = run("SELECT SUM(v) AS total FROM t", data)
        self.assertEqual(report["epochs"][0]["oracle_rows"], [(2 * (2**63 - 1),)])
        self.assertEqual(report["epochs"][0]["oracle_types"], {"total": "HUGEINT"})
        with self.assertRaisesRegex(ValueError, "retraction"):
            run(
                "SELECT v FROM t",
                {"catalog": {"t": ["v"]}, "epochs": [{"t": [{"row": [1], "weight": -1}]}]},
            )

    def test_unsupported_or_ambiguous_sql_is_rejected(self):
        data = {"catalog": {"t": ["v"]}, "initial": {"t": [[1]]}}
        for sql in [
            "SELECT v%2 AS n FROM t",
            "SELECT v FROM t WHERE (",
            "SELECT v AS n,v AS n FROM t",
            "SELECT other.t.v FROM t",
            "SELECT v FROM t WHERE v",
            "SELECT v FROM t ORDER BY v+1",
            "SELECT SUM(v) OVER (ROWS 1 PRECEDING) AS s FROM t",
            "SELECT MEDIAN(v) AS n FROM t",
            "SELECT v FROM t; SELECT v FROM t",
            "SELECT CAST(v AS BLOB) AS v FROM t",
        ]:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                run(sql, data)

    def test_overflow_and_budget_zero(self):
        with self.assertRaises(duckdb.OutOfRangeException):
            run(
                "SELECT v+1 AS v FROM t", {"catalog": {"t": ["v"]}, "initial": {"t": [[2**63 - 1]]}}
            )
        report = run(SQLS[1], workload(7, 2), budget=0)
        self.assertTrue(report["epochs"][-1]["verified"])
        for budget in (-1, True):
            with self.assertRaises(ValueError):
                run(SQLS[1], workload(7, 0), budget=budget)

    def test_indexed_path_really_executes_and_reduces_join_work(self):
        data = {
            "catalog": {"a": ["id", "keep"], "b": ["id"]},
            "types": {"a": ["BIGINT", "BOOLEAN"], "b": ["BIGINT"]},
            "initial": {"a": [[i, i == 1] for i in range(200)], "b": [[i] for i in range(200)]},
            "epochs": [
                {
                    "a": [
                        {"row": [1, True], "weight": -1},
                        {"row": [1, False], "weight": 1},
                        {"row": [2, False], "weight": -1},
                        {"row": [2, True], "weight": 1},
                    ],
                    "b": [{"row": [1], "weight": -1}, {"row": [201], "weight": 1}],
                }
            ],
        }
        report = run("SELECT a.id FROM a JOIN b ON a.id=b.id WHERE a.keep=TRUE", data)
        first = report["epochs"][0]
        self.assertIn(
            "indexed", [node["algorithm"] for node in first["optimized"]["physical_nodes"]]
        )
        self.assertEqual(first["original"]["metrics"]["join_pair_visits"], 40000)
        self.assertLess(first["optimized"]["metrics"]["join_pair_visits"], 10)
        self.assertEqual(report["epochs"][1]["oracle_rows"], [(2,)])


class IcebergTests(unittest.TestCase):
    def test_arrow_batch_boundaries_preserve_whole_epoch(self):
        with tempfile.TemporaryDirectory() as temp:
            w = Workload(workload(7, 5))
            source = IcebergSource(Path(temp), w)
            vectors = source.prepare([3])
            for size in (1, 2, 7):
                source.batch_size = size
                verifier = Verifier(SQLS[2], w)
                previous = {name: None for name in w.catalog}
                try:
                    for epoch, vector in enumerate(vectors):
                        changes, _ = source.delta(previous, vector, "files")
                        baseline, _ = source.delta(previous, vector, "snapshot")
                        self.assertEqual(changes, baseline)
                        self.assertTrue(
                            verifier.step(source.read(vector), changes, epoch)["verified"]
                        )
                        previous = vector
                finally:
                    verifier.close()

    def test_five_queries_two_seeds_hundred_real_snapshot_epochs(self):
        for seed in (7, 19):
            with tempfile.TemporaryDirectory() as temp:
                w = Workload(workload(seed, 100))
                source = IcebergSource(Path(temp), w)
                vectors = source.prepare([50])
                verifiers = [Verifier(sql, w) for sql in SQLS]
                previous = {name: None for name in w.catalog}
                try:
                    for epoch, vector in enumerate(vectors):
                        current = source.read(vector)
                        self.assertEqual(current, w.states[epoch])
                        fast, metrics = source.delta(previous, vector, "files")
                        baseline, _ = source.delta(previous, vector, "snapshot")
                        self.assertEqual(fast, baseline)
                        self.assertEqual(metrics["mode"], "files")
                        for verifier in verifiers:
                            self.assertTrue(verifier.step(current, fast, epoch)["verified"])
                        previous = vector
                finally:
                    for verifier in verifiers:
                        verifier.close()

    def case(self, root, mode="files"):
        data = workload(19, 5)
        data.update({"sql": "query.sql", "read_mode": mode, "rewrite_epochs": [2]})
        (root / "query.sql").write_text(SQLS[2])
        path = root / "case.json"
        path.write_text(json.dumps(data))
        return path

    def test_snapshot_files_and_cold_idempotent_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            case = self.case(root)
            outputs = []
            for mode in ("snapshot", "files"):
                data = json.loads(case.read_text())
                data["read_mode"] = mode
                case.write_text(json.dumps(data))
                output = root / mode
                report = verify(case, output)
                self.assertEqual(report["completed_epochs"], 6)
                committed = read_commit(output)
                outputs.append(result_bag(output, committed))
                rerun = verify(case, output)
                self.assertEqual(rerun["executed_epochs"], 0)
                self.assertEqual(rerun["commit_id"], committed["commit_id"])
                self.assertTrue(rerun["resumed_from_checkpoint"])
                self.assertEqual(rerun["replayed_source_rows"], 0)
                self.assertEqual(rerun["checkpoint_sha256"], committed["trace_sha256"])
                self.assertGreater(rerun["checkpoint_load_ms"], 0)
                self.assertEqual(rerun["cold_rebuild_ms"], 0.0)
                replay = verify(case, output, resume_mode="replay")
                self.assertFalse(replay["resumed_from_checkpoint"])
                self.assertGreater(replay["cold_rebuild_ms"], 0)
                self.assertEqual(replay["commit_id"], committed["commit_id"])
            self.assertEqual(*outputs)

    def test_actual_process_exit_at_publication_boundaries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            case = self.case(root)
            for phase in ("after_compute", "after_result", "before_manifest", "after_manifest"):
                output = root / phase
                script = (
                    "import os; from vela_dbsp.cli import verify; "
                    f"verify({str(case)!r},{str(output)!r},"
                    f"fault=lambda phase: os._exit(71) if phase=={phase!r} else None)"
                )
                result = subprocess.run(
                    [sys.executable, "-c", script], timeout=60, capture_output=True
                )
                self.assertEqual(result.returncode, 71, result.stderr.decode())
                committed = read_commit(output)
                self.assertEqual(committed is not None, phase == "after_manifest")
                report = verify(case, output)
                self.assertEqual(report["completed_epochs"], 6)
                self.assertEqual(verify(case, output)["executed_epochs"], 0)

    def test_restart_from_noninitial_commit_preserves_complete_result(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            case = self.case(root)
            output = root / "out"
            completed = 0

            def fail(phase):
                nonlocal completed
                if phase == "after_compute":
                    completed += 1
                    if completed == 4:
                        raise RuntimeError("injected late computation failure")

            with self.assertRaisesRegex(RuntimeError, "injected late"):
                verify(case, output, fault=fail)
            self.assertEqual(read_commit(output)["epoch"], 2)
            resumed = verify(case, output)
            self.assertEqual(resumed["executed_epochs"], 3)
            clean = root / "clean"
            verify(case, clean)
            self.assertEqual(
                result_bag(output, read_commit(output)), result_bag(clean, read_commit(clean))
            )
            self.assertEqual(verify(case, output)["executed_epochs"], 0)

    def test_checksum_identity_and_writer_lock_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            case = self.case(root)
            output = root / "out"
            with writer_lock(output), self.assertRaises(RuntimeError):
                verify(case, output)
            verify(case, output)
            data = json.loads(case.read_text())
            data["initial"]["sales"].append([9, 1, 5])
            case.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "identity"):
                verify(case, output)
            committed = read_commit(output)
            (output / committed["result"]).write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "checksum"):
                read_commit(output)

    def test_ancestry_and_schema_change_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            data = workload(7, 2)
            w = Workload(data)
            source = IcebergSource(Path(temp), w)
            vectors = source.prepare()
            self.assertEqual(
                source.delta(vectors[0], vectors[0], "files")[0], {name: {} for name in w.catalog}
            )
            table = source.table("sales")
            with table.update_schema() as update:
                from pyiceberg.types import LongType

                update.add_column("added", LongType())
            with self.assertRaisesRegex(ValueError, "schema"):
                source.read(vectors[-1])

    def test_actual_rewrite_is_zero_delta_and_file_reader_reads_less(self):
        with tempfile.TemporaryDirectory() as temp:
            data = {
                "catalog": {"t": ["v"]},
                "initial": {"t": [[1], [1], [None]]},
                "epochs": [{"t": [{"row": [2], "weight": 1}]}, {}],
            }
            source = IcebergSource(Path(temp), Workload(data))
            vectors = source.prepare([2])
            delta, fast = source.delta(vectors[0], vectors[1], "files")
            reference, full = source.delta(vectors[0], vectors[1], "snapshot")
            self.assertEqual(delta, reference)
            self.assertLess(fast["files_read"], full["files_read"])
            self.assertGreater(fast["read_bytes"], 0)
            self.assertNotEqual(vectors[1], vectors[2])
            delta, rewrite = source.delta(vectors[1], vectors[2], "files")
            self.assertEqual(delta, {"t": {}})
            self.assertGreater(rewrite["files_read"], 0)
            self.assertEqual(source.read(vectors[2]), source.read(vectors[1]))

    def test_delete_manifest_unknown_snapshot_and_uuid_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            w = Workload({"catalog": {"t": ["v"]}, "initial": {"t": [[1]]}})
            source = IcebergSource(Path(temp), w)
            vectors = source.prepare()
            snapshot_type = type(source.table("t").current_snapshot())
            # A synthetic manifest exercises the fail-closed gate; no delete-file support is claimed.
            with patch.object(
                snapshot_type, "manifests", return_value=[SimpleNamespace(content=1)]
            ):
                with self.assertRaisesRegex(ValueError, "delete manifest"):
                    source.read(vectors[0])
            with self.assertRaises(ValueError):
                source.read({"t": 123})
            table = source.table("t")
            source.catalog.drop_table(("verify", "t"))
            source.catalog.create_table(("verify", "t"), schema=table.schema())
            with self.assertRaisesRegex(ValueError, "UUID"):
                source.read(vectors[0])


if __name__ == "__main__":
    unittest.main()
