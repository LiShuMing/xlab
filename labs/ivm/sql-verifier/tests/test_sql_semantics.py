"""Compositional SQL semantics, checked against DuckDB over complete epochs."""

import json
import random
import tempfile
import unittest
from pathlib import Path

import duckdb
from vela_dbsp.cli import verify
from vela_dbsp.frontend.sql_text import normalize_sql
from vela_dbsp.verify.duckdb_runner import Verifier, run
from vela_dbsp.verify.workload import Workload


def changes(seed=7, rounds=25):
    initial = {
        "a": [
            [1, 10, "apple"],
            [1, 10, "apple"],
            [2, None, "b_c"],
            [None, -5, None],
            [3, 3, "a\nb"],
        ],
        "b": [[1, 5], [1, 20], [2, None], [None, 7]],
    }
    data = {
        "catalog": {"a": ["id", "v", "s"], "b": ["id", "v"]},
        "types": {"a": ["BIGINT", "BIGINT", "VARCHAR"], "b": ["BIGINT", "BIGINT"]},
        "initial": initial,
        "epochs": [],
    }
    state = {t: list(rows) for t, rows in initial.items()}
    rng = random.Random(seed)
    for _ in range(rounds):
        epoch = {}
        for t in state:
            updates = []
            if state[t] and rng.random() < 0.6:
                row = state[t].pop(rng.randrange(len(state[t])))
                updates.append({"row": row, "weight": -1})
            row = [rng.choice([None, 1, 2, 3]), rng.choice([None, -5, 0, 10, 20])]
            if t == "a":
                row.append(rng.choice([None, "apple", "b_c", "a\nb"]))
            updates.append({"row": row, "weight": 1})
            state[t].append(row)
            epoch[t] = updates
        data["epochs"].append(epoch)
    data["epochs"].append(
        {t: [{"row": r, "weight": -1} for r in rows] for t, rows in state.items()}
    )
    data["epochs"].append(
        {t: [{"row": r, "weight": 1} for r in rows] for t, rows in initial.items()}
    )
    return data


class SQLSemanticsTests(unittest.TestCase):
    def test_case_in_null_and_lazy_branches(self):
        sql = "SELECT id, CASE WHEN v IN (10,NULL) THEN v ELSE 0 END AS n, id NOT IN (1,NULL) AS p, CASE id WHEN 1 THEN 'one' ELSE 'other' END AS label, CASE WHEN TRUE THEN 1 ELSE v/0 END AS lazy FROM a"
        for seed in (7, 19):
            run(sql, changes(seed))

    def test_case_coerces_branch_types(self):
        result = run(
            "SELECT CASE WHEN v>0 THEN v ELSE 0.01 END AS x, COALESCE(v,0.01) AS y FROM a",
            changes(),
        )
        self.assertEqual(result["epochs"][0]["oracle_types"]["x"], "DECIMAL(21,2)")

    def test_like_substring_and_string_functions(self):
        run(
            "SELECT s LIKE 'a%' AS a,s LIKE '%_%' AS b,SUBSTRING(s,0,2) AS c,SUBSTRING(s,-2,1) AS d,UPPER(s)||LOWER(s) AS e,LENGTH(s) AS n FROM a",
            changes(),
        )
        run("SELECT SUBSTRING(s,2,-1) AS x FROM a", changes())

    def test_distinct_having_and_filtered_aggregates(self):
        run("SELECT DISTINCT id FROM a", changes())
        run(
            "SELECT id,COUNT(DISTINCT v) AS n,SUM(v) FILTER(WHERE v>0) AS total,COUNT(*) FILTER(WHERE v IS NULL) AS z FROM a GROUP BY id HAVING n>0 ORDER BY id",
            changes(),
        )
        run("SELECT MIN(s),MAX(s),MIN(v),MAX(v),AVG(v) FROM a", changes())

    def test_nonrecursive_ctes_references_and_shadowing(self):
        run(
            "WITH x AS (SELECT id,v FROM a WHERE v>0), y(key,amount) AS (SELECT id,SUM(v) FROM x GROUP BY id) SELECT x.id,y.amount FROM x JOIN y ON x.id=y.key",
            changes(),
        )
        run(
            "WITH x AS (SELECT id FROM a) SELECT q.id FROM (WITH x AS (SELECT id FROM b) SELECT id FROM x) q",
            changes(),
        )
        run(
            "WITH x AS (SELECT id,v FROM a) SELECT l.id AS l,r.id AS r FROM x l JOIN x r ON l.id=r.id WHERE l.v<r.v",
            changes(),
        )

    def test_derived_aggregation_and_group_positions(self):
        run(
            "SELECT q.id, SUM(q.total) AS total FROM (SELECT id,SUM(v) AS total FROM a GROUP BY id HAVING COUNT(*)>1) q GROUP BY 1 ORDER BY 2 DESC,1",
            changes(),
        )
        run("SELECT id AS k,COUNT(*) AS n FROM a GROUP BY k HAVING n>1", changes())

    def test_union_all_and_distinct_null_multiplicity(self):
        for op in ("UNION ALL", "UNION"):
            run(f"SELECT id FROM a {op} SELECT id FROM b", changes())

    def test_outer_on_residual_and_where_barrier(self):
        for side in ("LEFT", "RIGHT", "FULL"):
            sql = f"SELECT a.id AS a,b.id AS b,a.v AS av,b.v AS bv FROM a {side} JOIN b ON a.id=b.id AND a.v>b.v"
            report = run(sql, changes())
            self.assertTrue(report["epochs"][-1]["verified"])
            run(sql + " WHERE b.v IS NULL", changes(19))

    def test_semi_anti_non_equi_and_cross(self):
        for side in ("SEMI", "ANTI"):
            run(f"SELECT a.id,a.v FROM a {side} JOIN b ON a.id=b.id AND a.v>b.v", changes())
        run("SELECT a.id AS a,b.id AS b FROM a JOIN b ON a.v>b.v", changes())
        run("SELECT a.id AS a,b.id AS b FROM a CROSS JOIN b WHERE a.v>b.v", changes())

    def test_nested_topk_retains_membership(self):
        run(
            "SELECT q.id,q.v FROM (SELECT id,v,s FROM a ORDER BY v DESC NULLS LAST,id,s LIMIT 3) q WHERE q.v>0",
            changes(),
        )

    def test_dialect_quoting_preserves_literals_comments(self):
        sql = "SELECT v AS `order count`, '`keep`' AS s FROM a -- `comment`\n"
        normalized = normalize_sql(sql)
        self.assertIn('"order count"', normalized)
        self.assertIn("'`keep`'", normalized)
        self.assertIn("-- `comment`", normalized)
        run(sql, changes())
        self.assertEqual(normalize_sql("SELECT $$`keep`$$"), "SELECT $$`keep`$$")

    def test_iceberg_decimal_average_cte_outer_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = changes(rounds=3)
            data["sql"] = "q.sql"
            data["read_mode"] = "files"
            data["rewrite_epochs"] = [2]
            (root / "q.sql").write_text(
                "WITH x AS (SELECT id,SUM(v) AS total FROM a GROUP BY id) SELECT x.id,MAX(x.total) AS total,AVG(b.v) AS av FROM x LEFT JOIN b ON x.id=b.id AND b.v>0 GROUP BY x.id ORDER BY x.id"
            )
            (root / "case.json").write_text(json.dumps(data))
            first = verify(root / "case.json", root / "out")
            second = verify(root / "case.json", root / "out")
            self.assertEqual(second["executed_epochs"], 0)
            self.assertEqual(first["commit_id"], second["commit_id"])

    def test_subqueries_nulls_empty_sets_and_cardinality(self):
        for q in (
            "SELECT id FROM a WHERE id IN (SELECT id FROM b)",
            "SELECT id FROM a WHERE id NOT IN (SELECT id FROM b)",
            "SELECT id FROM a WHERE EXISTS(SELECT 1 FROM b WHERE b.id=a.id AND b.v<a.v)",
            "SELECT id FROM a WHERE NOT EXISTS(SELECT 1 FROM b WHERE b.id=a.id AND b.v<a.v)",
            "SELECT id FROM a WHERE EXISTS(SELECT COUNT(*) FROM b)",
            "SELECT id FROM a WHERE v>(SELECT AVG(v) FROM b)",
            "SELECT COUNT(*)+(SELECT COUNT(*) FROM b) FROM a",
        ):
            run(q, changes())
        with self.assertRaises((ValueError, duckdb.InvalidInputException)) as caught:
            run("SELECT (SELECT v FROM b) AS v FROM a", changes(rounds=0))
        self.assertIn("more than one row", str(caught.exception).lower())
        workload = Workload(changes(rounds=0))
        verifier = Verifier("SELECT (SELECT v FROM b) AS v FROM a", workload)
        try:
            for executable in verifier.executables.values():
                with self.assertRaisesRegex(ValueError, "more than one row"):
                    executable.step(workload.deltas[0])
        finally:
            verifier.close()

    def test_set_operation_counts_and_type_coercion(self):
        for operation in ("INTERSECT", "INTERSECT ALL", "EXCEPT", "EXCEPT ALL"):
            run(f"SELECT id FROM a {operation} SELECT id FROM b", changes())
        run(
            "SELECT id AS k FROM a UNION ALL SELECT CAST(id AS DECIMAL(21,2)) AS k FROM b",
            changes(),
        )

    def test_windows_rank_range_rows_and_nested_aggregates(self):
        for sql in (
            "SELECT id,RANK() OVER(PARTITION BY id ORDER BY v) AS r,DENSE_RANK() OVER(ORDER BY id) AS d FROM a",
            "SELECT id,SUM(v) OVER(PARTITION BY id ORDER BY v) AS p,AVG(v) OVER(PARTITION BY id) AS av FROM a",
            "SELECT id,SUM(SUM(v)) OVER() AS s FROM a GROUP BY id",
            "SELECT v,SUM(v) OVER(ORDER BY v ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS p FROM a",
            "SELECT s,ROW_NUMBER() OVER(ORDER BY s,id,v) AS n FROM a",
        ):
            run(sql, changes())

    def test_grouping_sets_rollup_cube_and_real_nulls(self):
        for sql in (
            "SELECT id,SUM(v) AS n,GROUPING(id) AS g FROM a GROUP BY ROLLUP(id) ORDER BY g,id",
            "SELECT id,v,COUNT(*) AS n,GROUPING(id,v) AS g FROM a GROUP BY GROUPING SETS((id),(v),()) ORDER BY g,id,v",
            "SELECT id,v,COUNT(*) AS n FROM a GROUP BY CUBE(id,v)",
        ):
            run(sql, changes())

    def test_long_in_list_and_finite_numeric_outputs(self):
        run(
            "SELECT id FROM a WHERE id IN (" + ",".join(map(str, range(500))) + ")",
            changes(rounds=0),
        )
        run("SELECT ROUND(v/3,2) AS x,ABS(v) AS y,NULLIF(v,0) AS n FROM a", changes())
        with self.assertRaisesRegex(ValueError, "nonfinite"):
            run("SELECT v/0 AS x FROM a", changes(rounds=0))

    def test_mixed_double_decimal_and_window_expression_ordering(self):
        run("SELECT AVG(v)*0.5 AS av,SUM(v)/3+0.01 AS n FROM a", changes())
        run("SELECT id,RANK() OVER(ORDER BY v/11) AS n FROM a", changes())
        report = run(
            "SELECT CAST(CAST(v AS DOUBLE)/4 AS BIGINT) AS d,CAST(v*0.25 AS BIGINT) AS n FROM t",
            {"catalog": {"t": ["v"]}, "initial": {"t": [[10], [14], [-10]]}},
        )
        self.assertEqual(report["epochs"][0]["oracle_rows"], [(2, 3), (4, 4), (-2, -3)])

    def test_unicode_simple_case_and_identifier_compatibility(self):
        values = [[v] for v in ("ß", "İ", "ΣΟΣ", "ﬃ", "é")]
        run(
            "SELECT UPPER(s) AS u,LOWER(s) AS l FROM t",
            {
                "catalog": {"t": ["s"]},
                "types": {"t": ["VARCHAR"]},
                "initial": {"t": values},
                "epochs": [{"t": [{"row": ["ß"], "weight": -1}]}],
            },
        )
        run("SELECT v AS returns FROM a", changes())
        raw = "SELECT E'a\\'`keep`' AS `x`"
        self.assertIn("`keep`", normalize_sql(raw))

    def test_iceberg_windows_grouping_and_subquery_restart(self):
        queries = [
            "WITH g AS (SELECT id,SUM(v) AS total,GROUPING(id) AS level FROM a GROUP BY ROLLUP(id)) SELECT id,total,level,DENSE_RANK() OVER(ORDER BY total DESC NULLS LAST,level) AS r FROM g ORDER BY level,id",
            "SELECT id FROM a WHERE id NOT IN(SELECT id FROM b)",
            "SELECT id FROM a WHERE NOT EXISTS(SELECT 1 FROM b WHERE a.id=b.id AND a.v>b.v)",
        ]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for i, sql in enumerate(queries):
                data = changes(rounds=3)
                data.update(sql="q.sql", read_mode="files", rewrite_epochs=[2])
                case = root / str(i)
                case.mkdir()
                (case / "q.sql").write_text(sql)
                (case / "case.json").write_text(json.dumps(data))
                first = verify(case / "case.json", case / "out")
                restart = verify(case / "case.json", case / "out")
                self.assertEqual(first["completed_epochs"], 6)
                self.assertEqual(restart["executed_epochs"], 0)
                self.assertEqual(first["commit_id"], restart["commit_id"])

    def test_unsupported_semantics_fail_explicitly(self):
        for sql in (
            "WITH RECURSIVE x AS (SELECT id FROM a) SELECT id FROM x",
            "SELECT LAG(v) OVER () FROM a",
            "SELECT id FROM a GROUP BY ROLLUP(id,id,id,id,id,id,id)",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                run(sql, changes(rounds=0))
