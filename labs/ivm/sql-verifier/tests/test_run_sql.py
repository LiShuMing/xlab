"""Exercise the reusable SQL runner as an actual standalone subprocess."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import vela_dbsp

SCRIPT = Path(vela_dbsp.__file__).resolve().with_name("run_sql.py")


class SQLCommandTests(unittest.TestCase):
    def invoke(self, sql, workload, output=False):
        with tempfile.TemporaryDirectory(prefix="optd-sql-cli-") as temporary:
            directory = Path(temporary)
            sql_path, input_path = directory / "query.sql", directory / "input.json"
            sql_path.write_text(sql, encoding="utf-8")
            input_path.write_text(json.dumps(workload), encoding="utf-8")
            command = [
                sys.executable,
                str(SCRIPT),
                "--sql",
                str(sql_path),
                "--input",
                str(input_path),
                "--budget",
                "50",
            ]
            report_path = directory / "nested" / "report.json"
            if output:
                command += ["--output", str(report_path)]
            result = subprocess.run(command, text=True, capture_output=True, timeout=20)
            report = json.loads(report_path.read_text()) if report_path.exists() else None
            return result, report

    def test_initial_update_delete_and_empty_epochs(self):
        data = {
            "catalog": {"sales": ["id", "amount"]},
            "types": {"sales": ["BIGINT", "BIGINT"]},
            "initial": {"sales": [[1, 10], [1, 10], [2, None]]},
            "epochs": [
                {"sales": [{"row": [1, 10], "weight": -1}, {"row": [1, 14], "weight": 1}]},
                {
                    "sales": [
                        {"row": [1, 10], "weight": -1},
                        {"row": [1, 14], "weight": -1},
                        {"row": [2, None], "weight": -1},
                    ]
                },
                {},
            ],
        }
        result, report = self.invoke(
            "SELECT count(*) AS n,sum(amount) AS total FROM sales", data, output=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "verified")
        self.assertEqual(len(report["epochs"]), 4)
        self.assertEqual(
            [epoch["oracle_rows"] for epoch in report["epochs"]],
            [[[3, 20.0]], [[3, 24.0]], [[0, None]], [[0, None]]],
        )
        for epoch in report["epochs"]:
            self.assertTrue(epoch["verified"])
            self.assertEqual(epoch["original"]["rows"], epoch["optimized"]["rows"])
            self.assertIn("join_pair_visits", epoch["optimized"]["metrics"])
        self.assertEqual(report["epochs"][3]["optimized"]["delta"], [])
        self.assertEqual(report["environment"]["duckdb"], "1.1.3")

    def test_join_multitable_change_and_stdout_report(self):
        data = {
            "catalog": {"orders": ["id", "value"], "eligible": ["id"]},
            "initial": {"orders": [[1, 5], [2, 8], [None, 9]], "eligible": [[1], [None]]},
            "epochs": [
                {"orders": [{"row": [2, 10], "weight": 1}], "eligible": [{"row": [2], "weight": 1}]}
            ],
        }
        sql = "SELECT o.id AS id,o.value AS amount FROM orders o JOIN eligible e ON o.id=e.id "
        result, _ = self.invoke(sql, data)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertCountEqual(report["epochs"][1]["oracle_rows"], [[1, 5], [2, 8], [2, 10]])
        self.assertCountEqual(report["epochs"][1]["optimized"]["rows"], [[1, 5], [2, 8], [2, 10]])
        self.assertTrue(
            all(item["weight"] == 1 for item in report["epochs"][1]["optimized"]["delta"])
        )

    def test_unsupported_sql_and_types_reject(self):
        data = {"catalog": {"t": ["id"]}, "initial": {"t": [[1]]}}
        for sql in (
            "WITH RECURSIVE x AS (SELECT id FROM t) SELECT id FROM x",
            "SELECT CAST(id AS DATE) AS d FROM t",
            "SELECT id%2 AS remainder FROM t",
        ):
            result, _ = self.invoke(sql, data)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["status"], "error")
            self.assertNotIn("Traceback", result.stderr)
        data["types"] = {"t": ["NUMERIC"]}
        result, _ = self.invoke("SELECT id FROM t", data)
        self.assertEqual(result.returncode, 2)

    def test_invalid_workload_rejects_unknown_count_weight_and_underflow(self):
        cases = (
            ({"catalog": {"t": ["id"]}, "initial": {"typo": [[1]]}}, "unknown tables"),
            ({"catalog": {"t": ["id"]}, "initial": {"t": [[1, 2]]}}, "column count"),
            (
                {"catalog": {"t": ["id"]}, "epochs": [{"t": [{"row": [1], "weight": True}]}]},
                "weight",
            ),
            (
                {"catalog": {"t": ["id"]}, "epochs": [{"t": [{"row": [1], "weight": -1}]}]},
                "retraction",
            ),
            (
                {"catalog": {"t": ["id"]}, "types": {"t": ["INTEGER"]}, "initial": {"t": [["1"]]}},
                "declared type",
            ),
        )
        for data, message in cases:
            with self.subTest(message=message):
                result, report = self.invoke("SELECT id FROM t", data, output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(message, json.loads(result.stderr)["message"])
                self.assertIsNone(report)


if __name__ == "__main__":
    unittest.main()
