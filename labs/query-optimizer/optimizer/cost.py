"""
Cost computation utilities.

Computes Cost for a RelNode by recursively summing up child costs
and adding the node's own cost contribution.
"""

from __future__ import annotations

from optimizer.model import (
    Cost,
    LogicalAggregate,
    LogicalFilter,
    LogicalJoin,
    LogicalProject,
    PhysicalFilter,
    PhysicalJoin,
    PhysicalProject,
    PhysicalTableScan,
    RelNode,
    TableScan,
)


def compute_cost(rel: RelNode, depth: int = 0) -> Cost:
    """
    Compute the total cost of a RelNode tree.
    Like Calcite's VolcanoPlanner.computeCost().
    """
    # Cost of children
    child_cost = Cost()
    for child in rel.inputs:
        child_cost += compute_cost(child, depth + 1)

    # This node's own cost
    node_cost = _node_cost(rel)

    return child_cost + node_cost


def _node_cost(rel: RelNode) -> Cost:
    """Compute the intrinsic cost of a single RelNode."""
    rc = rel.row_count()

    if isinstance(rel, PhysicalTableScan):
        # Scan: IO dominated
        return Cost(rows=rc, cpu=rc * 0.1, io=rc * 1.0)

    elif isinstance(rel, PhysicalJoin):
        if rel.impl == "HashJoin":
            # Hash join: build + probe
            left_rc = rel.left.row_count()
            right_rc = rel.right.row_count()
            build_cost = left_rc * 0.5  # build hash table
            probe_cost = right_rc * 0.3  # probe
            return Cost(rows=rc, cpu=build_cost + probe_cost, io=0.1 * rc)
        elif rel.impl == "NestedLoop":
            # Nested loop: O(M*N)
            left_rc = rel.left.row_count()
            right_rc = rel.right.row_count()
            return Cost(rows=rc, cpu=left_rc * right_rc * 0.01, io=rc * 0.5)
        else:
            return Cost(rows=rc, cpu=rc * 2.0, io=rc * 0.5)

    elif isinstance(rel, PhysicalFilter):
        return Cost(rows=rc, cpu=rel.input.row_count() * 0.2, io=0)

    elif isinstance(rel, PhysicalProject):
        return Cost(rows=rc, cpu=rc * 0.1, io=0)

    elif isinstance(rel, TableScan):
        return Cost(rows=rc, cpu=rc * 0.1, io=rc * 1.0)

    elif isinstance(rel, LogicalFilter):
        return Cost(rows=rc, cpu=rel.input.row_count() * 0.2, io=0)

    elif isinstance(rel, LogicalProject):
        return Cost(rows=rc, cpu=rc * 0.1, io=0)

    elif isinstance(rel, LogicalJoin):
        left_rc = rel.left.row_count()
        right_rc = rel.right.row_count()
        return Cost(rows=rc, cpu=left_rc * right_rc * 0.005, io=rc * 0.3)

    elif isinstance(rel, LogicalAggregate):
        return Cost(rows=rc, cpu=rel.input.row_count() * 0.5, io=rc * 0.1)

    else:
        return Cost(rows=rc, cpu=rc, io=rc * 0.1)


def _leaf_scan_lower_bound(rel: RelNode) -> Cost:
    """Sum minimum scan costs over all leaf scans in rel's subtree."""
    if not rel.inputs:
        if isinstance(rel, (TableScan, PhysicalTableScan)):
            return _node_cost(rel)
        return Cost()
    total = Cost()
    for child in rel.inputs:
        total = total + _leaf_scan_lower_bound(child)
    return total


def get_lower_bound_cost(rel: RelNode) -> Cost:
    """Admissible lower bound for any physical implementation of rel.

    Under the default cost model, every valid physical plan equivalent to rel
    must at minimum scan every leaf relation in rel's subtree (invariant under
    join commutativity, associativity, and filter pushdown) and emit rel's
    output cardinality at the root operator.
    """
    if isinstance(rel, (TableScan, PhysicalTableScan)):
        return _node_cost(rel)
    leaf_lb = _leaf_scan_lower_bound(rel)
    return leaf_lb + Cost(rows=rel.row_count(), cpu=0.0, io=0.0)


def get_local_lower_bound_cost(rel: RelNode) -> Cost:
    """Minimum local cost contribution of a single operator."""
    if isinstance(rel, (TableScan, PhysicalTableScan)):
        return _node_cost(rel)
    if isinstance(rel, PhysicalJoin):
        return _node_cost(rel)
    if isinstance(rel, (PhysicalFilter, PhysicalProject)):
        return _node_cost(rel)
    return Cost(rows=rel.row_count(), cpu=0.0, io=0.0)
