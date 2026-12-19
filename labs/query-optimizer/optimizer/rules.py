"""
Transformation rules shared by both optimizers.

Each rule corresponds to a Calcite RelOptRule.
Rules define a pattern (what RelNode types to match) and a transform
(how to produce equivalent expressions).

Convention handling:
- Logical rules produce Logical nodes (Convention.NONE)
- Physical rules require physical children (same convention)
- Scan conversion rules are the "entry point" to physical plans
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from optimizer.model import (
    Convention,
    LogicalAggregate,
    LogicalFilter,
    LogicalJoin,
    LogicalProject,
    PhysicalAggregate,
    PhysicalFilter,
    PhysicalJoin,
    PhysicalProject,
    PhysicalTableScan,
    RelNode,
    TableScan,
    TraitSet,
)

if TYPE_CHECKING:
    pass


def _has_physical_children(rel: RelNode) -> bool:
    """Check if all children are physical (non-NONE convention)."""
    return all(child.trait_set.convention != Convention.NONE for child in rel.inputs)


@dataclass
class RuleMatch:
    """A successful rule match, like Calcite's VolcanoRuleCall."""

    rule: Rule
    root: RelNode  # The RelNode that matched the root operand
    inputs: list[RelNode]  # Matched child inputs
    bindings: dict[str, Any] = field(default_factory=dict)


class Rule:
    """
    Base class for transformation rules.
    Like Calcite's RelOptRule.
    """

    def __init__(self, name: str, priority: int = 0):
        self.name = name
        self.priority = priority  # Higher = fire first

    def matches(self, rel: RelNode) -> bool:
        """Check if this rule matches the given RelNode."""
        raise NotImplementedError

    def transform(self, match: RuleMatch) -> list[RelNode]:
        """
        Given a successful match, produce new equivalent RelNode(s).
        Like Calcite's RelOptRuleCall.transformTo().
        """
        raise NotImplementedError

    def find_matches(self, rel: RelNode, planner: Any) -> list[RuleMatch]:
        """Find all matches for this rule given a root RelNode."""
        if not self.matches(rel):
            return []
        return self._find_matches_impl(rel, planner)

    def _find_matches_impl(self, rel: RelNode, planner: Any) -> list[RuleMatch]:
        return [RuleMatch(rule=self, root=rel, inputs=[])]


# ──────────────────────────────────────────────
# Concrete Rules
# ──────────────────────────────────────────────


class FilterToHashJoinRule(Rule):
    """
    Filter(LogicalJoin) → PhysicalHashJoin(physical_children).
    Only fires when children are already physical.
    Like Calcite's JoinToHashJoinRule with convention constraints.
    """

    def __init__(self):
        super().__init__("Filter→HashJoin", priority=10)

    def matches(self, rel: RelNode) -> bool:
        if not isinstance(rel, LogicalFilter):
            return False
        if not isinstance(rel.input, LogicalJoin):
            return False
        # Require physical children
        return _has_physical_children(rel.input)

    def transform(self, match: RuleMatch) -> list[RelNode]:
        filter_rel: LogicalFilter = match.root  # type: ignore
        join: LogicalJoin = filter_rel.input

        if "=" in filter_rel.condition:
            hash_join = PhysicalJoin(
                left=join.left,
                right=join.right,
                condition=f"({join.condition}) AND ({filter_rel.condition})",
                impl="HashJoin",
                trait_set=TraitSet(convention=Convention.ENUMERABLE),
                selectivity=join.selectivity * filter_rel.selectivity,
            )
            return [hash_join]
        return []


class FilterToNestedLoopRule(Rule):
    """
    Filter(LogicalJoin) → PhysicalNestedLoop(physical_children).
    """

    def __init__(self):
        super().__init__("Filter→NestedLoop", priority=5)

    def matches(self, rel: RelNode) -> bool:
        if not isinstance(rel, LogicalFilter):
            return False
        if not isinstance(rel.input, LogicalJoin):
            return False
        return _has_physical_children(rel.input)

    def transform(self, match: RuleMatch) -> list[RelNode]:
        filter_rel: LogicalFilter = match.root  # type: ignore
        join: LogicalJoin = filter_rel.input

        nl_join = PhysicalJoin(
            left=join.left,
            right=join.right,
            condition=f"({join.condition}) AND ({filter_rel.condition})",
            impl="NestedLoop",
            trait_set=TraitSet(convention=Convention.ENUMERABLE),
            selectivity=join.selectivity * filter_rel.selectivity,
        )
        return [nl_join]


class LogicalJoinToPhysicalRule(Rule):
    """
    LogicalJoin → HashJoin/NestedLoop (only when children are physical).
    This is the key convention enforcement rule.
    """

    def __init__(self):
        super().__init__("Join→Physical", priority=8)

    def matches(self, rel: RelNode) -> bool:
        if not isinstance(rel, LogicalJoin):
            return False
        # Only fire when children are physical
        return _has_physical_children(rel)

    def transform(self, match: RuleMatch) -> list[RelNode]:
        join: LogicalJoin = match.root  # type: ignore

        hash_join = PhysicalJoin(
            left=join.left,
            right=join.right,
            condition=join.condition,
            impl="HashJoin",
            trait_set=TraitSet(convention=Convention.ENUMERABLE),
            selectivity=join.selectivity,
        )
        nl_join = PhysicalJoin(
            left=join.left,
            right=join.right,
            condition=join.condition,
            impl="NestedLoop",
            trait_set=TraitSet(convention=Convention.ENUMERABLE),
            selectivity=join.selectivity,
        )
        from optimizer.predicates import is_equi_join

        return (
            [hash_join, nl_join]
            if is_equi_join(join.condition, join.left, join.right)
            else [nl_join]
        )


class LogicalScanToPhysicalRule(Rule):
    """
    TableScan(LOGICAL) → PhysicalTableScan(ENUMERABLE).
    This is the "leaf" conversion rule — the starting point for physical plans.
    """

    def __init__(self):
        super().__init__("Scan→PhysicalScan", priority=20)

    def matches(self, rel: RelNode) -> bool:
        return isinstance(rel, TableScan) and rel.trait_set.convention == Convention.NONE

    def transform(self, match: RuleMatch) -> list[RelNode]:
        scan: TableScan = match.root  # type: ignore

        pscan = PhysicalTableScan(
            table=scan.table,
            row_count=scan._rc,
            trait_set=TraitSet(convention=Convention.ENUMERABLE),
        )
        if hasattr(scan, "alias"):
            pscan.alias = scan.alias
        return [pscan]


class LogicalFilterToPhysicalRule(Rule):
    """
    LogicalFilter(physical_input) → PhysicalFilter(physical_input).
    """

    def __init__(self):
        super().__init__("Filter→PhysicalFilter", priority=7)

    def matches(self, rel: RelNode) -> bool:
        if not isinstance(rel, LogicalFilter):
            return False
        # Only fire when input is already physical
        return _has_physical_children(rel)

    def transform(self, match: RuleMatch) -> list[RelNode]:
        filt: LogicalFilter = match.root  # type: ignore

        pfilter = PhysicalFilter(
            input=filt.input,
            condition=filt.condition,
            trait_set=TraitSet(convention=Convention.ENUMERABLE),
            selectivity=filt.selectivity,
        )
        return [pfilter]


class LogicalProjectToPhysicalRule(Rule):
    """
    LogicalProject(physical_input) → PhysicalProject(physical_input).
    """

    def __init__(self):
        super().__init__("Project→PhysicalProject", priority=6)

    def matches(self, rel: RelNode) -> bool:
        if not isinstance(rel, LogicalProject):
            return False
        return _has_physical_children(rel)

    def transform(self, match: RuleMatch) -> list[RelNode]:
        proj: LogicalProject = match.root  # type: ignore

        pproj = PhysicalProject(
            input=proj.input,
            columns=proj.columns,
            trait_set=TraitSet(convention=Convention.ENUMERABLE),
        )
        return [pproj]


class JoinCommuteRule(Rule):
    """
    Join(A, B) → Join(B, A) — inner-join commutativity.
    Applies to any LogicalJoin so both leaf joins and multi-way joins can
    choose the cheaper HashJoin build side.
    """

    def __init__(self):
        super().__init__("JoinCommute", priority=13)

    def matches(self, rel: RelNode) -> bool:
        return isinstance(rel, LogicalJoin) and rel.join_type == "inner"

    def transform(self, match: RuleMatch) -> list[RelNode]:
        join: LogicalJoin = match.root  # type: ignore
        swapped = LogicalJoin(
            left=join.right,
            right=join.left,
            condition=join.condition,
            join_type=join.join_type,
            selectivity=join.selectivity,
        )
        return [swapped]


class JoinAssociateRule(Rule):
    """
    Inner-join associativity with strict predicate/relation-scope guards:
      - Left-to-right: (A ⨝_{c1} B) ⨝_{c2} C → A ⨝_{c1} (B ⨝_{c2} C)
        valid only when c2 references only (B ∪ C) and bridges both B and C,
        and c1 references only (A ∪ B).
      - Right-to-left: A ⨝_{c1} (B ⨝_{c2} C) → (A ⨝_{c1} B) ⨝_{c2} C
        valid only when c1 references only (A ∪ B) and bridges both A and B,
        and c2 references only (B ∪ C).
    """

    def __init__(self):
        super().__init__("JoinAssociate", priority=14)

    def matches(self, rel: RelNode) -> bool:
        if not isinstance(rel, LogicalJoin) or rel.join_type != "inner":
            return False
        return (isinstance(rel.left, LogicalJoin) and rel.left.join_type == "inner") or (
            isinstance(rel.right, LogicalJoin) and rel.right.join_type == "inner"
        )

    def transform(self, match: RuleMatch) -> list[RelNode]:
        from optimizer.predicates import referenced_tables, relation_names

        outer: LogicalJoin = match.root  # type: ignore
        results: list[RelNode] = []

        # Case 1: (A ⨝_{c1} B) ⨝_{c2} C  →  A ⨝_{c1} (B ⨝_{c2} C)
        if isinstance(outer.left, LogicalJoin) and outer.left.join_type == "inner":
            inner = outer.left
            a, b, c = inner.left, inner.right, outer.right
            refs_c1 = referenced_tables(inner.condition)
            refs_c2 = referenced_tables(outer.condition)
            if refs_c1 is not None and refs_c2 is not None:
                ta, tb, tc = relation_names(a), relation_names(b), relation_names(c)
                if (
                    refs_c1
                    and refs_c1 <= (ta | tb)
                    and refs_c2
                    and refs_c2 <= (tb | tc)
                    and (refs_c2 & tb)
                    and (refs_c2 & tc)
                ):
                    new_right = LogicalJoin(
                        left=b,
                        right=c,
                        condition=outer.condition,
                        join_type="inner",
                        selectivity=outer.selectivity,
                    )
                    results.append(
                        LogicalJoin(
                            left=a,
                            right=new_right,
                            condition=inner.condition,
                            join_type="inner",
                            selectivity=inner.selectivity,
                        )
                    )

        # Case 2: A ⨝_{c1} (B ⨝_{c2} C)  →  (A ⨝_{c1} B) ⨝_{c2} C
        if isinstance(outer.right, LogicalJoin) and outer.right.join_type == "inner":
            inner = outer.right
            a, b, c = outer.left, inner.left, inner.right
            refs_c1 = referenced_tables(outer.condition)
            refs_c2 = referenced_tables(inner.condition)
            if refs_c1 is not None and refs_c2 is not None:
                ta, tb, tc = relation_names(a), relation_names(b), relation_names(c)
                if (
                    refs_c1
                    and refs_c1 <= (ta | tb)
                    and (refs_c1 & ta)
                    and (refs_c1 & tb)
                    and refs_c2
                    and refs_c2 <= (tb | tc)
                ):
                    new_left = LogicalJoin(
                        left=a,
                        right=b,
                        condition=outer.condition,
                        join_type="inner",
                        selectivity=outer.selectivity,
                    )
                    results.append(
                        LogicalJoin(
                            left=new_left,
                            right=c,
                            condition=inner.condition,
                            join_type="inner",
                            selectivity=inner.selectivity,
                        )
                    )

        return results


class FilterPushDownRule(Rule):
    """
    Filter(Join(A, B)) → Join(Filter(A), B) — filter pushdown into join children.
    Simplified: only works when filter condition mentions a single table.
    """

    def __init__(self):
        super().__init__("FilterPushDown", priority=15)

    def matches(self, rel: RelNode) -> bool:
        if not isinstance(rel, LogicalFilter):
            return False
        return isinstance(rel.input, LogicalJoin)

    def transform(self, match: RuleMatch) -> list[RelNode]:
        filter_rel: LogicalFilter = match.root  # type: ignore
        join: LogicalJoin = filter_rel.input

        # Unknown/unqualified expressions stay above the join.
        from optimizer.predicates import referenced_tables, relation_names

        refs = referenced_tables(filter_rel.condition)
        if not refs:
            return []
        left_names, right_names = relation_names(join.left), relation_names(join.right)
        if refs <= left_names and refs.isdisjoint(right_names):
            left, right = (
                LogicalFilter(join.left, filter_rel.condition, filter_rel.selectivity),
                join.right,
            )
        elif refs <= right_names and refs.isdisjoint(left_names):
            left, right = (
                join.left,
                LogicalFilter(join.right, filter_rel.condition, filter_rel.selectivity),
            )
        else:
            return []
        return [LogicalJoin(left, right, join.condition, join.join_type, join.selectivity)]


class LogicalAggregateToPhysicalRule(Rule):
    """
    LogicalAggregate(physical_input) → PhysicalAggregate(physical_input).
    """

    def __init__(self):
        super().__init__("Agg→PhysicalAgg", priority=4)

    def matches(self, rel: RelNode) -> bool:
        if not isinstance(rel, LogicalAggregate):
            return False
        return _has_physical_children(rel)

    def transform(self, match: RuleMatch) -> list[RelNode]:
        agg: LogicalAggregate = match.root  # type: ignore

        pagg = PhysicalAggregate(
            input=agg.input,
            group_keys=agg.group_keys,
            agg_funcs=agg.agg_funcs,
            trait_set=TraitSet(convention=Convention.ENUMERABLE),
        )
        return [pagg]


# ──────────────────────────────────────────────
# Default rule set
# ──────────────────────────────────────────────


def default_rules(*, include_associate: bool = False) -> list[Rule]:
    """The default set of transformation rules.

    Set ``include_associate=True`` to enable multi-way join associativity
    reordering alongside commutativity.
    """
    rules: list[Rule] = [
        LogicalScanToPhysicalRule(),
        LogicalJoinToPhysicalRule(),
        LogicalFilterToPhysicalRule(),
        LogicalProjectToPhysicalRule(),
        JoinCommuteRule(),
        FilterPushDownRule(),
        LogicalAggregateToPhysicalRule(),
    ]
    if include_associate:
        rules.append(JoinAssociateRule())
    return rules
