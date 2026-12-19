"""Deterministic edge cases and independent SQLite differential qualification."""

import json
import random
import sqlite3
import unittest

try:
    from .ivm import (
        Circuit,
        Distinct,
        Filter,
        Group,
        Join,
        Map,
        SetOp,
        Source,
        TopK,
        Union,
        add,
        bag,
        difference,
    )
except ImportError:
    from ivm import (
        Circuit,
        Distinct,
        Filter,
        Group,
        Join,
        Map,
        SetOp,
        Source,
        TopK,
        Union,
        add,
        bag,
        difference,
    )


def padded(left, right):
    return (left if left is not None else (None, None)) + (
        right if right is not None else (None, None)
    )


class BagTests(unittest.TestCase):
    def test_signed_arithmetic_and_validation(self):
        self.assertEqual(bag([(1,), (1,), (None,)]), {(1,): 2, (None,): 1})
        self.assertEqual(bag({(1,): -2, (2,): 0}), {(1,): -2})
        self.assertEqual(add({(1,): -2}, {(1,): 1}), {(1,): -1})
        self.assertEqual(difference({(1,): 2}, {(1,): 3}), {(1,): -1})
        for invalid in (True, False, 1.0, "1"):
            with self.assertRaises(TypeError):
                bag({(1,): invalid})
        with self.assertRaises(TypeError):
            bag([1])

    def test_atomic_source_prevalidation(self):
        a, b = Source("a"), Source("b")
        graph = Circuit({"a": a, "b": b})
        graph.step({"a": {(1,): 2}, "b": {(2,): 1}})
        for changes in ({"a": {(1,): -1}, "b": {(3,): -1}}, {"a": {(1,): -1}, "b": {(2,): True}}):
            with self.assertRaises((ValueError, TypeError)):
                graph.step(changes)
            self.assertEqual(a.state, {(1,): 2})
            self.assertEqual(b.state, {(2,): 1})
        with self.assertRaises(ValueError):
            graph.step({"typo": {}})
        graph.step({})
        self.assertEqual(a.delta, {})
        self.assertTrue(all(value == 0 for value in graph.metrics.values()))

    def test_duplicate_source_names(self):
        with self.assertRaises(ValueError):
            Circuit({"x": Union(Source("a"), Source("a"))})


class LinearAndSetTests(unittest.TestCase):
    def test_projection_collisions_union_distinct(self):
        source = Source("s")
        projected = Map(Filter(source, lambda row: row[0] > 0), lambda row: (row[1],))
        twice = Union(projected, projected)
        unique = Distinct(twice)
        circuit = Circuit({"all": twice, "distinct": unique})
        self.assertEqual(
            circuit.step({"s": bag([(1, "a"), (2, "a"), (-1, "b")])}),
            {"all": {("a",): 4}, "distinct": {("a",): 1}},
        )
        self.assertEqual(circuit.step({"s": {(1, "a"): -1}})["distinct"], {})
        self.assertEqual(circuit.step({"s": {(2, "a"): -1}})["distinct"], {("a",): -1})
        self.assertEqual(unique.state, {})

    def test_set_multiplicity_thresholds_and_null(self):
        a, b = Source("a"), Source("b")
        operations = {
            kind: SetOp(a, b, kind)
            for kind in ("intersect_all", "except_all", "intersect", "except", "union")
        }
        circuit = Circuit(operations)
        circuit.step({"a": {(None,): 4, (1,): 1}, "b": {(None,): 2, (2,): 1}})
        self.assertEqual(operations["intersect_all"].state, {(None,): 2})
        self.assertEqual(operations["except_all"].state, {(None,): 2, (1,): 1})
        self.assertEqual(operations["except"].state, {(1,): 1})
        self.assertEqual(operations["union"].state, {(None,): 1, (1,): 1, (2,): 1})
        deltas = circuit.step({"a": {(None,): -3}, "b": {(None,): -2}})
        self.assertEqual(deltas["intersect_all"], {(None,): -2})
        self.assertEqual(deltas["except_all"], {(None,): -1})
        self.assertEqual(deltas["except"], {(None,): 1})
        self.assertEqual(deltas["union"], {})

    def test_all_set_operations_seeded(self):
        rng = random.Random(7841)
        a, b = Source("a"), Source("b")
        kinds = ("intersect_all", "except_all", "intersect", "except", "union")
        nodes = {kind: SetOp(a, b, kind) for kind in kinds}
        circuit = Circuit(nodes)
        snapshots = {"a": [], "b": []}
        previous = {kind: {} for kind in kinds}
        universe = [(None,), (0,), (1,), (2,)]
        for epoch in range(120):
            changes = {}
            for name in snapshots:
                old = list(snapshots[name])
                for _ in range(rng.randrange(4)):
                    if snapshots[name] and rng.random() < 0.5:
                        snapshots[name].pop(rng.randrange(len(snapshots[name])))
                    else:
                        snapshots[name].append(rng.choice(universe))
                changes[name] = difference(bag(snapshots[name]), bag(old))
            deltas = circuit.step(changes)
            left, right = snapshots["a"], snapshots["b"]
            expected = {kind: {} for kind in kinds}
            for row in universe:
                lcount, rcount = left.count(row), right.count(row)
                counts = (
                    min(lcount, rcount),
                    max(lcount - rcount, 0),
                    int(row in left and row in right),
                    int(row in left and row not in right),
                    int(row in left or row in right),
                )
                for kind, count in zip(kinds, counts, strict=True):
                    if count:
                        expected[kind][row] = count
            for kind in kinds:
                with self.subTest(epoch=epoch, kind=kind):
                    self.assertEqual(nodes[kind].state, expected[kind])
                    self.assertEqual(deltas[kind], difference(expected[kind], previous[kind]))
            previous = expected


class JoinTests(unittest.TestCase):
    def test_simultaneous_cross_term_and_self_join(self):
        a, b = Source("a"), Source("b")
        joined = Join(a, b, lambda row: row[0], lambda row: row[0])
        graph = Circuit({"q": joined})
        graph.step({"a": {(1, "l"): 2}, "b": {(1, "r"): 3}})
        self.assertEqual(joined.state, {(1, "l", 1, "r"): 6})
        self.assertEqual(joined.metrics["join_pair_visits"], 1)
        self.assertEqual(
            graph.step({"a": {(1, "l"): -1}, "b": {(1, "r"): 1}}), {"q": {(1, "l", 1, "r"): -2}}
        )
        self.assertEqual(joined.state, {(1, "l", 1, "r"): 4})
        source = Source("s")
        self_join = Join(source, source, lambda row: row[0], lambda row: row[0])
        self_circuit = Circuit({"q": self_join})
        self_circuit.step({"s": {(1,): 2}})
        self.assertEqual(self_join.state, {(1, 1): 4})
        self.assertEqual(self_circuit.step({"s": {(1,): -1}})["q"], {(1, 1): -3})

    def test_null_and_composite_keys_never_match(self):
        for key in (lambda row: row[0], lambda row: (row[0], row[1])):
            a, b = Source("a"), Source("b")
            joined = Join(a, b, key, key)
            circuit = Circuit({"q": joined})
            circuit.step({"a": {(None, 1): 2, (1, None): 1}, "b": {(None, 1): 3, (1, None): 1}})
            expected = {(1, None, 1, None): 1} if key((1, None)) == 1 else {}
            self.assertEqual(joined.state, expected)

    def test_outer_and_exists_threshold_transitions(self):
        a, b = Source("a"), Source("b")
        nodes = {
            kind: Join(
                a,
                b,
                lambda row: row[0],
                lambda row: row[0],
                kind,
                project=padded if kind in {"left", "full"} else None,
            )
            for kind in ("left", "full", "semi", "anti")
        }
        circuit = Circuit(nodes)
        circuit.step({"a": {(1, "a"): 2, (None, "null"): 1}, "b": {(2, "b"): 1, (None, "null"): 1}})
        self.assertEqual(nodes["anti"].state, a.state)
        self.assertEqual(nodes["semi"].state, {})
        circuit.step({"b": {(1, "match"): 3}})
        self.assertEqual(nodes["semi"].state, {(1, "a"): 2})
        self.assertEqual(nodes["anti"].state, {(None, "null"): 1})
        self.assertEqual(nodes["left"].state[(1, "a", 1, "match")], 6)
        self.assertNotIn((1, "a", None, None), nodes["left"].state)
        circuit.step({"b": {(1, "match"): -2}})
        self.assertEqual(nodes["semi"].delta, {})
        circuit.step({"b": {(1, "match"): -1}})
        self.assertEqual(nodes["semi"].delta, {(1, "a"): -2})
        self.assertEqual(nodes["left"].state[(1, "a", None, None)], 2)
        self.assertIn((None, None, 2, "b"), nodes["full"].state)

    def test_indexed_work_stays_on_affected_keys(self):
        a, b = Source("a"), Source("b")
        joined = Join(a, b, lambda row: row[0], lambda row: row[0])
        circuit = Circuit({"q": joined})
        circuit.step({"a": bag((i,) for i in range(1000)), "b": bag((i,) for i in range(1000))})
        circuit.step({"a": {(19,): 1}})
        self.assertEqual(joined.metrics["trace_rows_visited"], 1)
        self.assertEqual(joined.metrics["join_pair_visits"], 1)
        self.assertEqual(circuit.metrics["validation_rows_visited"], 2)
        self.assertEqual(circuit.metrics["state_rows_updated"], 2)
        json.dumps(circuit.metrics)

    def test_all_join_kinds_sqlite_seeded(self):
        rng = random.Random(193006)
        a, b = Source("a"), Source("b")
        nodes = {
            kind: Join(
                a,
                b,
                lambda row: row[0],
                lambda row: row[0],
                kind,
                project=padded if kind in {"inner", "left", "full"} else None,
            )
            for kind in ("inner", "left", "full", "semi", "anti")
        }
        circuit = Circuit(nodes)
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute("create table a(k integer, v text)")
        connection.execute("create table b(k integer, v text)")
        sql = {
            "inner": "select a.k,a.v,b.k,b.v from a join b on a.k=b.k",
            "left": "select a.k,a.v,b.k,b.v from a left join b on a.k=b.k",
            "full": "select a.k,a.v,b.k,b.v from a left join b on a.k=b.k "
            "union all select null,null,b.k,b.v from b where not exists "
            "(select 1 from a where a.k=b.k)",
            "semi": "select a.k,a.v from a where exists (select 1 from b where a.k=b.k)",
            "anti": "select a.k,a.v from a where not exists (select 1 from b where a.k=b.k)",
        }
        universe = [(key, value) for key in (None, 0, 1, 2, 3) for value in ("x", "y")]
        rows = {"a": [], "b": []}
        previous = {kind: {} for kind in nodes}
        for epoch in range(180):
            changes = {}
            for name in rows:
                old = bag(rows[name])
                for _ in range(rng.randrange(5)):
                    if rows[name] and rng.random() < 0.53:
                        rows[name].pop(rng.randrange(len(rows[name])))
                    else:
                        rows[name].append(rng.choice(universe))
                changes[name] = difference(bag(rows[name]), old)
                connection.execute("delete from " + name)
                connection.executemany("insert into " + name + " values (?,?)", rows[name])
            deltas = circuit.step(changes)
            for kind, query in sql.items():
                expected = bag(connection.execute(query))
                with self.subTest(epoch=epoch, kind=kind):
                    self.assertEqual(nodes[kind].state, expected)
                    self.assertEqual(deltas[kind], difference(expected, previous[kind]))
                previous[kind] = expected


class GroupAndTopKTests(unittest.TestCase):
    def test_empty_global_initializes_downstream_and_survives_empty_epoch(self):
        source = Source("s")

        def aggregate(key, rows):
            count = sum(rows.values())
            total = sum(row[0] * weight for row, weight in rows.items()) if rows else None
            return {(count, total): 1}

        grouped = Group(source, lambda row: (), aggregate, empty_key=())
        downstream = Map(grouped, lambda row: ("global",) + row)
        circuit = Circuit({"q": downstream})
        self.assertEqual(downstream.state, {("global", 0, None): 1})
        self.assertEqual(circuit.step({}), {"q": {}})
        circuit.step({"s": {(4,): 2}})
        self.assertEqual(downstream.state, {("global", 2, 8): 1})
        delta = circuit.step({"s": {(4,): -2}})["q"]
        self.assertEqual(delta, {("global", 2, 8): -1, ("global", 0, None): 1})
        self.assertEqual(circuit.step({}), {"q": {}})

    def test_touched_group_only_and_null_group_equality(self):
        source = Source("s")
        seen = []

        def aggregate(key, members):
            seen.append(key)
            return {(key, sum(members.values())): 1}

        grouped = Group(source, lambda row: row[0], aggregate)
        circuit = Circuit({"q": grouped})
        circuit.step({"s": {(None, 1): 2, (None, 2): 1, (1, 1): 3}})
        self.assertEqual(grouped.state, {(None, 3): 1, (1, 3): 1})
        seen.clear()
        circuit.step({"s": {(None, 1): -1}})
        self.assertEqual(seen, [None])
        self.assertEqual(grouped.metrics["trace_rows_visited"], 2)
        circuit.step({"s": {(None, 1): -1, (None, 2): -1}})
        self.assertEqual(grouped.state, {(1, 3): 1})

    def test_topk_counts_duplicates_offset_and_partition(self):
        source = Source("s")
        top = TopK(source, lambda row: row[0], lambda row: row[1], limit=3, offset=2)
        circuit = Circuit({"q": top})
        circuit.step({"s": {("a", 1): 4, ("a", 2): 3, ("b", 0): 2, ("b", 1): 1}})
        self.assertEqual(top.state, {("a", 1): 2, ("a", 2): 1, ("b", 1): 1})
        circuit.step({"s": {("a", 1): -3}})
        self.assertEqual(top.state, {("a", 2): 2, ("b", 1): 1})
        zero_source = Source("z")
        zero = TopK(zero_source, lambda row: (), lambda row: row, limit=0)
        zero_circuit = Circuit({"q": zero})
        zero_circuit.step({"z": {(1,): 5}})
        self.assertEqual(zero.state, {})
        with self.assertRaises(ValueError):
            TopK(source, lambda row: (), lambda row: row, limit=-1)

    def test_aggregates_and_topk_sqlite_seeded(self):
        rng = random.Random(441127)
        source = Source("s")

        def transform(key, members):
            values = [(row[1], weight) for row, weight in members.items() if row[1] is not None]
            count = sum(members.values())
            count_value = sum(weight for _, weight in values)
            total = sum(value * weight for value, weight in values) if values else None
            mean = total / count_value if values else None
            unique = {value for value, _ in values}
            return {
                (
                    key,
                    count,
                    count_value,
                    total,
                    mean,
                    min(unique) if unique else None,
                    max(unique) if unique else None,
                    len(unique),
                ): 1
            }

        grouped = Group(source, lambda row: row[0], transform)
        top = TopK(
            source,
            lambda row: (),
            lambda row: (row[0] is not None, row[0], row[1] is not None, row[1]),
            limit=7,
            offset=2,
        )
        circuit = Circuit({"g": grouped, "top": top})
        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute("create table s(k integer, v integer)")
        rows = []
        previous = {"g": {}, "top": {}}
        universe = [(key, value) for key in (None, 0, 1, 2) for value in (None, -2, 0, 2, 4)]
        for epoch in range(150):
            old = bag(rows)
            for _ in range(rng.randrange(6)):
                if rows and rng.random() < 0.52:
                    rows.pop(rng.randrange(len(rows)))
                else:
                    rows.append(rng.choice(universe))
            delta = circuit.step({"s": difference(bag(rows), old)})
            connection.execute("delete from s")
            connection.executemany("insert into s values (?,?)", rows)
            expected = {
                "g": bag(
                    connection.execute(
                        "select k,count(*),count(v),sum(v),avg(v),"
                        "min(v),max(v),count(distinct v) from s group by k"
                    )
                ),
                "top": bag(connection.execute("select k,v from s order by k,v limit 7 offset 2")),
            }
            for name, node in circuit.sinks.items():
                with self.subTest(epoch=epoch, sink=name):
                    self.assertEqual(node.state, expected[name])
                    self.assertEqual(delta[name], difference(expected[name], previous[name]))
            previous = expected


if __name__ == "__main__":
    unittest.main()
