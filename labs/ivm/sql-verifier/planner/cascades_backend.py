"""Structured DBSP nodes searched by the repository's real Cascades planner."""

from dataclasses import dataclass, fields, replace

from cascades.planner import CascadesPlanner
from optimizer.model import Convention, Cost, RelNode, TraitSet
from optimizer.rules import Rule

from ..core import relational as r
from ..engine.aggregate_nodes import classify_retractable_aggregate
from ..engine.backend import equality_keys
from .cost_model import DBSPCostEstimator
from .explain import format_explain
from .join_rules import JoinReorderRule
from .optimizer import _filter_rule, _join_predicate_rule, _projection_rule


def logical_view(node: r.Rel) -> r.Rel:
    """Strip physical join annotations so logical memo keys stay canonical."""
    rebuilt = r.replace_children(node, tuple(logical_view(child) for child in r.children(node)))
    return replace(rebuilt, algorithm="logical") if isinstance(rebuilt, r.Join) else rebuilt


@dataclass(frozen=True)
class PlannedCircuit:
    """Physical relational plan, selected aggregate algorithms, and explain trace."""

    plan: r.Rel
    aggregate_algorithms: dict[r.Aggregate, str]
    explain: dict


class CircuitRel(RelNode):
    def __init__(self, template, inputs, estimator, physical=False, algorithm=None, schema=None):
        super().__init__(inputs, TraitSet(Convention.DBSP if physical else Convention.NONE))
        self.template = template
        self.estimator = estimator
        self.impl = algorithm
        self.schema = template.schema if schema is None else schema
        self.semantic_key = (
            type(template).__name__,
            self.schema,
            tuple(
                (f.name, getattr(template, f.name))
                for f in fields(template)
                if f.name not in {"child", "left", "right", "algorithm"}
            ),
        )

    def raw(self):
        node = r.replace_children(self.template, tuple(child.lower() for child in self.inputs))
        return replace(node, algorithm=self.impl or "logical") if isinstance(node, r.Join) else node

    def lower(self):
        node = self.raw()
        if node.schema != self.schema:
            node = r.Project(node, tuple((name, r.col(name)) for name in self.schema))
        return node

    def logical_lower(self):
        return logical_view(self.lower())

    def aggregate_algorithms(self) -> dict[r.Aggregate, str]:
        result: dict[r.Aggregate, str] = {}
        for child in self.inputs:
            result.update(child.aggregate_algorithms())
        raw = self.raw()
        if isinstance(raw, r.Aggregate) and self.impl is not None:
            result[raw] = self.impl
        return result

    def explain_name(self):
        return f"DBSP/{type(self.template).__name__}/{self.impl or self.trait_set.convention.value}"

    def compute_row_count(self):
        return self.estimator.estimate_plan(self.lower(), self.aggregate_algorithms()).rows


class Implement(Rule):
    def __init__(self, source_types=None, incremental_aggregates=True):
        super().__init__("DBSP physical implementation")
        self.source_types = source_types
        self.incremental_aggregates = incremental_aggregates

    def matches(self, rel):
        return isinstance(rel, CircuitRel) and rel.trait_set.convention == Convention.NONE

    def transform(self, match):
        node = match.root
        if any(child.trait_set.convention != Convention.DBSP for child in node.inputs):
            return []
        algorithms = [None]
        if isinstance(node.template, r.Join):
            algorithms = ["nested_loop"]
            if equality_keys(node.raw())[0]:
                algorithms.append("indexed")
        elif isinstance(node.template, r.Aggregate):
            algorithms = []
            if self.incremental_aggregates and self.source_types is not None:
                retractable = classify_retractable_aggregate(
                    node.logical_lower(), self.source_types
                )
                if retractable is not None:
                    algorithms.append(retractable)
            algorithms.append("group_rescan")
        return [
            CircuitRel(node.template, node.inputs, node.estimator, True, algorithm, node.schema)
            for algorithm in algorithms
        ]


class Rewrite(Rule):
    def __init__(self, wrap):
        super().__init__("DBSP structured normalization")
        self.wrap = wrap

    def matches(self, rel):
        return isinstance(rel, CircuitRel) and rel.trait_set.convention == Convention.NONE

    def transform(self, match):
        logical = match.root.logical_lower()
        # These rules preserve bound expressions, aliases, predicates and output order.
        return [
            self.wrap(candidate)
            for rule in (_filter_rule, _join_predicate_rule, _projection_rule)
            for candidate in rule(logical)
            if candidate != logical
        ]


def plan_circuit(
    plan,
    stats,
    budget=2000,
    epoch_weight=100.0,
    state_weight=0.05,
    source_types=None,
    incremental_aggregates=True,
) -> PlannedCircuit:
    if type(budget) is not int or budget < 0:
        raise ValueError("budget must be a nonnegative integer")
    estimator = DBSPCostEstimator(stats, epoch_weight=epoch_weight, state_weight=state_weight)
    cache = {}

    def wrap(node):
        canonical = logical_view(node)
        if canonical not in cache:
            cache[canonical] = CircuitRel(
                canonical, [wrap(c) for c in r.children(canonical)], estimator
            )
        return cache[canonical]

    def cost(node):
        estimate = estimator.estimate_plan(node.lower(), node.aggregate_algorithms())
        return Cost(
            estimate.rows,
            estimate.cost.maintenance,
            estimate.cost.state,
            objective=estimate.cost.score,
        )

    class BoundedRewrite(Rewrite):
        def __init__(self, wrap_fn, limit):
            super().__init__(wrap_fn)
            self.remaining = limit
            self.seen_logical: set[r.Rel] = set()
            self.generated = 0

        def transform(self, match):
            if self.remaining <= 0:
                return []
            logical = match.root.logical_lower()
            if logical in self.seen_logical:
                return []
            self.seen_logical.add(logical)
            candidates = super().transform(match)[: self.remaining]
            self.remaining -= len(candidates)
            self.generated += len(candidates)
            return candidates

    rewrite_rule = BoundedRewrite(wrap, budget)
    join_reorder_rule = JoinReorderRule(wrap, estimator, budget)
    implement_rule = Implement(
        source_types=source_types, incremental_aggregates=incremental_aggregates
    )
    planner = CascadesPlanner(
        rules=[rewrite_rule, join_reorder_rule, implement_rule], verbose=False, cost_fn=cost
    )
    planner.set_root(wrap(plan))
    selected = planner.optimize()
    if selected is None:
        raise RuntimeError("Cascades produced no DBSP implementation")
    lowered = selected.lower()
    agg_algorithms = selected.aggregate_algorithms()
    explain = {
        "planner": "cascades.planner.CascadesPlanner",
        "convention": "DBSP",
        "memo_groups": len(planner.memo.groups),
        "rules": planner.trace.rule_firings,
        "tasks": planner.trace.task_sequence,
        "plan": repr(lowered),
        "aggregate_algorithms": {repr(agg): algo for agg, algo in agg_algorithms.items()},
        "normalized_candidates": rewrite_rule.generated,
        "join_reorder_candidates": join_reorder_rule.generated,
        "cost": vars(estimator.estimate_plan(lowered, agg_algorithms).cost),
        "original_cost": vars(estimator.estimate_plan(plan).cost),
        "cost_kind": "estimated work, not milliseconds",
    }
    explain["explain_text"] = format_explain(
        lowered,
        agg_algorithms,
        explain,
        estimator=estimator,
        original_plan=plan,
        verbose=False,
    )
    return PlannedCircuit(lowered, agg_algorithms, explain)


def optimize(
    plan,
    stats,
    budget=2000,
    epoch_weight=100.0,
    state_weight=0.05,
    source_types=None,
    incremental_aggregates=True,
):
    planned = plan_circuit(
        plan,
        stats,
        budget=budget,
        epoch_weight=epoch_weight,
        state_weight=state_weight,
        source_types=source_types,
        incremental_aggregates=incremental_aggregates,
    )
    return planned.plan, planned.explain
