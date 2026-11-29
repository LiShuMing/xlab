"""Observable frontend and restart contracts across responsibility boundaries."""

import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import sqlglot
from vela_dbsp.cli import verify
from vela_dbsp.duckdb_frontend import (
    Binder,
    evaluate,
    infer,
    integer,
    make_evaluator,
    parse,
    types_of,
)
from vela_dbsp.verify.duckdb_runner import Verifier
from vela_dbsp.verify.workload import Workload


def workload():
    """Include duplicates, NULLs, simultaneous edits, empty input and restoration."""
    initial = [[1, 10], [1, 10], [2, None]]
    return {
        "catalog": {"t": ["id", "v"]},
        "types": {"t": ["BIGINT", "BIGINT"]},
        "initial": {"t": initial},
        "epochs": [
            {"t": [{"row": [1, 10], "weight": -1}, {"row": [2, 5], "weight": 1}]},
            {
                "t": [
                    {"row": [1, 10], "weight": -1},
                    {"row": [2, None], "weight": -1},
                    {"row": [2, 5], "weight": -1},
                ]
            },
            {"t": [{"row": row, "weight": 1} for row in initial]},
        ],
    }


class FrontendContractTests(unittest.TestCase):
    def test_facade_keeps_typed_evaluation_and_lazy_branches(self):
        schema = {"t": {"id": "BIGINT", "v": "BIGINT"}}
        plan, kinds = parse(
            "SELECT CASE WHEN id=1 THEN v ELSE v/0 END AS n FROM t", {"t": ["id", "v"]}, schema
        )
        expression = plan.items[0][1]
        bound_row = dict(zip(plan.child.schema, [1, 10]))
        self.assertEqual(types_of(plan, schema), kinds)
        self.assertEqual(infer(expression, dict(zip(plan.child.schema, ["BIGINT"] * 2))), "DOUBLE")
        self.assertEqual(make_evaluator(plan, schema)(expression, bound_row), 10.0)
        self.assertEqual(evaluate(expression, bound_row, {expression: "DOUBLE"}), 10.0)
        self.assertEqual(integer(-(2**63)), -(2**63))
        with self.assertRaises(OverflowError):
            integer(True)

    def test_binding_preserves_input_ast_and_cte_environment(self):
        data = Workload(workload())
        query = sqlglot.parse_one(
            "WITH x AS (SELECT id,v FROM t) "
            "SELECT id,SUM(v) AS total,GROUPING(id) AS level FROM x GROUP BY ROLLUP(id)",
            read="duckdb",
        )
        before = query.dump()
        external, _ = parse("SELECT id FROM t", data.catalog, data.types)
        ctes = {"unrelated": external}
        plan = Binder(data.catalog, data.types).query(query, ctes)
        self.assertEqual(query.dump(), before)
        self.assertEqual(ctes, {"unrelated": external})
        # Another compilation must allocate the same identities independently.
        again = Binder(data.catalog, data.types).query(query, ctes)
        self.assertEqual(plan, again)

    def test_shared_aggregate_and_window_references_across_epochs(self):
        queries = (
            "SELECT id,SUM(v) OVER(PARTITION BY id ORDER BY v) AS a,"
            "SUM(v) OVER(PARTITION BY id ORDER BY v) AS b FROM t",
            "SELECT id,SUM(v) AS a,SUM(v) AS b,"
            "SUM(SUM(v)) OVER() AS x,SUM(SUM(v)) OVER() AS y FROM t GROUP BY id",
            "SELECT id,SUM(v) FILTER(WHERE v>0) AS a,"
            "SUM(v) FILTER(WHERE v>0) AS b FROM t GROUP BY ROLLUP(id)",
        )
        for sql in queries:
            with self.subTest(sql=sql):
                data = Workload(workload())
                verifier = Verifier(sql, data)
                try:
                    for epoch, (state, delta) in enumerate(zip(data.states, data.deltas)):
                        record = verifier.step(state, delta, epoch)
                        expected = Counter(record["oracle_rows"])
                        self.assertTrue(record["verified"])
                        for executable in verifier.executables.values():
                            self.assertEqual(executable.state, expected)
                finally:
                    verifier.close()

    def test_changed_extracted_code_rejects_existing_committed_output(self):
        modules = (
            "query_binder.py",
            "select_binder.py",
            "scalar_binder.py",
            "scalar_subquery.py",
            "aggregate_nodes.py",
            "grouping.py",
            "expression_types.py",
            "expression_evaluator.py",
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            case = workload()
            case["sql"] = "query.sql"
            (root / "query.sql").write_text("SELECT id,SUM(v) AS total FROM t GROUP BY id")
            (root / "case.json").write_text(json.dumps(case))
            verify(root / "case.json", root / "out")
            original_read = Path.read_bytes
            for module in modules:

                def changed_read(path):
                    content = original_read(path)
                    return (
                        content + b"\n# changed implementation\n"
                        if path.name == module
                        else content
                    )

                with self.subTest(module=module), patch.object(Path, "read_bytes", changed_read):
                    with self.assertRaisesRegex(ValueError, "identity differs"):
                        verify(root / "case.json", root / "out")
