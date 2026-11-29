"""Text EXPLAIN rendering and CLI observability tests for incremental DBSP plans."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from vela_dbsp.planner.explain import PRESET_SCHEMAS, explain_sql
from vela_dbsp.verify.duckdb_runner import run


class PlanExplainTests(unittest.TestCase):
    def test_explain_renders_incremental_operators_states_and_costs(self):
        types, stats = PRESET_SCHEMAS["tpch"]
        catalog = {table: list(cols) for table, cols in types.items()}
        sql = (
            "SELECT l_returnflag, l_linestatus, SUM(l_extendedprice) AS rev, "
            "MIN(l_discount) AS min_disc, COUNT(*) AS cnt "
            "FROM lineitem WHERE l_shipdate <= DATE '1998-09-02' "
            "GROUP BY l_returnflag, l_linestatus "
            "ORDER BY l_returnflag, l_linestatus"
        )
        text, planned = explain_sql(sql, catalog, types, stats=stats, verbose=True)
        self.assertIn("DBSP Incremental Plan (cascades.planner.CascadesPlanner", text)
        self.assertIn("RetractableAggregate[retractable_extrema]", text)
        self.assertIn("state:group_extrema_heap", text)
        self.assertIn("IncrementalFilter", text)
        self.assertIn("SourceScan(lineitem", text)
        self.assertIn("Original Logical Plan:", text)
        self.assertIn("Cascades Rule Firings", text)
        self.assertEqual(planned.explain["explain_text"].splitlines()[0], text.splitlines()[0])

    def test_explain_text_is_embedded_and_json_serializable_in_runner(self):
        data = {
            "catalog": {"a": ["id", "v"], "b": ["id", "k"]},
            "initial": {
                "a": [[i, i * 10] for i in range(50)],
                "b": [[i, i * 100] for i in range(50)],
            },
            "epochs": [{"a": [{"row": [0, 0], "weight": -1}]}],
        }
        report = run("SELECT a.id, SUM(a.v) AS s FROM a JOIN b ON a.id = b.id GROUP BY a.id", data)
        text = report["explain"]["explain_text"]
        self.assertIn("IncrementalJoin[inner, indexed]", text)
        self.assertIn("RetractableAggregate[retractable_exact]", text)
        # Report must remain strictly JSON-serializable.
        json.dumps(report, allow_nan=False)

    def test_cli_explain_supports_case_presets_and_rejects_bad_sql(self):
        tests = Path(__file__).resolve().parent
        case = tests.parent / "cases" / "revenue.json"
        res_case = subprocess.run(
            [sys.executable, "-m", "vela_dbsp", "explain", "--case", str(case)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_case.returncode, 0, res_case.stderr)
        self.assertIn("Selected Incremental Plan:", res_case.stdout)
        self.assertIn("IncrementalJoin[inner,", res_case.stdout)
        self.assertIn("RetractableAggregate[retractable_exact]", res_case.stdout)

        query_file = tests / "fixtures" / "top_customers.sql"
        res_tpch = subprocess.run(
            [
                sys.executable,
                "-m",
                "vela_dbsp",
                "explain",
                "--sql",
                str(query_file),
                "--preset",
                "tpch",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_tpch.returncode, 0, res_tpch.stderr)
        self.assertIn("TopKPartitionRescan(limit=10", res_tpch.stdout)
        self.assertIn("RetractableAggregate[retractable_exact]", res_tpch.stdout)

        res_tpcds = subprocess.run(
            [
                sys.executable,
                "-m",
                "vela_dbsp",
                "explain",
                "--sql",
                "SELECT d.d_year, i.i_brand_id, SUM(ss.ss_ext_sales_price) AS sum_agg "
                "FROM date_dim d JOIN store_sales ss ON d.d_date_sk = ss.ss_sold_date_sk "
                "JOIN item i ON ss.ss_item_sk = i.i_item_sk "
                "WHERE i.i_manufact_id = 989 AND d.d_moy = 11 "
                "GROUP BY d.d_year, i.i_brand_id ORDER BY d.d_year, sum_agg DESC LIMIT 100",
                "--preset",
                "tpcds",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_tpcds.returncode, 0, res_tpcds.stderr)
        self.assertIn("IncrementalJoin[inner, indexed]", res_tpcds.stdout)

        bad = subprocess.run(
            [
                sys.executable,
                "-m",
                "vela_dbsp",
                "explain",
                "--sql",
                "SELECT MEDIAN(l_quantity) FROM lineitem",
                "--preset",
                "tpch",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn('"status": "error"', bad.stderr)
