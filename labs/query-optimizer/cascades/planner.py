"""
Cascades Planner — top-down, Graefe 1995-style optimizer.

Architecture mirrors the Cascades algorithm:
  - Memo: explicit Group → GroupExpression structure with O(1) structural deduplication
  - Task Stack: OptimizeGroup, OptimizeExpression, EnforceProperties
  - Real branch-and-bound pruning: admissible lower bounds + top-down budget propagation
  - Top-down exploration from root Group

Key differences from Volcano (Calcite default):
  - Top-down vs bottom-up
  - Explicit task stack vs flat FIFO queue
  - Online lower-bound & physical upper-bound cost pruning vs exhaustive exploration
  - Structural Memo sharing of equivalent subplans
"""

from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from optimizer.cost import (
    _node_cost,
    compute_cost,
    get_local_lower_bound_cost,
    get_lower_bound_cost,
)
from optimizer.model import Convention, Cost, RelNode, TraitSet, node_attributes, plan_key
from optimizer.rules import Rule, RuleMatch, default_rules

_LOGICAL_OP_NAMES = {
    "PhysicalJoin": "LogicalJoin",
    "PhysicalFilter": "LogicalFilter",
    "PhysicalProject": "LogicalProject",
    "PhysicalTableScan": "TableScan",
    "PhysicalAggregate": "LogicalAggregate",
}


def _canonical_attrs(rel: RelNode, logical_name: str) -> tuple[tuple[str, Any], ...]:
    attrs = dict(node_attributes(rel))
    if logical_name == "LogicalJoin":
        attrs.setdefault("join_type", "inner")
    return tuple(sorted(attrs.items()))


# ──────────────────────────────────────────────
# Budget Helpers (Branch-and-Bound)
# ──────────────────────────────────────────────


def _subtract_budget(budget: Cost, spent: Cost) -> Cost:
    """Compute remaining admissible cost budget (budget - spent) for a child group.

    Because Cost compares lexicographically by (rows, cpu, io), subtracting
    rows strictly bounds the child's maximum admissible row count; cpu and io
    only tighten when rows match, so we leave cpu/io unbounded unless rows is
    exact to preserve strict optimality.
    """
    if budget is Cost.INFINITY:
        return Cost.INFINITY
    if budget.objective is not None or spent.objective is not None:
        return Cost.INFINITY
    rem_rows = budget.rows - spent.rows
    if rem_rows < 0:
        return Cost(rows=-1.0, cpu=0.0, io=0.0)
    if rem_rows > 0:
        return Cost(rows=rem_rows, cpu=float("inf"), io=float("inf"))
    rem_cpu = budget.cpu - spent.cpu
    if rem_cpu < 0:
        return Cost(rows=0.0, cpu=-1.0, io=0.0)
    if rem_cpu > 0:
        return Cost(rows=0.0, cpu=rem_cpu, io=float("inf"))
    return Cost(rows=0.0, cpu=0.0, io=budget.io - spent.io)


# ──────────────────────────────────────────────
# Memo Structure
# ──────────────────────────────────────────────


class GroupState(Enum):
    """State of a Group during optimization (like Cascades)."""

    UNOPTIMIZED = "UNOPTIMIZED"
    OPTIMIZING = "OPTIMIZING"
    OPTIMIZED = "OPTIMIZED"


@dataclass
class Group:
    """
    An equivalence class in the Memo.
    Like Cascades' Group — contains multiple GroupExpressions.
    """

    id: int
    expressions: list[GroupExpression] = field(default_factory=list)
    state: GroupState = GroupState.UNOPTIMIZED
    upper_bound: Cost = Cost.INFINITY  # Current best known physical cost
    lower_bound: Cost = Cost()  # Admissible minimum possible cost
    best_expr: GroupExpression | None = None
    required_traits: TraitSet = field(default_factory=TraitSet)

    def add_expression(self, expr: GroupExpression) -> None:
        expr.group = self
        if expr not in self.expressions:
            self.expressions.append(expr)

    def update_best(self) -> None:
        """Update the best expression based on cost. Prefer physical when costs are equal."""
        best_cost = Cost.INFINITY
        best = None
        for expr in self.expressions:
            if expr.is_logical:
                continue
            if expr.total_cost < best_cost:
                best_cost = expr.total_cost
                best = expr
            elif (
                expr.total_cost == best_cost
                and best is not None
                and (not expr.is_logical and best.is_logical)
            ):
                best = expr
        self.best_expr = best
        if best_cost < Cost.INFINITY:
            self.upper_bound = best_cost

    def __repr__(self) -> str:
        return (
            f"Group#{self.id}({self.state.value}, "
            f"{len(self.expressions)} exprs, best={self.best_expr})"
        )


@dataclass
class GroupExpression:
    """
    A RelNode placed in a Group, with children pointing to Groups.
    Like Cascades' GroupExpression.
    """

    rel: RelNode
    group: Group | None = None
    child_groups: list[Group] = field(default_factory=list)
    local_cost: Cost = Cost()
    total_cost: Cost = Cost.INFINITY
    is_logical: bool = True  # Logical vs Physical
    cost_fn: Callable[[RelNode], Cost] = field(default=compute_cost, repr=False)

    def compute_total_cost(self) -> Cost:
        """
        Total cost = local cost + sum of children's best costs.
        This is the core of Cascades' bottom-up cost propagation.
        """
        if self.is_logical:
            self.total_cost = Cost.INFINITY
        else:
            self.local_cost = _node_cost(self.rel) if self.cost_fn is compute_cost else Cost()
            self.total_cost = self.cost_fn(self.rel)
        return self.total_cost

    def __repr__(self) -> str:
        tag = "L" if self.is_logical else "P"
        return (
            f"GroupExpr#{id(self) % 1000}({tag} {self.rel.explain_name()}, cost={self.total_cost})"
        )


# ──────────────────────────────────────────────
# Memo
# ──────────────────────────────────────────────


class Memo:
    """
    The Memo data structure: explicit DAG of Groups and GroupExpressions with
    O(1) structural deduplication by canonical logical plan_key.
    """

    def __init__(self, cost_fn: Callable[[RelNode], Cost] = compute_cost):
        self.cost_fn = cost_fn
        self.groups: list[Group] = []
        self._next_group_id = 0
        self.root_group: Group | None = None
        # Structural deduplication index keyed by (logical_op, attrs, child_group_ids) -> Group
        self._group_by_expr_key: dict[tuple[Any, ...], Group] = {}
        # Fast instance index: rel.id -> Group
        self._group_by_rel_id: dict[int, Group] = {}
        self.dedup_hits: int = 0

    @staticmethod
    def logical_expr_key(rel: RelNode, child_groups: list[Group]) -> tuple[Any, ...]:
        """Group-level logical signature (Graefe 1995 Memo hash key)."""
        lname = _LOGICAL_OP_NAMES.get(type(rel).__name__, type(rel).__name__)
        return (lname, _canonical_attrs(rel, lname), tuple(g.id for g in child_groups))

    @staticmethod
    def expr_key(rel: RelNode, child_groups: list[Group]) -> tuple[Any, ...]:
        """Group-level full signature (distinguishes logical vs physical impl/traits)."""
        lname = _LOGICAL_OP_NAMES.get(type(rel).__name__, type(rel).__name__)
        return (
            type(rel).__name__,
            _canonical_attrs(rel, lname),
            rel.trait_set,
            getattr(rel, "impl", None),
            tuple(g.id for g in child_groups),
        )

    def register_index(
        self, rel: RelNode, group: Group, child_groups: list[Group] | None = None
    ) -> None:
        """Index rel by id and (when child_groups known) by Group-level logical signature."""
        self._group_by_rel_id[rel.id] = group
        if child_groups is not None:
            lkey = self.logical_expr_key(rel, child_groups)
            self._group_by_expr_key.setdefault(lkey, group)

    def lookup_group_by_id(self, rel: RelNode) -> Group | None:
        return self._group_by_rel_id.get(rel.id)

    def lookup_group_by_key(self, rel: RelNode, child_groups: list[Group]) -> Group | None:
        lkey = self.logical_expr_key(rel, child_groups)
        found = self._group_by_expr_key.get(lkey)
        if found is not None:
            self._group_by_rel_id[rel.id] = found
            self.dedup_hits += 1
        return found

    def add_group(self, rel: RelNode) -> Group:
        """Create a new Group containing a single GroupExpression."""
        lb = get_lower_bound_cost(rel) if self.cost_fn is compute_cost else Cost()
        group = Group(id=self._next_group_id, lower_bound=lb)
        self._next_group_id += 1

        expr = GroupExpression(rel=rel, cost_fn=self.cost_fn)
        group.add_expression(expr)
        self.groups.append(group)
        self.register_index(rel, group, [])

        return group

    def add_expression_to_group(
        self, group: Group, rel: RelNode, child_groups: list[Group], is_logical: bool = True
    ) -> GroupExpression:
        """Add a new GroupExpression to an existing Group."""
        expr = GroupExpression(
            rel=rel,
            child_groups=child_groups,
            local_cost=_node_cost(rel) if self.cost_fn is compute_cost else Cost(),
            is_logical=is_logical,
            cost_fn=self.cost_fn,
        )
        group.add_expression(expr)
        self.register_index(rel, group, child_groups)
        return expr

    def total_expressions(self) -> int:
        return sum(len(g.expressions) for g in self.groups)

    def __repr__(self) -> str:
        return f"Memo({len(self.groups)} groups, {self.total_expressions()} exprs)"

    def explain(self, indent: int = 0) -> str:
        lines = [f"{'  ' * indent}Memo ({len(self.groups)} groups):"]
        for group in self.groups:
            lines.append(self._explain_group(group, indent + 1))
        return "\n".join(lines)

    def _explain_group(self, group: Group, indent: int) -> str:
        prefix = "  " * indent
        marker = " ← best" if group.best_expr else ""
        lines = [
            f"{prefix}Group#{group.id} ({group.state.value}, "
            f"{len(group.expressions)} exprs, lb={group.lower_bound}, ub={group.upper_bound}){marker}"
        ]

        for expr in group.expressions:
            child_refs = (
                ", ".join(f"G{g.id}" for g in expr.child_groups) if expr.child_groups else "leaf"
            )
            best_mark = " ★" if expr is group.best_expr else ""
            lines.append(
                f"{prefix}  └─ {expr.rel.explain_name()}#{expr.rel.id} "
                f"[children: {child_refs}] {expr.total_cost}{best_mark}"
            )

        return "\n".join(lines)


# ──────────────────────────────────────────────
# Task System (Cascades-style)
# ──────────────────────────────────────────────


class Task(ABC):
    """Base class for Cascades optimization tasks."""

    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def execute(self, planner: CascadesPlanner) -> None: ...


class OptimizeGroup(Task):
    """
    Find the best implementation of a Group within an optional cost upper bound.
    Mirrors Cascades' OptimizeGroup task with branch-and-bound pruning.
    """

    def __init__(self, group: Group, upper_bound: Cost = Cost.INFINITY):
        self.group = group
        self.upper_bound = upper_bound

    def name(self) -> str:
        return f"OptimizeGroup(G#{self.group.id}, ub={self.upper_bound})"

    def execute(self, planner: CascadesPlanner) -> None:
        planner.trace.log(f"  Task: {self.name()}")

        # Already optimized: reuse cached winner if it fits or group is exhausted.
        if self.group.state == GroupState.OPTIMIZED and (
            self.upper_bound >= self.group.upper_bound or self.group.best_expr is not None
        ):
            planner.trace.log(f"    → Already optimized, skip (ub={self.group.upper_bound})")
            return

        # True branch-and-bound lower-bound pruning BEFORE exploring this group.
        # Keep group UNOPTIMIZED so a later parent with a looser budget can retry it.
        if (
            planner.enable_pruning
            and self.upper_bound < Cost.INFINITY
            and not self.group.lower_bound < self.upper_bound
        ):
            planner.trace.log(
                f"    → PRUNED (LB): lower_bound={self.group.lower_bound} >= upper_bound={self.upper_bound}"
            )
            planner.trace.log_lower_bound_pruning(
                f"Group#{self.group.id} pruned by lower bound "
                f"(lb={self.group.lower_bound} >= ub={self.upper_bound})"
            )
            return

        self.group.state = GroupState.OPTIMIZING
        self.group.required_traits = self._determine_required_traits(planner)

        # Phase 1: Recursively optimize children with budget propagation
        planner.trace.log("    → Recursively optimizing children...")
        self._optimize_children_recursive(planner)

        # Phase 2: Apply exploration & implementation rules with online branch-and-bound
        planner.trace.log("    → Applying exploration rules...")
        planner._apply_exploration_rules(self.group, self.upper_bound)

        # Phase 3: Compute total costs and pick best
        for expr in self.group.expressions:
            expr.compute_total_cost()
        self.group.update_best()

        if self.group.best_expr is not None or self.upper_bound is Cost.INFINITY:
            self.group.state = GroupState.OPTIMIZED
        else:
            # Pruned under a tight upper bound; allow retry under looser budgets.
            self.group.state = GroupState.UNOPTIMIZED
        planner.trace.log(f"    → Done. Best: {self.group.best_expr}")

    def _optimize_children_recursive(self, planner: CascadesPlanner) -> None:
        """Recursively optimize child groups while propagating tighter upper bounds."""
        seen_groups: set[int] = set()
        for expr in list(self.group.expressions):
            local_lb = (
                get_local_lower_bound_cost(expr.rel) if planner.cost_fn is compute_cost else Cost()
            )
            for idx, child_group in enumerate(expr.child_groups):
                if child_group.id in seen_groups:
                    continue
                seen_groups.add(child_group.id)

                sibling_lb = Cost()
                for j, other in enumerate(expr.child_groups):
                    if j != idx:
                        sibling_lb = sibling_lb + (
                            other.upper_bound
                            if other.state == GroupState.OPTIMIZED
                            and other.upper_bound < Cost.INFINITY
                            else other.lower_bound
                        )

                effective_ub = (
                    self.group.upper_bound
                    if self.group.upper_bound < self.upper_bound
                    else self.upper_bound
                )
                child_ub = (
                    _subtract_budget(effective_ub, local_lb + sibling_lb)
                    if planner.enable_pruning and planner.cost_fn is compute_cost
                    else Cost.INFINITY
                )

                planner.trace.log(
                    f"    → Recurse: OptimizeGroup(G#{child_group.id}, ub={child_ub})"
                )
                planner.trace.log_task(f"OptimizeGroup(G#{child_group.id}, ub={child_ub})")
                OptimizeGroup(child_group, child_ub).execute(planner)

    def _determine_required_traits(self, planner: CascadesPlanner) -> TraitSet:
        return TraitSet(convention=Convention.NONE)


class OptimizeExpression(Task):
    """
    Find the best implementation given a GroupExpression.
    Like Cascades' OptimizeExpression task.
    """

    def __init__(self, expr: GroupExpression, upper_bound: Cost):
        self.expr = expr
        self.upper_bound = upper_bound

    def name(self) -> str:
        return f"OptimizeExpression({self.expr})"

    def execute(self, planner: CascadesPlanner) -> None:
        planner.trace.log(f"  Task: {self.name()}")

        if (
            planner.enable_pruning
            and self.upper_bound < Cost.INFINITY
            and not self.expr.local_cost < self.upper_bound
        ):
            planner.trace.log_lower_bound_pruning(
                f"OptimizeExpression pruned: local_cost={self.expr.local_cost} >= ub={self.upper_bound}"
            )
            return

        for child_group in self.expr.child_groups:
            child_ub = (
                _subtract_budget(self.upper_bound, self.expr.local_cost)
                if planner.enable_pruning and planner.cost_fn is compute_cost
                else Cost.INFINITY
            )
            planner._task_stack.append(OptimizeGroup(child_group, child_ub))
            planner.trace.log(f"    → Push OptimizeGroup(G#{child_group.id}, ub={child_ub})")

        self.expr.compute_total_cost()


class EnforceProperties(Task):
    """
    Ensure that a Group can deliver the required properties.
    Like Cascades' Enforcer task.
    """

    def __init__(self, group: Group, required: TraitSet):
        self.group = group
        self.required = required

    def name(self) -> str:
        return f"EnforceProperties(G#{self.group.id}, need={self.required})"

    def execute(self, planner: CascadesPlanner) -> None:
        planner.trace.log(f"  Task: {self.name()}")

        for expr in self.group.expressions:
            if expr.rel.trait_set.satisfies(self.required):
                planner.trace.log(f"    → Already satisfied by {expr}")
                return

        planner.trace.log("    → Would add enforcer expressions (simplified)")


# ──────────────────────────────────────────────
# Trace
# ──────────────────────────────────────────────


@dataclass
class CascadesTrace:
    """Records the Cascades optimization process."""

    events: list[str] = field(default_factory=list)
    task_sequence: list[str] = field(default_factory=list)
    rule_firings: list[tuple[str, str]] = field(default_factory=list)  # (rule_name, rel_name)
    pruning_events: list[str] = field(default_factory=list)
    lower_bound_prunings: int = 0
    physical_prunings: int = 0
    groups_created: list[Group] = field(default_factory=list)

    def log(self, msg: str) -> None:
        self.events.append(msg)

    def log_task(self, name: str) -> None:
        self.task_sequence.append(name)

    def log_rule(self, rule_name: str, rel_name: str) -> None:
        self.rule_firings.append((rule_name, rel_name))

    def log_pruning(self, msg: str) -> None:
        self.physical_prunings += 1
        self.pruning_events.append(msg)

    def log_lower_bound_pruning(self, msg: str) -> None:
        self.lower_bound_prunings += 1
        self.pruning_events.append(msg)


# ──────────────────────────────────────────────
# Cascades Planner
# ──────────────────────────────────────────────


class CascadesPlanner:
    """
    Cascades-style optimizer: top-down, task-stack driven, structurally deduplicated,
    branch-and-bound cost-pruned.
    """

    def __init__(
        self,
        rules: list[Rule] | None = None,
        verbose: bool = True,
        enable_pruning: bool = True,
        cost_fn: Callable[[RelNode], Cost] = compute_cost,
    ):
        self.rules = default_rules() if rules is None else rules
        self.enable_pruning = enable_pruning
        self.verbose = verbose

        self.cost_fn = cost_fn
        self.memo = Memo(cost_fn)
        self._task_stack: list[Task] = []

        self.trace = CascadesTrace()

    def set_root(self, root: RelNode) -> None:
        """
        Register the root RelNode and build the initial Memo.
        Unlike Volcano, this is top-down: we create Groups as we traverse down.
        """
        self.trace.log("Building initial Memo (top-down traversal)")
        self.memo.root_group = self._build_memo(root)
        self.trace.log(f"Memo built: {len(self.memo.groups)} groups")

    def _build_memo(self, rel: RelNode) -> Group:
        """
        Build the Memo by traversing the RelNode tree top-down.
        Uses O(1) Group-ID structural deduplication so equivalent subplans share a Group.
        """
        existing = self.memo.lookup_group_by_id(rel)
        if existing is not None:
            return existing

        child_groups = [self._build_memo(child) for child in rel.inputs]

        existing = self.memo.lookup_group_by_key(rel, child_groups)
        if existing is not None:
            return existing

        lb = get_lower_bound_cost(rel) if self.cost_fn is compute_cost else Cost()
        group = Group(id=len(self.memo.groups), lower_bound=lb)

        expr = GroupExpression(
            rel=rel,
            child_groups=child_groups,
            local_cost=_node_cost(rel) if self.cost_fn is compute_cost else Cost(),
            is_logical=rel.trait_set.convention == Convention.NONE,
            cost_fn=self.cost_fn,
        )
        group.add_expression(expr)
        self.memo.groups.append(group)
        self.memo.register_index(rel, group, child_groups)
        self.trace.groups_created.append(group)
        self.trace.log(f"  Created Group#{group.id} for {rel.explain_name()} (lb={lb})")

        return group

    def optimize(self) -> RelNode | None:
        """
        Run the Cascades optimization.
        1. Push OptimizeGroup task for root Group
        2. Process task stack (LIFO)
        3. Cost-based branch-and-bound pruning during recursion
        """
        if self.memo.root_group is None:
            raise RuntimeError("Must call set_root() first")

        self.trace.log("Starting optimization (top-down, task-stack driven)")
        self._task_stack.append(OptimizeGroup(self.memo.root_group, Cost.INFINITY))

        iteration = 0
        while self._task_stack:
            iteration += 1
            task = self._task_stack.pop()  # LIFO

            self.trace.log(f"[Iter {iteration}] Pop: {task.name()}")
            self.trace.log_task(task.name())

            task.execute(self)

        self.trace.log(f"Optimization complete ({iteration} iterations)")
        return self._find_best_exp()

    def _apply_exploration_rules(self, group: Group, upper_bound: Cost = Cost.INFINITY) -> None:
        """
        Apply exploration and implementation rules to expressions in this Group.
        Deduplicates GroupExpressions by Group-ID signature (preventing combinatorial
        subtree blowup) and applies two-stage branch-and-bound pruning when enabled:
          1. Pre-evaluation lower-bound pruning (local_cost + child lower bounds >= running_best)
          2. Post-evaluation physical pruning (exact physical cost >= running_best)
        """
        seen = {self.memo.expr_key(expr.rel, expr.child_groups) for expr in group.expressions}
        index = 0
        running_best = upper_bound if upper_bound < group.upper_bound else group.upper_bound

        while index < len(group.expressions):
            expr = group.expressions[index]
            index += 1
            for cg in expr.child_groups:
                if cg is not group and cg.state != GroupState.OPTIMIZED:
                    OptimizeGroup(cg).execute(self)

            # Explore logical rules across child-group logical alternatives first;
            # then bind best physical children on a shallow clone for implementation
            # rules so logical subtrees in the Memo are never mutated in-place.
            for implementation_pass in (False, True):
                candidates = (
                    [self._with_physical_children(expr.rel)]
                    if implementation_pass
                    else self._logical_bindings(expr)
                )
                for candidate_rel in candidates:
                    for rule in self.rules:
                        if not rule.matches(candidate_rel):
                            continue
                        for new_rel in rule.transform(RuleMatch(rule, candidate_rel, [])):
                            logical = new_rel.trait_set.convention == Convention.NONE

                            # Build or reuse structurally deduplicated child Groups first so
                            # expression deduplication operates on Group IDs, not concrete subtrees.
                            child_groups = [
                                self._find_or_build_group_for_rel(c) for c in new_rel.inputs
                            ]
                            key = self.memo.expr_key(new_rel, child_groups)
                            if key in seen:
                                continue
                            seen.add(key)

                            # Pre-recursion lower-bound check for physical candidates.
                            if (
                                self.enable_pruning
                                and not logical
                                and running_best < Cost.INFINITY
                                and self.cost_fn is compute_cost
                            ):
                                local_est = _node_cost(new_rel)
                                children_lb = Cost()
                                for cg in child_groups:
                                    children_lb = children_lb + (
                                        cg.upper_bound
                                        if cg.state == GroupState.OPTIMIZED
                                        and cg.upper_bound < Cost.INFINITY
                                        else cg.lower_bound
                                    )
                                if not (local_est + children_lb) < running_best:
                                    self.trace.log_lower_bound_pruning(
                                        f"Lower-bound pruned physical candidate {new_rel.explain_name()}: "
                                        f"est={local_est + children_lb} >= ub={running_best}"
                                    )
                                    continue

                            # Optimize unoptimized child groups with propagated budget.
                            pruned_child = False
                            for c_idx, cg in enumerate(child_groups):
                                if cg is group or cg.state == GroupState.OPTIMIZED:
                                    continue
                                child_ub = Cost.INFINITY
                                if (
                                    self.enable_pruning
                                    and not logical
                                    and running_best < Cost.INFINITY
                                    and self.cost_fn is compute_cost
                                ):
                                    local_lb = _node_cost(new_rel)
                                    sib_lb = Cost()
                                    for j, ocg in enumerate(child_groups):
                                        if j != c_idx:
                                            sib_lb = sib_lb + (
                                                ocg.upper_bound
                                                if ocg.state == GroupState.OPTIMIZED
                                                and ocg.upper_bound < Cost.INFINITY
                                                else ocg.lower_bound
                                            )
                                    child_ub = _subtract_budget(running_best, local_lb + sib_lb)
                                OptimizeGroup(cg, child_ub).execute(planner=self)
                                if cg.state != GroupState.OPTIMIZED and child_ub < Cost.INFINITY:
                                    pruned_child = True
                                    break
                            if pruned_child:
                                continue

                            if not logical:
                                self._update_rel_children(new_rel)
                            cost = Cost.INFINITY if logical else self.cost_fn(new_rel)
                            if self.enable_pruning and not logical and not cost < running_best:
                                self.trace.log_pruning(
                                    f"Exact candidate pruned: {new_rel.explain_name()} "
                                    f"(cost={cost} >= ub={running_best})"
                                )
                                continue
                            added = self.memo.add_expression_to_group(
                                group, new_rel, child_groups, logical
                            )
                            added.compute_total_cost()
                            self.trace.log_rule(rule.name, new_rel.explain_name())
                            if not logical and cost < running_best:
                                running_best = cost

    def _logical_bindings(self, expr: GroupExpression) -> list[RelNode]:
        """Yield expr.rel plus single-child logical group substitutions for Cascades rule matching."""
        bindings: list[RelNode] = [expr.rel]
        if not expr.is_logical or not expr.child_groups:
            return bindings
        seen_keys = {plan_key(expr.rel)}
        for idx, cg in enumerate(expr.child_groups):
            for child_expr in cg.expressions:
                if not child_expr.is_logical or child_expr.rel is expr.rel.inputs[idx]:
                    continue
                clone = copy.copy(expr.rel)
                clone.inputs = list(expr.rel.inputs)
                clone.inputs[idx] = child_expr.rel
                ckey = plan_key(clone)
                if ckey not in seen_keys:
                    seen_keys.add(ckey)
                    bindings.append(clone)
        return bindings

    def _with_physical_children(self, rel: RelNode) -> RelNode:
        """Return a shallow clone of rel with inputs bound to best physical children."""
        clone = copy.copy(rel)
        clone.inputs = list(rel.inputs)
        self._update_rel_children(clone)
        return clone

    def _update_rel_children(self, rel: RelNode) -> None:
        """
        Update a RelNode's inputs to use best physical children from their Groups.
        Like Cascades' GroupExpression child pointer update.
        """
        for i, child in enumerate(rel.inputs):
            child_group = self._find_group_for_rel(child)
            if child_group is not None:
                best_physical = None
                best_cost = Cost.INFINITY
                for child_expr in child_group.expressions:
                    if not child_expr.is_logical and child_expr.total_cost < best_cost:
                        best_cost = child_expr.total_cost
                        best_physical = child_expr.rel

                if best_physical is not None:
                    rel.inputs[i] = best_physical

    def _find_group_for_rel(self, rel: RelNode) -> Group | None:
        """Find the Group containing a RelNode via O(1) Memo index."""
        found = self.memo.lookup_group_by_id(rel)
        if found is not None:
            return found
        child_groups: list[Group] = []
        for c in rel.inputs:
            cg = self._find_group_for_rel(c)
            if cg is None:
                return None
            child_groups.append(cg)
        return self.memo.lookup_group_by_key(rel, child_groups)

    def _find_or_build_group_for_rel(self, rel: RelNode) -> Group:
        """Find an existing Group structurally matching rel, or create a new one."""
        return self._build_memo(rel)

    def _find_best_exp(self) -> RelNode | None:
        """Extract the best plan from the Memo."""
        if self.memo.root_group is None:
            return None

        self.memo.root_group.update_best()
        if self.memo.root_group.best_expr:
            return self.memo.root_group.best_expr.rel
        return None

    def explain(self) -> str:
        """Explain the optimization state."""
        lines = [
            "=" * 60,
            "Cascades Planner State",
            "=" * 60,
            f"Groups: {len(self.memo.groups)} (dedup hits: {self.memo.dedup_hits})",
            f"Total expressions: {self.memo.total_expressions()}",
            f"Total tasks executed: {len(self.trace.task_sequence)}",
            f"Total rule firings: {len(self.trace.rule_firings)}",
            f"Pruning events: {len(self.trace.pruning_events)} "
            f"(lower-bound={self.trace.lower_bound_prunings}, physical={self.trace.physical_prunings})",
            "",
            "Memo Structure:",
            self.memo.explain(1),
            "",
            "Task Sequence:",
        ]

        for i, task_name in enumerate(self.trace.task_sequence, 1):
            lines.append(f"  {i}. {task_name}")

        lines.append("")
        lines.append("Rule Firing Order:")
        for i, (rule, rel) in enumerate(self.trace.rule_firings, 1):
            lines.append(f"  {i}. {rule} on {rel}")

        if self.trace.pruning_events:
            lines.append("")
            lines.append("Pruning Events:")
            for event in self.trace.pruning_events:
                lines.append(f"  {event}")

        return "\n".join(lines)

    def get_best_plan_cost(self) -> Cost:
        """Get the cost of the best plan found."""
        if self.memo.root_group and self.memo.root_group.best_expr:
            return self.memo.root_group.best_expr.total_cost
        return Cost.INFINITY
