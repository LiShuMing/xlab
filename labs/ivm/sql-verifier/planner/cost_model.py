"""Algorithm-aware incremental work estimator for DBSP Cascades planning.

This module extends the frozen planner/optimizer.py heuristics without altering
prototype behavior. Reported scores are heuristic logical work estimates, never
measured wall-clock latency.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from ..core.relational import (
    Aggregate,
    Distinct,
    Filter,
    Join,
    Project,
    Rel,
    Scan,
    Sort,
    Union,
    Window,
    children,
    conjuncts,
)
from .optimizer import Optimizer, TableStats, _equi, _Estimate


class DBSPCostEstimator(Optimizer):
    """Estimate bootstrap, maintenance and state work for physical DBSP plans."""

    def __init__(
        self,
        stats: Mapping[str, TableStats] | None = None,
        epoch_weight: float = 100.0,
        state_weight: float = 0.05,
    ):
        super().__init__(
            dict(stats or {}),
            budget=0,
            epoch_weight=epoch_weight,
            state_weight=state_weight,
        )
        self._base_cache: dict[Rel, _Estimate] = {}

    def estimate_plan(
        self,
        node: Rel,
        aggregate_algorithms: Mapping[Aggregate, str] | None = None,
    ) -> _Estimate:
        """Estimate work for a relational plan using explicit aggregate choices."""
        if not aggregate_algorithms:
            return self._estimate_node(node, {}, self._base_cache)
        cache: dict[Rel, _Estimate] = {}
        return self._estimate_node(node, aggregate_algorithms, cache)

    def _estimate_node(
        self,
        node: Rel,
        algorithms: Mapping[Aggregate, str],
        cache: dict[Rel, _Estimate],
    ) -> _Estimate:
        if node in cache:
            return cache[node]
        if isinstance(node, Scan):
            stats = self.stats.get(
                node.alias or node.table,
                self.stats.get(node.table, TableStats(1000)),
            )
            ndv = {
                name: min(
                    stats.rows,
                    stats.ndv.get(name, stats.ndv.get(raw, max(1, stats.rows / 10))),
                )
                for name, raw in zip(node.schema, node.columns)
            }
            result = _Estimate(
                stats.rows,
                ndv,
                stats.change_rate,
                self._cost(stats.rows, stats.rows * stats.change_rate, stats.rows),
            )
            cache[node] = result
            return result

        inputs = [self._estimate_node(child, algorithms, cache) for child in children(node)]
        bootstrap = sum(item.cost.bootstrap for item in inputs)
        maintenance = sum(item.cost.maintenance for item in inputs)
        state = sum(item.cost.state for item in inputs)
        first = inputs[0]
        rows, ndv, rate = first.rows, dict(first.ndv), first.change_rate

        if isinstance(node, Filter):
            rows *= self._selectivity(node.predicate, ndv)
            bootstrap += first.rows
            maintenance += first.rows * rate
        elif isinstance(node, Project):
            ndv = {
                name: first.ndv.get(expr.value, min(first.rows, max(1, first.rows**0.5)))
                if expr.op == "col"
                else min(first.rows, max(1, first.rows**0.5))
                for name, expr in node.items
            }
            bootstrap += first.rows
            maintenance += first.rows * rate
        elif isinstance(node, Join):
            left, right = inputs
            ndv = {**left.ndv, **right.ndv}
            selectivity = self._selectivity(node.condition, ndv)
            inner_rows = left.rows * right.rows * selectivity
            rows = inner_rows
            if node.kind == "left":
                rows = max(rows, left.rows)
            elif node.kind == "full":
                rows = max(rows, left.rows, right.rows)
            elif node.kind in {"semi", "anti"}:
                matches = left.rows * min(1.0, right.rows * selectivity)
                rows = matches if node.kind == "semi" else left.rows - matches
                ndv = dict(left.ndv)
            dleft, dright = left.rows * left.change_rate, right.rows * right.change_rate
            rate = min(1.0, left.change_rate + right.change_rate)
            if node.algorithm == "indexed":
                key_selectivity = math.prod(
                    self._selectivity(predicate, ndv)
                    for predicate in conjuncts(node.condition)
                    if _equi(predicate, node.left, node.right)
                )
                bootstrap += 2 * (left.rows + right.rows) + inner_rows
                maintenance += (
                    dleft * (1 + right.rows * key_selectivity)
                    + dright * (1 + left.rows * key_selectivity)
                    + dleft * dright * key_selectivity
                )
                state += 2 * (left.rows + right.rows)
            else:
                bootstrap += left.rows * right.rows + inner_rows
                maintenance += dleft * right.rows + dright * left.rows + dleft * dright
                state += left.rows + right.rows
            maintenance += rows * rate
        elif isinstance(node, Aggregate):
            rows = (
                min(
                    first.rows,
                    math.prod(max(1, self._expr_ndv(expr, first)) for _, expr in node.groups),
                )
                if node.groups
                else 1.0
            )
            ndv = {name: min(rows, self._expr_ndv(expr, first)) for name, expr in node.groups}
            ndv.update({agg.alias: max(1.0, rows / 2) for agg in node.aggregates})
            algorithm = algorithms.get(node, "group_rescan")
            delta_rows = first.rows * rate
            group_size = max(1.0, first.rows / max(1.0, rows))
            if algorithm == "retractable_exact":
                has_distinct = any(agg.distinct for agg in node.aggregates)
                bootstrap += first.rows
                maintenance += delta_rows
                if has_distinct:
                    state += first.rows
            elif algorithm == "retractable_extrema":
                heap_factor = 1.0 + 0.25 * math.log2(max(2.0, group_size))
                bootstrap += first.rows * heap_factor
                maintenance += delta_rows * heap_factor
                state += first.rows
            else:
                bootstrap += first.rows
                maintenance += delta_rows + min(first.rows, delta_rows * group_size)
                state += first.rows
        elif isinstance(node, Distinct):
            rows = min(first.rows, math.prod(max(1, value) for value in first.ndv.values()))
            bootstrap += first.rows
            maintenance += first.rows * rate
            state += first.rows
        elif isinstance(node, Union):
            second = inputs[1]
            rows = first.rows + second.rows
            ndv = {
                name: min(rows, first.ndv.get(name, 0) + second.ndv.get(other, 0))
                for name, other in zip(node.left.schema, node.right.schema)
            }
            rate = max(first.change_rate, second.change_rate)
            bootstrap += rows
            maintenance += rows * rate
            if not node.all:
                state += rows
        elif isinstance(node, Window):
            bootstrap += first.rows * math.log2(max(2, first.rows))
            maintenance += first.rows * max(1, first.rows * rate)
            state += first.rows
            ndv.update({w.alias: max(1, rows) for w in node.windows})
        elif isinstance(node, Sort):
            bootstrap += first.rows * math.log2(max(2, first.rows))
            maintenance += first.rows * math.log2(max(2, first.rows)) * min(1, first.rows * rate)
            state += first.rows
            rows = max(0, rows - node.offset)
            if node.limit is not None:
                rows = min(rows, node.limit)
        else:
            raise TypeError("unsupported relation: " + type(node).__name__)

        state += rows
        result = _Estimate(
            rows,
            {name: min(rows, value) for name, value in ndv.items()},
            rate,
            self._cost(bootstrap, maintenance, state),
        )
        cache[node] = result
        return result
