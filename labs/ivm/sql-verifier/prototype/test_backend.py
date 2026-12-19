"""Generic IR-to-DBSP semantic checks, independent of TPC-specific builders."""

import unittest

from backend import compile_plan
from relational import (
    Agg,
    Aggregate,
    Filter,
    Join,
    Order,
    Project,
    Scan,
    Sort,
    Union,
    call,
    col,
    lit,
)


class BackendTests(unittest.TestCase):
    def test_two_physical_joins_have_equal_results_and_different_work(self):
        catalog = {"events": ("id", "value"), "dimensions": ("id", "value")}
        left, right = (
            Scan("events", catalog["events"], "e"),
            Scan("dimensions", catalog["dimensions"], "d"),
        )
        condition = call(
            "and", call("eq", col("e.id"), col("d.id")), call("gt", col("e.value"), col("d.value"))
        )
        indexed = compile_plan(Join(left, right, condition, algorithm="indexed"), catalog)
        nested = compile_plan(Join(left, right, condition, algorithm="nested_loop"), catalog)
        base = {
            "events": {(i, i + 1): 1 for i in range(100)},
            "dimensions": {(i, i): 1 for i in range(100)},
        }
        indexed.step(base)
        nested.step(base)
        self.assertEqual(indexed.state, nested.state)
        delta = {"events": {(0, 1): -1, (0, -1): 1}, "dimensions": {(1, 1): -1, (1, 0): 1}}
        self.assertEqual(indexed.step(delta), nested.step(delta))
        self.assertEqual(indexed.state, nested.state)
        self.assertLess(indexed.metrics["join_pair_visits"], nested.metrics["join_pair_visits"])

    def test_aliases_share_one_source_and_selfjoin_cross_term(self):
        catalog = {"links": ("id", "parent")}
        left, right = Scan("links", catalog["links"], "a"), Scan("links", catalog["links"], "b")
        plan = Join(left, right, call("eq", col("a.parent"), col("b.id")), algorithm="indexed")
        executable = compile_plan(plan, catalog)
        self.assertEqual(len(executable.circuit.sources), 1)
        executable.step({"links": {(1, 2): 1, (2, 1): 1}})
        change = executable.step({"links": {(3, 3): 2}})
        self.assertEqual(change, {(3, 3, 3, 3): 4})

    def test_aggregate_distinct_null_empty_and_order(self):
        catalog = {"measurements": ("name", "value")}
        scan = Scan("measurements", catalog["measurements"])
        plan = Aggregate(
            scan,
            (),
            (
                Agg("count", None, "n"),
                Agg("sum", col("measurements.value"), "sum"),
                Agg("avg", col("measurements.value"), "avg"),
                Agg("count", col("measurements.value"), "d", distinct=True),
                Agg("min", col("measurements.value"), "min"),
                Agg("max", col("measurements.value"), "max"),
            ),
        )
        executable = compile_plan(plan, catalog)
        self.assertEqual(executable.state, {(0, None, None, 0, None, None): 1})
        base = {(None, None): 1, ("a", 4): 2, ("b", 8): 1}
        executable.step({"measurements": base})
        self.assertEqual(executable.state, {(4, 16, 16 / 3, 2, 4, 8): 1})
        executable.step({"measurements": {r: -w for r, w in base.items()}})
        self.assertEqual(executable.state, {(0, None, None, 0, None, None): 1})
        ordered = compile_plan(
            Sort(scan, (Order(col("measurements.name"), True, False),), 3, 1), catalog
        )
        ordered.step({"measurements": {(None, 0): 1, ("a", 1): 2, ("b", 1): 1, ("c", 1): 1}})
        self.assertEqual(ordered.rows(), [("b", 1), ("a", 1), ("a", 1)])

    def test_outer_null_keys_and_filter_barrier_semantics(self):
        catalog = {"lefts": ("id",), "rights": ("id",)}
        left, right = Scan("lefts", catalog["lefts"]), Scan("rights", catalog["rights"])
        join = Join(
            left,
            right,
            call("eq", col("lefts.id"), col("rights.id")),
            kind="left",
            algorithm="indexed",
        )
        plan = Filter(join, call("is_null", col("rights.id")))
        executable = compile_plan(plan, catalog)
        executable.step({"lefts": {(1,): 1, (None,): 1}, "rights": {(None,): 1}})
        self.assertEqual(executable.state, {(1, None): 1, (None, None): 1})
        delta = executable.step({"rights": {(1,): 1}})
        self.assertEqual(delta, {(1, None): -1})

    def test_union_positions_and_validation_before_source_mutation(self):
        catalog = {"a": ("x",), "b": ("y",)}
        plan = Union(Scan("a", catalog["a"]), Scan("b", catalog["b"]), all=False)
        executable = compile_plan(plan, catalog)
        executable.step({"a": {(1,): 2}, "b": {(1,): 1, (2,): 1}})
        self.assertEqual(executable.state, {(1,): 1, (2,): 1})
        with self.assertRaises(ValueError):
            executable.step({"a": {(3, 4): 1}})
        with self.assertRaises(ValueError):
            executable.step({"unknown": {(1,): 1}})
        self.assertEqual(executable.state, {(1,): 1, (2,): 1})

    def test_ordered_intermediate_and_outer_residual_changes(self):
        scan = Scan("a", ("x",))
        executable = compile_plan(
            Project(Sort(scan, (Order(col("a.x")),), 1), (("x", col("a.x")),)), {"a": ("x",)}
        )
        executable.step({"a": {(2,): 1, (1,): 1}})
        self.assertEqual(executable.state, {(1,): 1})
        executable.step({"a": {(1,): -1}})
        self.assertEqual(executable.state, {(2,): 1})
        right = Scan("b", ("x",))
        executable = compile_plan(
            Join(
                scan,
                right,
                call("and", call("eq", col("a.x"), col("b.x")), call("gt", col("a.x"), lit(1))),
                kind="left",
            ),
            {"a": ("x",), "b": ("x",)},
        )
        executable.step({"a": {(1,): 1, (2,): 1}, "b": {(1,): 1, (2,): 2}})
        self.assertEqual(executable.state, {(1, None): 1, (2, 2): 2})
        executable.step({"b": {(2,): -2}})
        self.assertEqual(executable.state, {(1, None): 1, (2, None): 1})


if __name__ == "__main__":
    unittest.main()
