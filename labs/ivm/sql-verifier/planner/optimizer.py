"""Bounded rule normalization and memoized incremental physical planning.

This deliberately small optimizer borrows optd's separation of equivalence,
implementation and cost, rather than claiming a complete Cascades scheduler.
Join search enumerates left-deep permutations within maximal inner regions;
outer/aggregate/order/projection boundaries are preserved. A budget limits
generated normalization, order and implementation alternatives. Constructing
the mandatory original-plan fallback is excluded from that exploration budget.
Costs are heuristic logical work estimates, never measured runtime evidence.
"""

import math
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from itertools import permutations

from ..core.relational import (
    Aggregate,
    Distinct,
    Expr,
    Filter,
    Join,
    Project,
    Rel,
    Scan,
    Sort,
    Union,
    Window,
    children,
    col,
    conjunction,
    conjuncts,
    eval_expr,
    lit,
    replace_children,
    sql_truth,
    substitute,
)


@dataclass(frozen=True)
class TableStats:
    rows: float
    ndv: dict[str, float] = field(default_factory=dict)
    change_rate: float = 0.01

    def __post_init__(self):
        if not math.isfinite(self.rows) or self.rows < 0:
            raise ValueError("table cardinality must be finite and nonnegative")
        if not math.isfinite(self.change_rate) or not 0 <= self.change_rate <= 1:
            raise ValueError("change_rate must be between zero and one")
        if any(not math.isfinite(value) or value < 0 for value in self.ndv.values()):
            raise ValueError("distinct counts must be finite and nonnegative")


@dataclass(frozen=True)
class Cost:
    bootstrap: float
    maintenance: float
    state: float
    score: float


@dataclass(frozen=True)
class Rule:
    """A lazy equivalent-plan producer with phase normalize or explore.

    Normalization uses the first returned candidate; exploration examines lazy
    candidates while budget remains. Plugins must preserve SQL semantics and
    should not eagerly construct unbounded collections inside their callback.
    """

    name: str
    apply: Callable[[Rel], Iterable[Rel]]
    phase: str = "normalize"

    def __post_init__(self):
        if self.phase not in {"normalize", "explore"}:
            raise ValueError("unknown rule phase")


@dataclass(frozen=True)
class OptimizationResult:
    plan: Rel
    original_cost: Cost
    cost: Cost
    trace: list[dict]
    explored: int
    exhausted: bool

    def explain(self) -> dict:
        return {
            "selected_plan": repr(self.plan),
            "original_cost": asdict(self.original_cost),
            "selected_cost": asdict(self.cost),
            "rules": self.trace,
            "explored": self.explored,
            "exhausted": self.exhausted,
        }


@dataclass(frozen=True)
class _Estimate:
    rows: float
    ndv: dict[str, float]
    change_rate: float
    cost: Cost


def _projection_rule(node: Rel) -> Iterable[Rel]:
    if not isinstance(node, Project):
        return
    if node.items == tuple((name, col(name)) for name in node.child.schema):
        yield node.child
    elif isinstance(node.child, Project):
        mapping = dict(node.child.items)
        yield Project(
            node.child.child, tuple((name, substitute(expr, mapping)) for name, expr in node.items)
        )


def _filter_rule(node: Rel) -> Iterable[Rel]:
    if not isinstance(node, Filter):
        return
    child = node.child
    if node.predicate == lit(True):
        yield child
    elif isinstance(child, Filter):
        yield Filter(child.child, conjunction((child.predicate, node.predicate)))
    elif isinstance(child, Project):
        yield Project(
            Filter(child.child, substitute(node.predicate, dict(child.items))), child.items
        )
    elif isinstance(child, Join) and child.kind == "inner":
        left, right, crossing = [], [], []
        for predicate in conjuncts(node.predicate):
            if predicate.refs <= set(child.left.schema):
                left.append(predicate)
            elif predicate.refs <= set(child.right.schema):
                right.append(predicate)
            else:
                crossing.append(predicate)
        yield replace(
            child,
            left=Filter(child.left, conjunction(left)) if left else child.left,
            right=Filter(child.right, conjunction(right)) if right else child.right,
            condition=conjunction((child.condition, *crossing)),
        )


def _join_predicate_rule(node: Rel) -> Iterable[Rel]:
    if not isinstance(node, Join) or node.kind != "inner":
        return
    left, right, crossing = [], [], []
    for predicate in conjuncts(node.condition):
        if predicate == lit(True):
            continue
        if predicate.refs <= set(node.left.schema):
            left.append(predicate)
        elif predicate.refs <= set(node.right.schema):
            right.append(predicate)
        else:
            crossing.append(predicate)
    if left or right:
        yield replace(
            node,
            left=Filter(node.left, conjunction(left)) if left else node.left,
            right=Filter(node.right, conjunction(right)) if right else node.right,
            condition=conjunction(crossing),
        )


def _equi(predicate: Expr, left: Rel, right: Rel) -> bool:
    if predicate.op != "eq":
        return False
    a, b = predicate.args
    return bool(a.refs and b.refs) and (
        (a.refs <= set(left.schema) and b.refs <= set(right.schema))
        or (a.refs <= set(right.schema) and b.refs <= set(left.schema))
    )


class Optimizer:
    """Reusable rule registry, bounded join exploration and cost memo.

    ndv keys may be unqualified table columns or qualified scan identities.
    epoch_weight is the anticipated number of maintenance epochs per bootstrap;
    state_weight prices retained rows independently. Neither is a timer result.
    """

    def __init__(
        self,
        stats: dict[str, TableStats] | None = None,
        budget: int = 2000,
        epoch_weight: float = 100.0,
        state_weight: float = 0.05,
        rules: Iterable[Rule] = (),
    ):
        if not isinstance(budget, int) or isinstance(budget, bool) or budget < 0:
            raise ValueError("budget must be a nonnegative integer")
        if any(not math.isfinite(value) or value < 0 for value in (epoch_weight, state_weight)):
            raise ValueError("cost weights must be finite and nonnegative")
        self.stats, self.budget = dict(stats or {}), budget
        self.epoch_weight, self.state_weight = epoch_weight, state_weight
        self.rules = [
            Rule("projection_elimination_composition", _projection_rule),
            Rule("filter_pushdown", _filter_rule),
            Rule("inner_predicate_pushdown", _join_predicate_rule),
            *rules,
        ]
        self._memo: dict[Rel, _Estimate] = {}
        self.trace: list[dict] = []
        self.explored, self.exhausted = 0, False

    def register(self, rule: Rule) -> None:
        self.rules.append(rule)

    def _take(self) -> bool:
        if self.explored >= self.budget:
            self.exhausted = True
            return False
        self.explored += 1
        return True

    def _room(self) -> bool:
        if self.explored >= self.budget:
            self.exhausted = True
            return False
        return True

    def _cost(self, bootstrap: float, maintenance: float, state: float) -> Cost:
        return Cost(
            bootstrap,
            maintenance,
            state,
            bootstrap + self.epoch_weight * maintenance + self.state_weight * state,
        )

    def _selectivity(self, expr: Expr, ndv: dict[str, float]) -> float:
        if not expr.refs:
            return float(sql_truth(eval_expr(expr, {})) is True)
        if expr.op == "and":
            return self._selectivity(expr.args[0], ndv) * self._selectivity(expr.args[1], ndv)
        if expr.op == "or":
            a, b = (self._selectivity(arg, ndv) for arg in expr.args)
            return a + b - a * b
        if expr.op == "eq":
            if any(arg.op == "lit" and arg.value is None for arg in expr.args):
                return 0.0
            counts = [ndv.get(name, 10.0) for name in expr.refs]
            return 1.0 / max(1.0, *counts)
        if expr.op in {"is_null", "is_not_null"}:
            return 0.1 if expr.op == "is_null" else 0.9
        return 0.3

    def estimate(self, node: Rel) -> _Estimate:
        """Memoize estimated rows, update fraction and the three cost components."""
        if node in self._memo:
            return self._memo[node]
        if isinstance(node, Scan):
            stats = self.stats.get(
                node.alias or node.table, self.stats.get(node.table, TableStats(1000))
            )
            ndv = {
                name: min(
                    stats.rows, stats.ndv.get(name, stats.ndv.get(raw, max(1, stats.rows / 10)))
                )
                for name, raw in zip(node.schema, node.columns)
            }
            result = _Estimate(
                stats.rows,
                ndv,
                stats.change_rate,
                self._cost(stats.rows, stats.rows * stats.change_rate, stats.rows),
            )
            self._memo[node] = result
            return result
        inputs = [self.estimate(child) for child in children(node)]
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
            bootstrap += first.rows
            # The current backend scans touched groups, not reversible counters.
            maintenance += min(first.rows, first.rows * rate * max(1, first.rows / max(1, rows)))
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
        self._memo[node] = result
        return result

    @staticmethod
    def _expr_ndv(expr: Expr, estimate: _Estimate) -> float:
        return (
            estimate.ndv.get(expr.value, max(1.0, estimate.rows**0.5))
            if expr.op == "col"
            else max(1.0, estimate.rows**0.5)
        )

    def _normalize(self, node: Rel) -> Rel:
        node = replace_children(node, tuple(self._normalize(child) for child in children(node)))
        while self._room():
            rewritten = False
            for rule in self.rules:
                if rule.phase != "normalize":
                    continue
                candidate = next(iter(rule.apply(node)), None)
                if candidate is None or candidate == node:
                    continue
                if candidate.schema != node.schema:
                    raise ValueError("normalization rule changed the output schema: " + rule.name)
                if not self._take():
                    return node
                self.trace.append(
                    {"rule": rule.name, "before": repr(node), "after": repr(candidate)}
                )
                node = replace_children(
                    candidate, tuple(self._normalize(child) for child in children(candidate))
                )
                rewritten = True
                break
            if not rewritten:
                break
        return node

    def _physical_join(self, node: Join, explore: bool) -> Join:
        predicates = tuple(expr for expr in conjuncts(node.condition) if expr != lit(True))
        has_key = any(_equi(expr, node.left, node.right) for expr in predicates)
        if node.kind != "inner":
            if not predicates or not all(_equi(expr, node.left, node.right) for expr in predicates):
                raise ValueError("non-inner joins require pure equijoin conditions in this backend")
            return replace(node, algorithm="indexed")
        fallback = replace(node, algorithm="indexed" if has_key else "nested_loop")
        if not has_key or not explore or not self._take():
            return fallback
        loop = replace(node, algorithm="nested_loop")
        chosen = min((fallback, loop), key=lambda plan: self.estimate(plan).cost.score)
        self.trace.append(
            {
                "rule": "physical_join",
                "selected": chosen.algorithm,
                "indexed_score": self.estimate(fallback).cost.score,
                "nested_loop_score": self.estimate(loop).cost.score,
            }
        )
        return chosen

    def _fallback(self, node: Rel) -> Rel:
        node = replace_children(node, tuple(self._fallback(child) for child in children(node)))
        return self._physical_join(node, False) if isinstance(node, Join) else node

    @staticmethod
    def _region(node: Rel) -> tuple[list[Rel], list[Expr]]:
        if isinstance(node, Join) and node.kind == "inner":
            left, left_pred = Optimizer._region(node.left)
            right, right_pred = Optimizer._region(node.right)
            return left + right, left_pred + right_pred + [
                expr for expr in conjuncts(node.condition) if expr != lit(True)
            ]
        return [node], []

    def _ordered_region(
        self, leaves: tuple[Rel, ...], predicates: list[Expr], schema: tuple[str, ...]
    ) -> Rel:
        current = leaves[0]
        pending = list(predicates)
        for leaf in leaves[1:]:
            available = set(current.schema + leaf.schema)
            active = [expr for expr in pending if expr.refs <= available]
            pending = [expr for expr in pending if expr.refs - available]
            current = self._physical_join(Join(current, leaf, conjunction(active)), True)
        if pending:
            raise ValueError("join search lost a predicate's input")
        if current.schema != schema:
            current = Project(current, tuple((name, col(name)) for name in schema))
        return current

    def _search(self, node: Rel) -> Rel:
        if isinstance(node, Join) and node.kind == "inner":
            leaves, predicates = self._region(node)
            optimized = tuple(self._search(leaf) for leaf in leaves)
            replacements = iter(optimized)

            def restore_shape(part: Rel) -> Rel:
                if isinstance(part, Join) and part.kind == "inner":
                    return self._physical_join(
                        replace(
                            part, left=restore_shape(part.left), right=restore_shape(part.right)
                        ),
                        False,
                    )
                return next(replacements)

            best = restore_shape(node)
            seen = {best}
            for order in permutations(optimized):
                if not self._take():
                    break
                candidate = self._ordered_region(order, predicates, node.schema)
                if candidate in seen:
                    continue
                seen.add(candidate)
                if self.estimate(candidate).cost.score < self.estimate(best).cost.score:
                    best = candidate
                    self.trace.append(
                        {
                            "rule": "inner_join_reorder",
                            "order": [repr(leaf) for leaf in order],
                            "score": self.estimate(best).cost.score,
                        }
                    )
        else:
            best = replace_children(node, tuple(self._search(child) for child in children(node)))
            if isinstance(best, Join):
                best = self._physical_join(best, True)
        for rule in self.rules:
            if rule.phase != "explore" or not self._room():
                continue
            candidates = iter(rule.apply(best))
            while self._room():
                candidate = next(candidates, None)
                if candidate is None:
                    break
                if not self._take():
                    break
                if candidate.schema != best.schema:
                    raise ValueError("exploration rule changed the output schema: " + rule.name)
                candidate = self._fallback(candidate)
                if self.estimate(candidate).cost.score < self.estimate(best).cost.score:
                    best = candidate
                    self.trace.append({"rule": rule.name, "selected": repr(candidate)})
        return best

    def optimize(self, plan: Rel) -> OptimizationResult:
        self._memo, self.trace = {}, []
        self.explored, self.exhausted = 0, False
        original = self._fallback(plan)
        original_cost = self.estimate(original).cost
        normalized = self._normalize(plan)
        selected = self._search(normalized)
        # The model can dislike a normalization. Preserve the original candidate
        # as a real fallback rather than declaring every rewrite a cost win.
        if self.estimate(selected).cost.score > original_cost.score:
            selected = original
        return OptimizationResult(
            selected,
            original_cost,
            self.estimate(selected).cost,
            list(self.trace),
            self.explored,
            self.exhausted,
        )
