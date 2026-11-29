"""Equality-correlated scalar aggregates versus complete DuckDB recomputation."""

import json
import tempfile
import unittest
from pathlib import Path

from vela_dbsp.cli import verify
from vela_dbsp.duckdb_frontend import parse
from vela_dbsp.verify.duckdb_runner import run


def workload():
    initial = {
        "a": [[1, 8], [1, 8], [2, None], [None, 4], [3, 5]],
        "b": [[1, 4], [1, 12], [1, None], [2, None], [None, 7]],
    }
    return {
        "catalog": {"a": ["k", "v"], "b": ["k", "v"]},
        "initial": initial,
        "epochs": [
            {"b": [{"row": [1, 12], "weight": -1}]},
            {"b": [{"row": [2, None], "weight": -1}]},
            {
                "a": [{"row": [3, 5], "weight": -1}, {"row": [4, 10], "weight": 1}],
                "b": [{"row": [4, 5], "weight": 1}, {"row": [1, 20], "weight": 1}],
            },
            {"b": [{"row": [1, 20], "weight": -1}, {"row": [1, 4], "weight": -1}]},
            {"b": [{"row": [1, None], "weight": -1}, {"row": [None, 7], "weight": -1}]},
            {"b": [{"row": [4, 5], "weight": -1}]},
            {"b": [{"row": row, "weight": 1} for row in initial["b"]]},
        ],
    }


class ScalarSubqueryTests(unittest.TestCase):
    def test_empty_count_expression_null_keys_and_last_match_deletion(self):
        for expression in (
            "COUNT(*)",
            "COUNT(*)+2",
            "COUNT(DISTINCT i.v)",
            "COALESCE(SUM(i.v),9)",
            "CASE WHEN COUNT(*)=0 THEN 13 ELSE MIN(i.v) END",
            "0.2*AVG(i.v)",
            "SUM(i.v) FILTER(WHERE i.v>5)",
        ):
            with self.subTest(expression=expression):
                result = run(
                    f"SELECT o.k,o.v,(SELECT {expression} FROM b i WHERE i.k=o.k) AS s FROM a o",
                    workload(),
                )
                self.assertTrue(all(e["verified"] for e in result["epochs"]))

    def test_multiple_keys_expressions_self_join_and_where(self):
        for sql in (
            "SELECT o.k,o.v FROM a o WHERE o.v < (SELECT AVG(i.v) FROM b i WHERE i.k=o.k)",
            "SELECT o.k,(SELECT SUM(i.v) FROM b i "
            "WHERE i.k=o.k AND i.v=o.v AND i.v>0) AS s FROM a o",
            "SELECT o.k,(SELECT COUNT(*) FROM b i WHERE i.k+1=o.k+1) AS n FROM a o",
            "SELECT o.k,(SELECT MIN(i.v) FROM a i WHERE i.k=o.k) AS m FROM a o",
            "SELECT o.k,(SELECT COUNT(*) FROM b i WHERE k=o.k) AS n FROM a o",
            "SELECT o.k,(SELECT COUNT(*) FROM b i WHERE o.k=i.k) AS n FROM a o",
            "SELECT o.k,SUM((SELECT COUNT(*) FROM b i WHERE i.k=o.k)) AS n FROM a o GROUP BY o.k",
            "SELECT o.k,x.v,(SELECT COUNT(*) FROM b i WHERE i.k=x.k) AS n "
            "FROM a o LEFT JOIN b x ON o.k=x.k",
            "WITH x AS (SELECT k,v FROM b) SELECT o.k,"
            "(SELECT COUNT(*) FROM x i WHERE i.k=o.k) AS n FROM a o",
        ):
            with self.subTest(sql=sql):
                run(sql, workload())

    def test_nested_uncorrelated_scopes_are_not_mistaken_for_outer_references(self):
        for inner in (
            "WITH x AS (SELECT k,v FROM b) SELECT COUNT(k) FROM x",
            "SELECT COUNT(*) FROM b WHERE v<(SELECT MAX(v) FROM b)",
            "SELECT COUNT(*) FROM b WHERE EXISTS(SELECT k FROM a WHERE a.k=b.k)",
        ):
            with self.subTest(inner=inner):
                run(f"SELECT o.k,({inner}) AS n FROM a o", workload())

    def test_rejects_non_equality_and_outer_aggregate_arguments(self):
        data = workload()
        types = {t: {c: "BIGINT" for c in columns} for t, columns in data["catalog"].items()}
        for inner in (
            "SELECT SUM(i.v) FROM b i WHERE i.k>o.k",
            "SELECT SUM(i.v+o.v) FROM b i WHERE i.k=o.k",
            "SELECT i.v FROM b i WHERE i.k=o.k",
            "SELECT SUM(i.v) FROM b i WHERE i.k=o.k OR i.v=2",
            "SELECT SUM(i.v) FROM b i WHERE i.k=o.k GROUP BY i.k",
        ):
            with self.subTest(inner=inner), self.assertRaises(ValueError):
                parse(f"SELECT o.k,({inner}) AS n FROM a o", data["catalog"], types)

    def test_real_iceberg_signed_deltas_and_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = workload()
            data.update(sql="query.sql", read_mode="files", rewrite_epochs=[3])
            (root / "query.sql").write_text(
                "SELECT o.k,o.v,(SELECT COUNT(*)+2 FROM b i WHERE i.k=o.k) AS n,"
                "(SELECT 0.2*AVG(i.v) FROM b i WHERE i.k=o.k) AS av FROM a o"
            )
            (root / "case.json").write_text(json.dumps(data))
            first = verify(root / "case.json", root / "out", budget=0)
            restart = verify(root / "case.json", root / "out", budget=0)
            self.assertEqual(first["completed_epochs"], 8)
            self.assertTrue(any(e["optimized"]["delta"] for e in first["epochs"][1:]))
            self.assertEqual(restart["executed_epochs"], 0)
            self.assertEqual(first["commit_id"], restart["commit_id"])
