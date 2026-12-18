"""Cost/identity extension contracts without changing the default planner."""

import unittest

from cascades.planner import CascadesPlanner
from optimizer.model import Cost, TableScan, plan_key


class ExtensionTests(unittest.TestCase):
    def test_semantic_payload_and_objective_keep_identity_and_cost(self):
        a, b = TableScan("a", 10), TableScan("a", 10)
        a.semantic_key, b.semantic_key = ("bound", 1), ("bound", 2)
        self.assertNotEqual(plan_key(a), plan_key(b))
        cheap = Cost(rows=100, cpu=10, objective=1)
        expensive = Cost(rows=1, cpu=1, objective=20)
        self.assertLess(cheap, expensive)
        self.assertLess(cheap, Cost.INFINITY)
        self.assertGreater(cheap, Cost())
        self.assertEqual((cheap + expensive).objective, 21)
        with self.assertRaises(ValueError):
            _ = cheap < Cost(rows=1)

    def test_real_cascades_uses_custom_whole_tree_cost(self):
        calls = []

        def cost(node):
            calls.append(node.explain_name())
            return Cost(rows=node.row_count(), objective=7)

        planner = CascadesPlanner(verbose=False, cost_fn=cost)
        planner.set_root(TableScan("t", 10))
        self.assertIsNotNone(planner.optimize())
        self.assertEqual(planner.get_best_plan_cost().objective, 7)
        self.assertTrue(calls)
        # A separate planner must still use the original costs.
        normal = CascadesPlanner(verbose=False)
        normal.set_root(TableScan("t", 10))
        normal.optimize()
        self.assertIsNone(normal.get_best_plan_cost().objective)
