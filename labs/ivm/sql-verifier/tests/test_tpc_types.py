"""General typed-query regressions; no external SQL/data assets are required."""

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

import duckdb
from vela_dbsp.cli import verify
from vela_dbsp.core import relational as r
from vela_dbsp.core.typed_values import arithmetic_type
from vela_dbsp.verify.commit import read_commit, result_bag
from vela_dbsp.verify.duckdb_runner import run
from vela_dbsp.verify.workload import Workload


class TypedQueryTests(unittest.TestCase):
    def test_literal_identity_preserves_type_and_decimal_scale(self):
        self.assertNotEqual(r.lit(True), r.lit(1))
        self.assertNotEqual(r.lit(Decimal("0.06")), r.lit(Decimal("0.060")))
        self.assertEqual(len({r.lit(True), r.lit(1)}), 2)
        result = run(
            "SELECT v FROM t ORDER BY v; -- trailing comment",
            {"catalog": {"t": ["v"]}, "initial": {"t": [[1]]}},
        )
        self.assertEqual(result["epochs"][0]["oracle_rows"], [(1,)])

    def test_decimal_binding_uses_columns_instead_of_folded_nulls(self):
        self.assertEqual(arithmetic_type("mul", ("DECIMAL(15,2)", "DECIMAL(3,2)")), "DECIMAL(18,4)")
        data = {
            "catalog": {"t": ["price", "rate", "day"]},
            "types": {"t": ["DECIMAL(15,2)", "DECIMAL(15,2)", "DATE"]},
            "initial": {
                "t": [
                    ["100.01", "0.06", "1994-02-01"],
                    ["200.00", "0.08", "1994-02-01"],
                    ["100.01", "0.06", "1995-01-01"],
                ]
            },
            "epochs": [{"t": [{"row": ["100.01", "0.06", "1994-02-01"], "weight": -1}]}, {}],
        }
        sql = (
            "SELECT SUM(price*rate) AS revenue FROM t WHERE day>=DATE '1994-01-01' "
            "AND day<DATE '1994-01-01'+INTERVAL '1' YEAR AND rate BETWEEN 0.06-0.01 AND 0.06+0.01"
        )
        report = run(sql, data)
        self.assertEqual(report["epochs"][0]["oracle_rows"], [(Decimal("6.0006"),)])
        self.assertEqual(report["epochs"][1]["oracle_rows"], [(None,)])

    def test_decimal_scale_and_precision_rejection(self):
        for value in ("1.001", "NaN", 1.25):
            with self.assertRaises(ValueError):
                Workload(
                    {
                        "catalog": {"t": ["v"]},
                        "types": {"t": ["DECIMAL(7,2)"]},
                        "initial": {"t": [[value]]},
                    }
                )
        with self.assertRaises(OverflowError):
            Workload(
                {
                    "catalog": {"t": ["v"]},
                    "types": {"t": ["DECIMAL(7,2)"]},
                    "initial": {"t": [["100000.00"]]},
                }
            )
        data = {
            "catalog": {"t": ["v"]},
            "types": {"t": ["DECIMAL(15,2)"]},
            "initial": {"t": [["9999999999999.99"]]},
        }
        with self.assertRaises((duckdb.OutOfRangeException, OverflowError)):
            run("SELECT v*v AS n FROM t", data)
        huge = "999999999999999999999999999999999999.99"
        report = run(
            "SELECT SUM(v) AS n FROM t",
            {
                "catalog": {"t": ["v"]},
                "types": {"t": ["DECIMAL(38,2)"]},
                "initial": {"t": [[huge]]},
            },
        )
        self.assertEqual(report["epochs"][0]["oracle_rows"], [(Decimal(huge),)])

    def test_topk_comma_join_nulls_duplicates_and_boundary_movement(self):
        data = {
            "catalog": {"a": ["id"], "b": ["id", "value"]},
            "types": {"a": ["BIGINT"], "b": ["BIGINT", "DECIMAL(7,2)"]},
            "initial": {
                "a": [[1], [2], [3]],
                "b": [[1, "0.01"], [2, "1.25"], [3, None], [2, "1.25"]],
            },
            "epochs": [
                {
                    "b": [{"row": [2, "1.25"], "weight": -1}, {"row": [1, "9.99"], "weight": 1}],
                    "a": [{"row": [3], "weight": -1}],
                }
            ],
        }
        sql = (
            "SELECT a.id,SUM(b.value) AS total FROM a,b WHERE a.id=b.id GROUP BY a.id "
            "ORDER BY total DESC NULLS FIRST,a.id LIMIT 2"
        )
        report = run(sql, data)
        self.assertEqual(
            report["epochs"][0]["optimized"]["rows"], [(3, None), (2, Decimal("2.50"))]
        )
        self.assertEqual(
            report["epochs"][1]["optimized"]["rows"], [(1, Decimal("10.00")), (2, Decimal("1.25"))]
        )
        self.assertIn(
            "indexed", [n["algorithm"] for n in report["epochs"][0]["optimized"]["physical_nodes"]]
        )
        # Root ordering without truncation and explicit OFFSET preserve row bags.
        run(sql.replace("LIMIT 2", "LIMIT 1 OFFSET 1"), data)
        run(sql.replace("LIMIT 2", ""), data)

    def test_unnamed_aggregate_and_date_decimal_durable_result(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "q.sql").write_text("SELECT d,SUM(v) FROM t GROUP BY d ORDER BY d LIMIT 2")
            case = {
                "sql": "q.sql",
                "read_mode": "files",
                "catalog": {"t": ["d", "v"]},
                "types": {"t": ["DATE", "DECIMAL(15,2)"]},
                "initial": {"t": [["2024-02-29", "123.45"], ["2024-02-29", None]]},
                "epochs": [{"t": [{"row": ["2024-02-29", "123.45"], "weight": -1}]}],
            }
            path = root / "case.json"
            path.write_text(json.dumps(case))
            output = root / "out"
            report = verify(path, output)
            self.assertEqual(report["completed_epochs"], 2)
            first = read_commit(output)
            self.assertEqual(list(result_bag(output, first).values()), [1])
            self.assertEqual(verify(path, output)["executed_epochs"], 0)
            self.assertEqual(read_commit(output)["commit_id"], first["commit_id"])


if __name__ == "__main__":
    unittest.main()
