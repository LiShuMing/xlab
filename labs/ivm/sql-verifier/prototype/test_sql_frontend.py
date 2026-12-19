"""Frontend tests use unseen schemas plus actual externally supplied SQL."""

import os
import unittest
from pathlib import Path

from relational import Aggregate, Distinct, Filter, Join, Scan, Sort, col, eval_expr
from sql_frontend import SQLParseError, parse_sql


def nodes(relation):
    yield relation
    if hasattr(relation, "child"):
        yield from nodes(relation.child)
    if hasattr(relation, "left"):
        yield from nodes(relation.left)
        yield from nodes(relation.right)


class FrontendTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {"inventory": ("sku", "qty", "price"), "shipment": ("sku", "units")}

    def test_unseen_inner_join_group_alias_order_limit(self):
        plan = parse_sql(
            "SELECT i.sku code, SUM(i.qty*s.units) AS total FROM inventory AS i INNER JOIN shipment s ON i.sku=s.sku WHERE i.price>2 AND s.units IS NOT NULL GROUP BY i.sku ORDER BY total DESC NULLS LAST, code LIMIT 3 OFFSET 1",
            self.catalog,
        )
        self.assertIsInstance(plan, Sort)
        self.assertEqual((plan.limit, plan.offset), (3, 1))
        self.assertEqual(plan.schema, ("code", "total"))
        aggregate = next(node for node in nodes(plan) if isinstance(node, Aggregate))
        self.assertEqual(aggregate.aggregates[0].function, "sum")
        self.assertEqual(aggregate.aggregates[0].argument.refs, frozenset(("i.qty", "s.units")))
        join = next(node for node in nodes(plan) if isinstance(node, Join))
        self.assertEqual(join.condition.op, "eq")

    def test_comma_joins_preserve_where_for_optimizer(self):
        plan = parse_sql(
            "SELECT a.sku FROM inventory a, shipment b WHERE a.sku=b.sku", self.catalog
        )
        self.assertIsInstance(plan.child, Filter)
        self.assertEqual(plan.child.child.condition.value, True)

    def test_case_insensitive_catalog_binding(self):
        plan = parse_sql("SeLeCt A.SKU AS Result FROM INVENTORY a", {"Inventory": ("SKU", "Qty")})
        self.assertEqual(plan.items, (("result", col("a.SKU")),))
        self.assertEqual(plan.child.table, "Inventory")

    def test_distinct_and_aggregate_distinct(self):
        plan = parse_sql("SELECT DISTINCT COUNT(DISTINCT sku) n FROM inventory", self.catalog)
        self.assertIsInstance(plan, Distinct)
        self.assertTrue(plan.child.child.aggregates[0].distinct)

    def test_arithmetic_precedence_and_null_boolean(self):
        plan = parse_sql(
            "SELECT qty+price*2 result FROM inventory WHERE NOT qty=1 OR price IS NULL AND qty<>2",
            self.catalog,
        )
        self.assertEqual(
            eval_expr(plan.items[0][1], {"inventory.qty": 3, "inventory.price": 4}), 11
        )
        predicate = plan.child.predicate
        self.assertEqual(predicate.op, "or")
        self.assertEqual(predicate.args[0].op, "not")
        self.assertIsNone(eval_expr(predicate, {"inventory.qty": None, "inventory.price": 1}))

    def test_grouped_computed_expression_and_aggregate_arithmetic(self):
        plan = parse_sql(
            "SELECT sku+1 k, SUM(qty)/COUNT(*) average FROM inventory GROUP BY sku ORDER BY k",
            self.catalog,
        )
        aggregate = plan.child.child
        self.assertIsInstance(aggregate, Aggregate)
        self.assertEqual([item.function for item in aggregate.aggregates], ["sum", "count"])
        self.assertEqual(plan.child.items[0][1].refs, frozenset(("__group_0",)))

    def test_date_interval_and_comments(self):
        plan = parse_sql(
            "-- DATE 'invalid'\n SELECT sku FROM inventory WHERE '1998-09-01' <= DATE '1998-12-01' - INTERVAL '90' DAY /* trailing */",
            self.catalog,
        )
        self.assertTrue(eval_expr(plan.child.predicate, {}))
        self.assertEqual(plan.child.predicate.args[1].value, "1998-09-02")
        plan = parse_sql(
            "SELECT DATE '1993-07-01'+INTERVAL '3' MONTH future FROM inventory", self.catalog
        )
        self.assertEqual(plan.items[0][1].value, "1993-10-01")

    def test_strings_and_unary_operators(self):
        plan = parse_sql("SELECT 'don''t' label, -qty+ +price amount FROM inventory", self.catalog)
        self.assertEqual(plan.items[0][1].value, "don't")
        self.assertEqual(eval_expr(plan.items[1][1], {"inventory.qty": 3, "inventory.price": 4}), 1)

    def test_star_and_qualified_star(self):
        plan = parse_sql("SELECT a.* FROM inventory a", self.catalog)
        self.assertEqual(plan.schema, self.catalog["inventory"])
        self.assertEqual([expr.value for _, expr in plan.items], ["a.sku", "a.qty", "a.price"])

    def test_order_output_arithmetic_and_ordinal(self):
        plan = parse_sql(
            "SELECT qty amount, price cost FROM inventory ORDER BY amount+1, 2 DESC", self.catalog
        )
        self.assertEqual(plan.orders[0].expression.op, "add")
        self.assertEqual(plan.orders[0].expression.args[1].value, 1)
        self.assertEqual(plan.orders[1].expression, col("cost"))
        self.assertTrue(plan.orders[1].descending)

    def test_aggregate_default_names(self):
        plan = parse_sql(
            "SELECT COUNT(*), SUM(qty), AVG(qty), MIN(qty), MAX(qty) FROM inventory", self.catalog
        )
        self.assertEqual(plan.schema, tuple(f"expr_{number:d}" for number in range(1, 6)))

    def test_quoted_keywords_keep_column_identity(self):
        plan = parse_sql(
            'SELECT "null" AS n,"true" AS y,"from" AS z FROM "select"',
            {"select": ("null", "true", "from")},
        )
        self.assertEqual(
            tuple(expr for _, expr in plan.items),
            (col("select.null"), col("select.true"), col("select.from")),
        )

    def test_order_by_compound_uses_input_scope_before_shadowing_alias(self):
        # Bare output alias wins, while a compound expression's input column
        # wins. If that input is unselected, this backend must reject the shape.
        catalog = {"t": ("a", "b")}
        plan = parse_sql("SELECT b AS a FROM t ORDER BY a", catalog)
        self.assertEqual(plan.orders[0].expression, col("a"))
        with self.assertRaises(SQLParseError):
            parse_sql("SELECT b AS a FROM t ORDER BY a+0", catalog)
        plan = parse_sql("SELECT b AS a FROM t ORDER BY b+0", catalog)
        self.assertEqual(plan.orders[0].expression.args[0], col("a"))
        plan = parse_sql("SELECT b AS other FROM t ORDER BY other+0", catalog)
        self.assertEqual(plan.orders[0].expression.args[0], col("other"))

    def test_unknown_ambiguous_and_ungrouped_columns_rejected(self):
        for sql in (
            "SELECT missing FROM inventory",
            "SELECT sku FROM inventory a, shipment b",
            "SELECT qty,COUNT(*) FROM inventory",
            "SELECT sku,qty FROM inventory GROUP BY sku",
            "SELECT sku FROM absent",
            "SELECT a.sku FROM inventory a, inventory a",
            "SELECT a.sku,b.sku FROM inventory a,shipment b",
        ):
            with self.subTest(sql=sql), self.assertRaises(SQLParseError):
                parse_sql(sql, self.catalog)

    def test_unsupported_sql_rejected(self):
        for sql in (
            "WITH x AS (SELECT sku FROM inventory) SELECT sku FROM x",
            "SELECT x.sku FROM (SELECT sku FROM inventory) x",
            "SELECT sku FROM inventory WHERE EXISTS (SELECT sku FROM shipment)",
            "SELECT SUM(qty) OVER () FROM inventory",
            "SELECT a.sku FROM inventory a LEFT JOIN shipment b ON a.sku=b.sku",
            "SELECT SUM(qty) FROM inventory HAVING SUM(qty)>0",
            "SELECT COALESCE(qty,0) FROM inventory",
            "SELECT sku FROM inventory UNION SELECT sku FROM shipment",
            "SELECT SUM(COUNT(*)) FROM inventory",
            "SELECT sku FROM inventory ORDER BY price",
            "SELECT sku FROM inventory LIMIT -1",
            "SELECT sku FROM inventory ORDER BY 2",
            "SELECT sku FROM inventory ORDER BY -1",
            "SELECT qty ISNULL FROM inventory",
            "SELECT qty NOTNULL FROM inventory",
            "SELECT ١ FROM inventory",
            "SELECT\u2003qty FROM inventory",
            'SELECT "inventory.sku" FROM inventory',
            "SELECT sku FROM inventory; DROP TABLE inventory",
            "SELECT sku FROM inventory WHERE sku IN (1,2)",
        ):
            with self.subTest(sql=sql), self.assertRaises(SQLParseError):
                parse_sql(sql, self.catalog)

    def test_actual_three_benchmark_queries(self):
        asset_root = os.environ.get("VELA_TPC_ASSET_ROOT")
        if not asset_root:
            self.skipTest("external TPC SQL assets were not explicitly supplied")
        root = Path(asset_root)
        files = (
            ("benchmark_case/tpch/query/q01_pricing_summary_report.sql", 10, 1, None),
            ("benchmark_case/tpch/query/q03_shipping_priority.sql", 4, 3, 10),
            ("benchmark_case/tpcds_1g/query/query3.sql", 4, 3, 100),
        )
        catalog = {
            "lineitem": (
                "l_orderkey",
                "l_returnflag",
                "l_linestatus",
                "l_quantity",
                "l_extendedprice",
                "l_discount",
                "l_tax",
                "l_shipdate",
                "l_commitdate",
                "l_receiptdate",
            ),
            "orders": ("o_orderkey", "o_custkey", "o_orderdate", "o_shippriority"),
            "customer": ("c_custkey", "c_mktsegment"),
            "date_dim": ("d_date_sk", "d_year", "d_moy"),
            "store_sales": ("ss_sold_date_sk", "ss_item_sk", "ss_ext_sales_price"),
            "item": ("i_item_sk", "i_brand_id", "i_brand", "i_manufact_id"),
        }
        for relative, columns, scans, limit in files:
            with self.subTest(query=relative):
                plan = parse_sql((root / relative).read_text(encoding="utf-8"), catalog)
                self.assertIsInstance(plan, Sort)
                self.assertEqual(len(plan.schema), columns)
                self.assertEqual(sum(isinstance(node, Scan) for node in nodes(plan)), scans)
                self.assertEqual(plan.limit, limit)


if __name__ == "__main__":
    unittest.main()
