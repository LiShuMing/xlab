"""Optimizer qualification using independent SQLite relational evaluation."""

import json
import random
import sqlite3
import unittest
from collections import Counter

try:
    from .optimizer import Optimizer, Rule, TableStats
    from .relational import (
        Agg,
        Aggregate,
        Distinct,
        Expr,
        Filter,
        Join,
        Order,
        Project,
        Scan,
        Sort,
        Union,
        call,
        children,
        col,
        conjunction,
        eval_expr,
        lit,
    )
except ImportError:
    from optimizer import Optimizer, Rule, TableStats
    from relational import (
        Agg,
        Aggregate,
        Distinct,
        Expr,
        Filter,
        Join,
        Order,
        Project,
        Scan,
        Sort,
        Union,
        call,
        children,
        col,
        conjunction,
        eval_expr,
        lit,
    )


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def expression_sql(expr, names):
    if expr.op == "col":
        return names[expr.value]
    if expr.op == "lit":
        if expr.value is None:
            return "NULL"
        if isinstance(expr.value, str):
            return "'" + expr.value.replace("'", "''") + "'"
        return str(int(expr.value)) if isinstance(expr.value, bool) else str(expr.value)
    operands = [expression_sql(arg, names) for arg in expr.args]
    if expr.op in {"is_null", "is_not_null"}:
        return "(" + operands[0] + (" IS NULL)" if expr.op == "is_null" else " IS NOT NULL)")
    if expr.op in {"not", "neg"}:
        return "(" + ("NOT " if expr.op == "not" else "-") + operands[0] + ")"
    symbol = {
        "add": "+",
        "sub": "-",
        "mul": "*",
        "div": "/",
        "eq": "=",
        "ne": "!=",
        "lt": "<",
        "le": "<=",
        "gt": ">",
        "ge": ">=",
        "and": "AND",
        "or": "OR",
    }[expr.op]
    return "(" + operands[0] + " " + symbol + " " + operands[1] + ")"


def relational_sql(plan):
    """Test-only SQL serializer; it never invokes the runtime expression evaluator."""
    if isinstance(plan, Scan):
        return (
            "SELECT "
            + ",".join(
                quote(raw) + " AS " + quote(name)
                for raw, name in zip(plan.columns, plan.schema, strict=True)
            )
            + " FROM "
            + quote(plan.table)
        )
    if isinstance(plan, (Join, Union)):
        left, right = relational_sql(plan.left), relational_sql(plan.right)
        if isinstance(plan, Union):
            return (
                "SELECT * FROM ("
                + left
                + ") UNION "
                + ("ALL " if plan.all else "")
                + "SELECT * FROM ("
                + right
                + ")"
            )
        names = {name: "l." + quote(name) for name in plan.left.schema}
        names.update({name: "r." + quote(name) for name in plan.right.schema})
        condition = expression_sql(plan.condition, names)
        if plan.kind in {"semi", "anti"}:
            return (
                "SELECT l.* FROM ("
                + left
                + ") l WHERE "
                + ("NOT " if plan.kind == "anti" else "")
                + "EXISTS (SELECT 1 FROM ("
                + right
                + ") r WHERE "
                + condition
                + ")"
            )
        if plan.kind == "full":
            raise ValueError("test serializer uses portable old-SQLite subset")
        return (
            "SELECT l.*,r.* FROM ("
            + left
            + ") l "
            + ("LEFT " if plan.kind == "left" else "")
            + "JOIN ("
            + right
            + ") r ON "
            + condition
        )
    child = relational_sql(plan.child)
    names = {name: quote(name) for name in plan.child.schema}
    if isinstance(plan, Filter):
        return "SELECT * FROM (" + child + ") WHERE " + expression_sql(plan.predicate, names)
    if isinstance(plan, Project):
        return (
            "SELECT "
            + ",".join(
                expression_sql(expr, names) + " AS " + quote(name) for name, expr in plan.items
            )
            + " FROM ("
            + child
            + ")"
        )
    if isinstance(plan, Distinct):
        return "SELECT DISTINCT * FROM (" + child + ")"
    if isinstance(plan, Aggregate):
        fields = [expression_sql(expr, names) + " AS " + quote(name) for name, expr in plan.groups]
        for agg in plan.aggregates:
            argument = "*" if agg.argument is None else expression_sql(agg.argument, names)
            fields.append(
                agg.function.upper()
                + "("
                + ("DISTINCT " if agg.distinct else "")
                + argument
                + ") AS "
                + quote(agg.alias)
            )
        return (
            "SELECT "
            + ",".join(fields)
            + " FROM ("
            + child
            + ")"
            + (
                " GROUP BY " + ",".join(expression_sql(expr, names) for _, expr in plan.groups)
                if plan.groups
                else ""
            )
        )
    if isinstance(plan, Sort):
        sql = "SELECT * FROM (" + child + ")"
        if plan.orders:
            sql += " ORDER BY " + ",".join(
                expression_sql(order.expression, names) + (" DESC" if order.descending else " ASC")
                for order in plan.orders
            )
        if plan.limit is not None:
            sql += " LIMIT " + str(plan.limit) + " OFFSET " + str(plan.offset)
        elif plan.offset:
            sql += " LIMIT -1 OFFSET " + str(plan.offset)
        return sql
    raise TypeError(type(plan))


def walk(plan):
    yield plan
    for child in children(plan):
        yield from walk(child)


class ExpressionTests(unittest.TestCase):
    def test_three_valued_boolean_and_numeric_prefix_sqlite(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        values = (None, 0, 1, -1, "0", "1abc", "abc", " .5z", "-0.0e3", "\u0661", "\u20031")
        for value in values:
            expected = connection.execute("SELECT NOT ?", (value,)).fetchone()[0]
            self.assertEqual(eval_expr(call("not", lit(value)), {}), expected)
            for other in values:
                for operation in ("and", "or"):
                    with self.subTest(value=value, other=other, op=operation):
                        expected = connection.execute(
                            "SELECT ? " + operation + " ?", (value, other)
                        ).fetchone()[0]
                        self.assertEqual(
                            eval_expr(call(operation, lit(value), lit(other)), {}), expected
                        )

    def test_integer_division_and_nulls(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        for left, right in (
            (5, 2),
            (-5, 2),
            (5, -2),
            (-5, -2),
            (1, 0),
            (None, 2),
            (5.0, 2),
            (5, 2.0),
        ):
            self.assertEqual(
                eval_expr(call("div", lit(left), lit(right)), {}),
                connection.execute("SELECT ? / ?", (left, right)).fetchone()[0],
            )
        huge = 10**80 + 7
        self.assertEqual(eval_expr(call("div", lit(-huge), lit(3)), {}), -(huge // 3))
        self.assertIsNone(eval_expr(call("eq", lit(None), lit(None)), {}))
        self.assertTrue(eval_expr(call("is_null", lit(None)), {}))

    def test_ir_rejects_invalid_expressions_and_names(self):
        with self.assertRaises(ValueError):
            call("random")
        with self.assertRaises(ValueError):
            call("add", lit(1))
        with self.assertRaises(ValueError):
            Filter(Scan("t", ("x",)), col("typo.x"))
        with self.assertRaises(ValueError):
            Join(Scan("t", ("x",)), Scan("t", ("x",)), lit(True))
        with self.assertRaises(ValueError):
            Project(Scan("t", ("x",)), (("x", col("t.x")), ("x", lit(1))))
        with self.assertRaises(ValueError):
            Agg("sum", None, "s")
        with self.assertRaises(ValueError):
            Sort(Scan("t", ("x",)), (), limit=-1)
        scan = Scan("t", ["x"], "alias")
        self.assertEqual(scan.schema, ("alias.x",))
        self.assertIsInstance(hash(scan), int)
        self.assertEqual(Expr("add", [col("a"), lit(1)]).refs, frozenset(("a",)))


class OptimizerTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c = (Scan(name, ("k", "v")) for name in ("a", "b", "c"))
        self.ab = call("eq", col("a.k"), col("b.k"))
        self.bc = call("eq", col("b.k"), col("c.k"))

    def test_physical_algorithm_choice_depends_on_size(self):
        plan = Join(self.a, self.b, self.ab)
        for rows, expected in ((1, "nested_loop"), (10000, "indexed")):
            result = Optimizer({"a": TableStats(rows), "b": TableStats(rows)}).optimize(plan)
            self.assertEqual(result.plan.algorithm, expected)
            self.assertLessEqual(result.cost.score, result.original_cost.score)
            json.dumps(result.explain())
        cross = Optimizer().optimize(Join(self.a, self.b, lit(True)))
        self.assertEqual(cross.plan.algorithm, "nested_loop")
        constant = Optimizer().optimize(Join(self.a, self.b, call("eq", lit(1), lit(1))))
        self.assertEqual(constant.plan.algorithm, "nested_loop")

    def test_selective_join_order_and_schema_restoration(self):
        plan = Join(Join(self.a, self.b, self.ab), self.c, self.bc)
        result = Optimizer(
            {
                "a": TableStats(10000, {"k": 1000}),
                "b": TableStats(10000, {"k": 1000}),
                "c": TableStats(1, {"k": 1}),
            }
        ).optimize(plan)
        self.assertEqual(result.plan.schema, plan.schema)
        self.assertTrue(any(item["rule"] == "inner_join_reorder" for item in result.trace))
        self.assertLess(result.cost.score, result.original_cost.score)
        self.assertIsInstance(result.plan, Project)
        self.assertEqual(len([item for item in walk(result.plan) if isinstance(item, Join)]), 2)

    def test_outer_join_where_is_a_barrier(self):
        plan = Filter(Join(self.a, self.b, self.ab, kind="left"), call("gt", col("b.v"), lit(0)))
        selected = Optimizer().optimize(plan).plan
        self.assertIsInstance(selected, Filter)
        self.assertIsInstance(selected.child, Join)
        self.assertEqual(selected.child.kind, "left")
        self.assertIsInstance(selected.child.left, Scan)
        self.assertIsInstance(selected.child.right, Scan)
        self.assertEqual(selected.child.algorithm, "indexed")
        with self.assertRaises(ValueError):
            Optimizer().optimize(
                Join(self.a, self.b, call("lt", col("a.k"), col("b.k")), kind="left")
            )

    def test_budget_zero_and_bounded_permutation_generation(self):
        plan = Join(Join(self.a, self.b, self.ab), self.c, self.bc)
        for budget in (0, 1, 3):
            result = Optimizer(budget=budget).optimize(plan)
            self.assertLessEqual(result.explored, budget)
            self.assertTrue(result.exhausted)
            self.assertEqual(result.plan.schema, plan.schema)
            self.assertTrue(
                all(
                    item.algorithm != "logical"
                    for item in walk(result.plan)
                    if isinstance(item, Join)
                )
            )

    def test_registry_plugins_and_schema_rejection(self):
        optimizer = Optimizer()
        optimizer.register(
            Rule(
                "distinct_idempotence",
                lambda node: (
                    (node.child,)
                    if isinstance(node, Distinct) and isinstance(node.child, Distinct)
                    else ()
                ),
            )
        )
        result = optimizer.optimize(Distinct(Distinct(self.a)))
        self.assertTrue(any(item["rule"] == "distinct_idempotence" for item in result.trace))
        self.assertEqual(len([item for item in walk(result.plan) if isinstance(item, Distinct)]), 1)
        bad = Optimizer(
            rules=(Rule("invalid_schema", lambda node: (Project(node, (("new", lit(1)),)),)),)
        )
        with self.assertRaisesRegex(ValueError, "schema"):
            bad.optimize(self.a)
        explored = Optimizer(
            rules=(
                Rule(
                    "explore_distinct",
                    lambda node: (
                        (node.child,)
                        if isinstance(node, Distinct) and isinstance(node.child, Distinct)
                        else ()
                    ),
                    "explore",
                ),
            )
        ).optimize(Distinct(Distinct(self.a)))
        self.assertTrue(any(item["rule"] == "explore_distinct" for item in explored.trace))

    def test_lazy_plugin_candidate_generation_is_bounded(self):
        def unending(node):
            while True:
                yield node

        result = Optimizer(budget=7, rules=(Rule("repeat", unending, "explore"),)).optimize(self.a)
        self.assertEqual(result.explored, 7)
        self.assertTrue(result.exhausted)
        self.assertEqual(result.plan.schema, self.a.schema)

    def test_projection_composition_and_inner_pushdown_sqlite_seeded(self):
        product = Join(Join(self.a, self.b, lit(True)), self.c, lit(True))
        predicate = conjunction(
            (
                self.ab,
                self.bc,
                call("gt", col("c.v"), lit(1)),
                call("or", call("is_null", col("a.v")), call("ge", col("a.v"), lit(0))),
            )
        )
        projected = Project(
            Filter(product, predicate),
            (("key", col("a.k")), ("amount", call("add", col("b.v"), col("c.v")))),
        )
        plan = Project(
            projected, (("k", col("key")), ("double", call("mul", col("amount"), lit(2))))
        )
        result = Optimizer(
            {
                "a": TableStats(1000, {"k": 100}),
                "b": TableStats(1000, {"k": 100}),
                "c": TableStats(20, {"k": 10}),
            }
        ).optimize(plan)
        self.assertEqual(result.plan.schema, ("k", "double"))
        self.assertTrue(any(item["rule"] == "filter_pushdown" for item in result.trace))
        self.assertTrue(
            any(item["rule"] == "projection_elimination_composition" for item in result.trace)
        )
        queries = relational_sql(plan), relational_sql(result.plan)
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        for name in ("a", "b", "c"):
            connection.execute("create table " + name + "(k integer,v integer)")
        rng = random.Random(629184)
        universe = [(key, value) for key in (None, 0, 1, 2) for value in (None, -1, 0, 2, 3)]
        rows = {name: [] for name in ("a", "b", "c")}
        nonempty_epochs = 0
        for epoch in range(75):
            for name in rows:
                for _ in range(rng.randrange(6)):
                    if rows[name] and (len(rows[name]) > 15 or rng.random() < 0.45):
                        rows[name].pop(rng.randrange(len(rows[name])))
                    else:
                        rows[name].append(rng.choice(universe))
                connection.execute("delete from " + name)
                connection.executemany("insert into " + name + " values (?,?)", rows[name])
            expected, actual = (Counter(connection.execute(query)) for query in queries)
            with self.subTest(epoch=epoch):
                self.assertEqual(actual, expected)
            nonempty_epochs += bool(actual)
        self.assertGreater(nonempty_epochs, 20)

    def test_unseen_schema_aggregate_distinct_sort_union_sqlite(self):
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute("create table inventory(sku integer,region text,qty integer)")
        connection.executemany(
            "insert into inventory values (?,?,?)",
            [(1, "w", 2), (1, "w", 2), (2, "e", None), (3, "e", 4), (None, "w", -1)],
        )
        scan = Scan("inventory", ("sku", "region", "qty"), alias="stock")
        filtered = Filter(
            scan,
            call("or", call("is_null", col("stock.qty")), call("gt", col("stock.qty"), lit(0))),
        )
        grouped = Aggregate(
            filtered,
            (("region", col("stock.region")),),
            (
                Agg("sum", col("stock.qty"), "total"),
                Agg("count", None, "n"),
                Agg("count", col("stock.sku"), "skus", distinct=True),
            ),
        )
        plan = Sort(Distinct(Union(grouped, grouped)), (Order(col("region")),), limit=2)
        selected = Optimizer({"inventory": TableStats(5)}).optimize(plan).plan
        self.assertEqual(
            list(connection.execute(relational_sql(selected))),
            list(connection.execute(relational_sql(plan))),
        )


if __name__ == "__main__":
    unittest.main()
