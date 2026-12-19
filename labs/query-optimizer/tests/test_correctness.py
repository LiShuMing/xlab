"""Correctness regression tests for relational algebra, Volcano, and Cascades planners."""

import unittest

from cascades.planner import CascadesPlanner
from examples.queries import EXAMPLES
from optimizer.cost import _node_cost, compute_cost, get_lower_bound_cost
from optimizer.join_reorder import JoinEdge, JoinReorderer, extract_tables_and_joins
from optimizer.model import (
    Convention,
    LogicalAggregate,
    LogicalFilter,
    LogicalJoin,
    LogicalProject,
    PhysicalFilter,
    PhysicalJoin,
    PhysicalTableScan,
    RelNode,
    TableScan,
    TraitSet,
    plan_key,
)
from optimizer.rules import (
    FilterPushDownRule,
    FilterToHashJoinRule,
    FilterToNestedLoopRule,
    JoinAssociateRule,
    RuleMatch,
    default_rules,
)
from volcano.planner import VolcanoPlanner


def walk(node):
    yield node
    for child in node.inputs:
        yield from walk(child)


def optimize(planner_type, root, **kwargs):
    planner = planner_type(verbose=False, **kwargs)
    planner.set_root(root)
    result = planner.optimize()
    return planner, result


class OptimizerCorrectness(unittest.TestCase):
    def setUp(self):
        RelNode.reset_id_counter()

    def test_distinct_project_inputs_survive_memo(self):
        for planner_type in (VolcanoPlanner, CascadesPlanner):
            a = LogicalProject(TableScan("a", 10), ["id"])
            b = LogicalProject(TableScan("b", 20), ["id"])
            planner, plan = optimize(planner_type, LogicalJoin(a, b, "a.id = b.id"))
            self.assertEqual(
                sorted(n.table for n in walk(plan) if isinstance(n, PhysicalTableScan)), ["a", "b"]
            )
            self.assertEqual(plan.row_count(), 100)
            self.assertEqual(planner.get_best_plan_cost(), compute_cost(plan))

    def test_identity_includes_aggregate_functions_and_traits(self):
        v = VolcanoPlanner()
        a = TableScan("a", 10)
        self.assertFalse(
            v._are_equivalent(
                LogicalAggregate(a, [], ["COUNT(*)"]), LogicalAggregate(a, [], ["SUM(id)"])
            )
        )
        self.assertNotEqual(plan_key(TableScan("a", 10)), plan_key(TableScan("a", 20)))
        self.assertFalse(TraitSet(distributed="single").satisfies(TraitSet(distributed="hash")))

    def test_cascades_exact_cost_and_pruning_agree(self):
        results = []
        for pruning in (True, False):
            root = LogicalJoin(TableScan("a", 1), TableScan("b", 1), "a.id = b.id", selectivity=0.5)
            planner, plan = optimize(CascadesPlanner, root, enable_pruning=pruning)
            self.assertEqual(plan.impl, "NestedLoop")
            self.assertEqual(planner.get_best_plan_cost(), compute_cost(plan))
            cost = compute_cost(plan)
            self.assertEqual((cost.rows, cost.io), (2.5, 2.25))
            self.assertAlmostEqual(cost.cpu, 0.21)
            results.append(plan_key(plan))
        self.assertEqual(*results)

    def test_all_examples_are_physical_with_exact_costs(self):
        for name, factory in EXAMPLES.items():
            for planner_type in (VolcanoPlanner, CascadesPlanner):
                with self.subTest(name=name, planner=planner_type):
                    planner, plan = optimize(planner_type, factory())
                    self.assertIsNotNone(plan)
                    self.assertTrue(
                        all(n.trait_set.convention != Convention.NONE for n in walk(plan))
                    )
                    self.assertEqual(planner.get_best_plan_cost(), compute_cost(plan))

    def test_pushdown_uses_qualified_relation_identity(self):
        rule = FilterPushDownRule()
        join = LogicalJoin(
            TableScan("orders", 100), TableScan("customers", 10), "orders.cid = customers.id"
        )
        for condition, side in [("orders.amount > 3", 0), ("customers.name = 'abc'", 1)]:
            filt = LogicalFilter(join, condition)
            result = rule.transform(RuleMatch(rule, filt, []))
            self.assertEqual(len(result), 1)
            self.assertIsInstance(result[0].inputs[side], LogicalFilter)
        for condition in (
            "amount > 3",
            "orders.id = customers.id",
            "other.id = 1",
            "orders.id = id",
            "random() > 0",
        ):
            self.assertEqual(
                rule.transform(RuleMatch(rule, LogicalFilter(join, condition), [])), []
            )

    def test_filter_fusion_preserves_condition(self):
        trait = TraitSet(convention=Convention.ENUMERABLE)
        join = LogicalJoin(
            PhysicalTableScan("a", 2, trait), PhysicalTableScan("b", 3, trait), "a.id = b.id"
        )
        for rule in (FilterToHashJoinRule(), FilterToNestedLoopRule()):
            result = rule.transform(RuleMatch(rule, LogicalFilter(join, "a.x = 4"), []))[0]
            self.assertIn("a.id = b.id", result.condition)
            self.assertIn("a.x = 4", result.condition)

    def test_metadata_recomputed_and_global_aggregate_one_row(self):
        filt = LogicalFilter(TableScan("a", 100), "a.id > 0", 0.1)
        self.assertEqual(filt.row_count(), 10)
        filt.inputs[0] = TableScan("a", 200)
        self.assertEqual(filt.row_count(), 20)
        self.assertEqual(_node_cost(filt).cpu, 40)
        self.assertEqual(LogicalAggregate(TableScan("a", 0), [], ["COUNT(*)"]).row_count(), 1)
        self.assertTrue(get_lower_bound_cost(filt) <= compute_cost(filt))

    def test_outer_join_rejected(self):
        with self.assertRaisesRegex(ValueError, "inner"):
            LogicalJoin(TableScan("a", 1), TableScan("b", 1), "TRUE", join_type="left")

    def test_reorder_preserves_every_predicate(self):
        edges = [
            JoinEdge("a", "b", "a.x = b.x", 0.1),
            JoinEdge("a", "b", "a.y = b.y", 0.2),
            JoinEdge("b", "c", "b.x = c.x", 0.3),
            JoinEdge("a", "c", "a.x = c.x", 0.4),
        ]
        reorder = JoinReorderer(dict(a=10, b=20, c=30), edges)
        result = reorder.optimize()
        conditions = " ".join(n.condition for n in walk(result.plan) if isinstance(n, PhysicalJoin))
        for edge in edges:
            self.assertEqual(conditions.count(edge.condition), 1)
        self.assertAlmostEqual(result.plan.row_count(), 10 * 20 * 30 * 0.1 * 0.2 * 0.3 * 0.4)
        self.assertIn(frozenset(("a", "c")), reorder.cache)
        counts = reorder.trace.candidates_generated
        reorder.optimize()
        self.assertEqual(counts, reorder.trace.candidates_generated)
        self.assertIn(str(result.cost), reorder.explain())

    def test_extract_endpoints_and_reject_lost_operators(self):
        a, b, c = [TableScan(name, 10) for name in "abc"]
        root = LogicalJoin(LogicalJoin(a, b, "a.id = b.id"), c, "a.id = c.id")
        tables, edges = extract_tables_and_joins(root)
        self.assertEqual((edges[1].left_table, edges[1].right_table), ("a", "c"))
        with self.assertRaises(ValueError):
            extract_tables_and_joins(LogicalFilter(root, "a.id > 0"))
        with self.assertRaises(ValueError):
            extract_tables_and_joins(
                LogicalJoin(TableScan("a", 1), TableScan("a", 1), "a.id = a.id")
            )
        with self.assertRaises(ValueError):
            JoinReorderer({}, [])

    def test_reorder_preserves_base_tables_and_aliases(self):
        orders, customers = TableScan("orders", 100), TableScan("customers", 10)
        orders.alias, customers.alias = "o", "c"
        root = LogicalJoin(orders, customers, "o.id = c.id")
        tables, edges = extract_tables_and_joins(root)
        plan = JoinReorderer(tables, edges).optimize().plan
        self.assertEqual(
            sorted(
                (node.table, node.alias)
                for node in walk(plan)
                if isinstance(node, PhysicalTableScan)
            ),
            [("customers", "c"), ("orders", "o")],
        )
        self.assertIn("o.id = c.id", plan.condition)

    def test_noncontiguous_join_order_is_considered(self):
        result = JoinReorderer(
            {"a": 1000000, "b": 10, "c": 1000000},
            [JoinEdge("a", "c", "a.id = c.id", 1e-12), JoinEdge("b", "c", "b.id = c.id", 0.1)],
        ).optimize()
        children = [
            set(n.table for n in walk(child) if isinstance(n, PhysicalTableScan))
            for child in result.plan.inputs
        ]
        self.assertIn({"a", "c"}, children)

    def test_inequality_is_not_a_hash_join(self):
        for planner_type in (VolcanoPlanner, CascadesPlanner):
            _, plan = optimize(
                planner_type, LogicalJoin(TableScan("a", 100), TableScan("b", 100), "a.id > b.id")
            )
            self.assertEqual(plan.impl, "NestedLoop")

    def test_filter_semantics_after_optimization(self):
        # A tiny independent interpreter for this regression's algebra subset.
        data = {
            "a": [{"a.id": 1, "a.value": 5}, {"a.id": 2, "a.value": 50}],
            "b": [{"b.id": 1}, {"b.id": 2}, {"b.id": 2}],
        }

        def run(node):
            if isinstance(node, (TableScan, PhysicalTableScan)):
                return data[node.table]
            if isinstance(node, (LogicalFilter, PhysicalFilter)):
                return [r for r in run(node.input) if r["a.value"] > 10]
            if isinstance(node, (LogicalJoin, PhysicalJoin)):
                return [
                    dict(a, **b)
                    for a in run(node.left)
                    for b in run(node.right)
                    if dict(a, **b)["a.id"] == dict(a, **b)["b.id"]
                ]
            raise AssertionError(type(node))

        for planner_type in (VolcanoPlanner, CascadesPlanner):
            root = LogicalFilter(
                LogicalJoin(TableScan("a", 2), TableScan("b", 3), "a.id = b.id"),
                "a.value > 10",
                0.5,
            )
            expected = run(root)
            _, plan = optimize(planner_type, root)
            self.assertEqual(run(plan), expected)

    def test_cross_join_and_single_relation(self):
        self.assertEqual(JoinReorderer({"a": 10}, []).optimize().plan.row_count(), 10)
        result = JoinReorderer({"a": 10, "b": 20}, []).optimize()
        self.assertEqual(result.plan.row_count(), 200)

    def test_volcano_rel_set_ids_deterministic_across_instances(self):
        v1, _ = optimize(
            VolcanoPlanner, LogicalJoin(TableScan("a", 10), TableScan("b", 20), "a.id = b.id")
        )
        v2, _ = optimize(
            VolcanoPlanner, LogicalJoin(TableScan("a", 10), TableScan("b", 20), "a.id = b.id")
        )
        self.assertEqual([s.id for s in v1.rel_sets], [0, 1, 2])
        self.assertEqual([s.id for s in v2.rel_sets], [0, 1, 2])

    def test_lower_bound_admissible_and_real_pruning_fires(self):
        for name, factory in EXAMPLES.items():
            root = factory()
            lb = get_lower_bound_cost(root)
            self.assertGreater(lb.rows, 0)
            planner, plan = optimize(CascadesPlanner, root, enable_pruning=True)
            self.assertLessEqual(lb, compute_cost(plan), msg=f"inadmissible LB for {name}")
            self.assertGreater(
                planner.trace.lower_bound_prunings, 0, msg=f"no LB pruning on {name}"
            )
            planner_np, _ = optimize(CascadesPlanner, factory(), enable_pruning=False)
            self.assertEqual(planner.get_best_plan_cost(), planner_np.get_best_plan_cost())

    def test_join_associate_rule_semantics_and_counterexamples(self):
        rule = JoinAssociateRule()
        a, b, c = TableScan("a", 100), TableScan("b", 10), TableScan("c", 50)
        # Valid left-to-right chain: (a ⨝ b) ⨝ c -> a ⨝ (b ⨝ c)
        valid_left = LogicalJoin(
            LogicalJoin(a, b, "a.id = b.a_id", selectivity=0.1),
            c,
            "b.id = c.b_id",
            selectivity=0.2,
        )
        out = rule.transform(RuleMatch(rule, valid_left, []))
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0].row_count(), valid_left.row_count())
        self.assertIsInstance(out[0].right, LogicalJoin)

        # Valid right-to-left: a ⨝ (b ⨝ c) -> (a ⨝ b) ⨝ c
        back = rule.transform(RuleMatch(rule, out[0], []))
        self.assertEqual(len(back), 1)
        self.assertAlmostEqual(back[0].row_count(), valid_left.row_count())

        # Counterexample 1: outer predicate references A and C (skips B) -> must NOT associate!
        bad_bridge = LogicalJoin(
            LogicalJoin(a, b, "a.id = b.a_id", selectivity=0.1),
            c,
            "a.id = c.a_id",
            selectivity=0.2,
        )
        self.assertEqual(rule.transform(RuleMatch(rule, bad_bridge, [])), [])

        # Counterexample 2: unqualified predicate -> must NOT associate!
        bad_unqual = LogicalJoin(
            LogicalJoin(a, b, "a.id = b.a_id", selectivity=0.1),
            c,
            "id = 1",
            selectivity=0.2,
        )
        self.assertEqual(rule.transform(RuleMatch(rule, bad_unqual, [])), [])

        # Structural Memo deduplication activates under multi-way join rewrites
        planner, _ = optimize(
            CascadesPlanner,
            EXAMPLES["four-table-chain"](),
            rules=default_rules(include_associate=True),
        )
        self.assertGreater(planner.memo.dedup_hits, 0)

    def test_scaling_benchmark_and_plan_diff_smoke(self):
        import tempfile
        from pathlib import Path

        from compare.bench import diff_plan_reports, run_scaling_benchmark

        with tempfile.TemporaryDirectory() as tmp:
            p1, rep1 = run_scaling_benchmark(suite="quick", out_dir=Path(tmp) / "r1")
            p2, _ = run_scaling_benchmark(suite="quick", out_dir=Path(tmp) / "r2")
            self.assertEqual(rep1["schema_version"], "1.1")
            self.assertTrue(rep1["summary"]["pruning_preserves_optimum"])
            status, plan_changes, md = diff_plan_reports(p1, p2)
            self.assertIn(status, ("OK", "WARN"))
            self.assertEqual(plan_changes, [])
            self.assertIn("Plan Hash Changes", md)


try:
    import sqlglot
except ImportError:
    sqlglot = None


@unittest.skipUnless(sqlglot, "optional SQLGlot dependency is not installed")
class SqlParsingCorrectness(unittest.TestCase):
    def setUp(self):
        from optimizer.catalog import Catalog

        self.catalog = Catalog()
        self.catalog.add_table("a", ["id"], 10)
        self.catalog.add_table("b", ["id"], 20)

    def parse(self, sql):
        from optimizer.sql_parser import parse_sql

        return parse_sql(sql, self.catalog)

    def test_full_on_and_alias_projection(self):
        tree = self.parse("SELECT x.id AS result FROM a x JOIN b y ON x.id = y.id")
        self.assertEqual(tree.input.condition, "x.id = y.id")
        self.assertEqual(tree.columns, ["x.id AS result"])
        self.assertEqual(tree.input.left.alias, "x")

    def test_unsupported_clauses_raise(self):
        for sql in (
            "SELECT * FROM a ORDER BY id",
            "SELECT * FROM a LIMIT 1",
            "SELECT DISTINCT id FROM a",
            "SELECT * FROM a LEFT JOIN b ON a.id=b.id",
            "SELECT * FROM a WHERE EXISTS (SELECT * FROM b)",
            "SELECT * FROM a; SELECT * FROM b",
            "SELECT SUM(id) + 1 FROM a",
            "SELECT id FROM a GROUP BY ROLLUP(id)",
            "SELECT COUNT(*) FROM a HAVING COUNT(*) > 1",
            "SELECT id, COUNT(*) FROM a",
        ):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                self.parse(sql)


if __name__ == "__main__":
    unittest.main()
