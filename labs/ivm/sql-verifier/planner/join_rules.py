"""Bounded inner-join reordering rule for the DBSP Cascades planner.

Maximal inner-join regions are reordered using connected subset DP for small
components (up to max_dp_tables) and deterministic connected greedy merging for
larger components. Outer, semi, anti, aggregate, window, union, sort and
projection nodes act as strict semantic barriers.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from optimizer.model import Convention
from optimizer.rules import Rule

from ..core import relational as r
from ..engine.backend import equality_keys
from .cost_model import DBSPCostEstimator


def _logical_view(node: r.Rel) -> r.Rel:
    rebuilt = r.replace_children(node, tuple(_logical_view(child) for child in r.children(node)))
    return replace(rebuilt, algorithm="logical") if isinstance(rebuilt, r.Join) else rebuilt


def extract_inner_region(node: r.Rel) -> tuple[list[r.Rel], list[r.Expr]]:
    """Flatten a maximal inner-join subtree into leaves and conjunctive predicates.

    A Filter directly wrapping an inner Join is absorbed into the same inner
    region because inner join and filter both keep only exact SQL True rows.
    """
    if isinstance(node, r.Join) and node.kind == "inner":
        left_leaves, left_preds = extract_inner_region(node.left)
        right_leaves, right_preds = extract_inner_region(node.right)
        own = [expr for expr in r.conjuncts(node.condition) if expr != r.lit(True)]
        return left_leaves + right_leaves, left_preds + right_preds + own
    if isinstance(node, r.Filter) and isinstance(node.child, r.Join) and node.child.kind == "inner":
        leaves, preds = extract_inner_region(node.child)
        own = [expr for expr in r.conjuncts(node.predicate) if expr != r.lit(True)]
        return leaves, preds + own
    return [node], []


def _split_predicates(
    leaves: list[r.Rel], predicates: list[r.Expr]
) -> tuple[list[r.Rel], list[tuple[r.Expr, int]], list[r.Expr]]:
    leaf_schemas = [frozenset(leaf.schema) for leaf in leaves]
    all_columns = frozenset().union(*leaf_schemas)
    single: list[list[r.Expr]] = [[] for _ in leaves]
    cross: list[tuple[r.Expr, int]] = []
    constants: list[r.Expr] = []

    for predicate in predicates:
        refs = predicate.refs
        if not refs:
            constants.append(predicate)
            continue
        if not refs <= all_columns:
            raise ValueError("join reorder encountered unknown predicate columns")
        mask = 0
        for index, cols in enumerate(leaf_schemas):
            if refs & cols:
                mask |= 1 << index
        if mask & (mask - 1) == 0:
            leaf_index = mask.bit_length() - 1
            single[leaf_index].append(predicate)
        else:
            cross.append((predicate, mask))

    pushed_leaves = [
        r.Filter(leaf, r.conjunction(preds)) if preds else leaf
        for leaf, preds in zip(leaves, single)
    ]
    return pushed_leaves, cross, constants


def _connected_components(count: int, cross: list[tuple[r.Expr, int]]) -> list[list[int]]:
    parent = list(range(count))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for _, mask in cross:
        first = (mask & -mask).bit_length() - 1
        rem = mask ^ (1 << first)
        while rem:
            low = rem & -rem
            union(first, low.bit_length() - 1)
            rem ^= low

    groups: dict[int, list[int]] = {}
    for index in range(count):
        groups.setdefault(find(index), []).append(index)
    return list(groups.values())


def _best_physical_join(
    left: r.Rel,
    right: r.Rel,
    predicates: list[r.Expr],
    estimator: DBSPCostEstimator,
) -> tuple[r.Join, float]:
    condition = r.conjunction(predicates)
    base = r.Join(left, right, condition, kind="inner", algorithm="logical")
    algorithms = ["indexed", "nested_loop"] if equality_keys(base)[0] else ["nested_loop"]
    best_join: r.Join | None = None
    best_score = float("inf")
    for algorithm in algorithms:
        candidate = replace(base, algorithm=algorithm)
        score = estimator.estimate_plan(candidate).cost.score
        if score < best_score:
            best_score = score
            best_join = candidate
    assert best_join is not None
    return best_join, best_score


def _crossing_predicates(
    subset: int,
    left_mask: int,
    right_mask: int,
    cross: list[tuple[r.Expr, int]],
) -> list[r.Expr]:
    return [
        expr
        for expr, pmask in cross
        if (pmask & subset) == pmask and (pmask & left_mask) and (pmask & right_mask)
    ]


def _dp_component(
    indices: list[int],
    leaves: list[r.Rel],
    cross: list[tuple[r.Expr, int]],
    estimator: DBSPCostEstimator,
) -> r.Rel:
    k = len(indices)
    if k == 1:
        return leaves[indices[0]]

    # Remap component leaf indices to dense bits 0..k-1.
    index_to_bit = {leaf_idx: 1 << bit for bit, leaf_idx in enumerate(indices)}
    local_cross: list[tuple[r.Expr, int]] = []
    comp_global_mask = 0
    for leaf_idx in indices:
        comp_global_mask |= 1 << leaf_idx
    for expr, global_mask in cross:
        if (global_mask & comp_global_mask) == global_mask:
            local_mask = 0
            rem = global_mask
            while rem:
                low = rem & -rem
                local_mask |= index_to_bit[low.bit_length() - 1]
                rem ^= low
            local_cross.append((expr, local_mask))

    dp: dict[int, tuple[r.Rel, float]] = {}
    for bit, leaf_idx in enumerate(indices):
        leaf = leaves[leaf_idx]
        dp[1 << bit] = (leaf, estimator.estimate_plan(leaf).cost.score)

    full_mask = (1 << k) - 1
    by_size: list[list[int]] = [[] for _ in range(k + 1)]
    for mask in range(1, full_mask + 1):
        by_size[mask.bit_count()].append(mask)

    for size in range(2, k + 1):
        for subset in by_size[size]:
            # Enumerate each proper unordered bipartition (s1, s2) once using the lowest set bit.
            anchor = subset & -subset
            rest = subset ^ anchor
            best: tuple[r.Rel, float] | None = None
            sub = rest
            while True:
                s1 = anchor | sub
                s2 = subset ^ s1
                if s2 and s1 in dp and s2 in dp:
                    crossing = _crossing_predicates(subset, s1, s2, local_cross)
                    if crossing:
                        for left_m, right_m in ((s1, s2), (s2, s1)):
                            join, score = _best_physical_join(
                                dp[left_m][0], dp[right_m][0], crossing, estimator
                            )
                            if best is None or score < best[1]:
                                best = (join, score)
                if sub == 0:
                    break
                sub = (sub - 1) & rest
            if best is not None:
                dp[subset] = best

    if full_mask not in dp:
        # Fallback for hyperedge-only components that cannot decompose pairwise.
        return _greedy_component(indices, leaves, cross, estimator)
    return dp[full_mask][0]


def _greedy_component(
    indices: list[int],
    leaves: list[r.Rel],
    cross: list[tuple[r.Expr, int]],
    estimator: DBSPCostEstimator,
) -> r.Rel:
    items: list[tuple[int, r.Rel]] = [(1 << idx, leaves[idx]) for idx in indices]
    while len(items) > 1:
        best_choice: tuple[float, int, int, int, r.Rel] | None = None
        for connected_only in (True, False):
            for i in range(len(items)):
                mask_i, rel_i = items[i]
                for j in range(i + 1, len(items)):
                    mask_j, rel_j = items[j]
                    combined = mask_i | mask_j
                    crossing = _crossing_predicates(combined, mask_i, mask_j, cross)
                    if connected_only and not crossing:
                        continue
                    for left_rel, right_rel in ((rel_i, rel_j), (rel_j, rel_i)):
                        join, score = _best_physical_join(left_rel, right_rel, crossing, estimator)
                        if best_choice is None or score < best_choice[0]:
                            best_choice = (score, i, j, combined, join)
            if best_choice is not None:
                break
        assert best_choice is not None
        _, i, j, combined, join = best_choice
        items.pop(j)
        items.pop(i)
        items.append((combined, join))
    return items[0][1]


def reorder_inner_region(
    leaves: list[r.Rel],
    predicates: list[r.Expr],
    schema: tuple[str, ...],
    estimator: DBSPCostEstimator,
    max_dp_tables: int = 7,
) -> r.Rel:
    """Return a cost-guided logical join tree preserving schema and all predicates."""
    if len(leaves) < 2:
        raise ValueError("join reordering requires at least two leaves")
    pushed_leaves, cross, constants = _split_predicates(leaves, predicates)
    components = _connected_components(len(pushed_leaves), cross)

    component_plans: list[r.Rel] = []
    for comp in components:
        if len(comp) <= max_dp_tables:
            plan = _dp_component(comp, pushed_leaves, cross, estimator)
        else:
            plan = _greedy_component(comp, pushed_leaves, cross, estimator)
        component_plans.append(plan)

    # Order disconnected components by ascending estimated cardinality.
    component_plans.sort(key=lambda rel: (estimator.estimate_plan(rel).rows, rel.schema))
    current = component_plans[0]
    for nxt in component_plans[1:]:
        current, _ = _best_physical_join(current, nxt, [], estimator)

    logical = _logical_view(current)
    if constants:
        logical = r.Filter(logical, r.conjunction(constants))
    if logical.schema != schema:
        logical = r.Project(logical, tuple((name, r.col(name)) for name in schema))
    return logical


class JoinReorderRule(Rule):
    """Cascades exploration rule reordering maximal inner-join regions once each."""

    def __init__(
        self,
        wrap: Callable[[r.Rel], object],
        estimator: DBSPCostEstimator,
        budget: int,
        max_dp_tables: int = 7,
    ):
        super().__init__("DBSP bounded inner join reorder")
        self.wrap = wrap
        self.estimator = estimator
        self.remaining = budget
        self.max_dp_tables = max_dp_tables
        self.seen_regions: set[tuple[frozenset[r.Rel], frozenset[r.Expr], tuple[str, ...]]] = set()
        self.generated = 0

    def matches(self, rel) -> bool:
        return (
            self.remaining > 0
            and rel.trait_set.convention == Convention.NONE
            and isinstance(rel.template, r.Join)
            and rel.template.kind == "inner"
        )

    def _mark_subtree_regions(self, node: r.Rel) -> None:
        if isinstance(node, r.Join) and node.kind == "inner":
            leaves, predicates = extract_inner_region(node)
            if len(leaves) >= 2:
                pushed, cross, constants = _split_predicates(leaves, predicates)
                self.seen_regions.add(
                    (
                        frozenset(pushed),
                        frozenset(expr for expr, _ in cross) | frozenset(constants),
                        node.schema,
                    )
                )
        for child in r.children(node):
            self._mark_subtree_regions(child)

    def transform(self, match) -> list:
        if self.remaining <= 0:
            return []
        logical = match.root.logical_lower()
        leaves, predicates = extract_inner_region(logical)
        if len(leaves) < 2:
            return []
        pushed_leaves, cross, constants = _split_predicates(leaves, predicates)
        region_key = (
            frozenset(pushed_leaves),
            frozenset(expr for expr, _ in cross) | frozenset(constants),
            logical.schema,
        )
        if region_key in self.seen_regions:
            return []
        self.seen_regions.add(region_key)

        candidate = reorder_inner_region(
            leaves,
            predicates,
            logical.schema,
            self.estimator,
            max_dp_tables=self.max_dp_tables,
        )
        if candidate == logical:
            return []
        self._mark_subtree_regions(candidate)
        self.remaining -= 1
        self.generated += 1
        return [self.wrap(candidate)]
