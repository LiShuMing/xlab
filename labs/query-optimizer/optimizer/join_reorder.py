"""
DP-style Join Reordering algorithm (System R style).

Enumerates all join orderings for N tables using dynamic programming,
caching optimal sub-trees to avoid redundant computation.
Like Calcite's heuristic join reorder with DP.

Algorithm:
  dp(S) = best plan for table subset S
  For each proper partition (S1, S2) of S where S1 ∪ S2 = S:
    candidate = Join(dp(S1), dp(S2))
    if candidate.cost < best: best = candidate

Complexity: O(3^N) for N tables (much better than O(N!) exhaustive).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from math import isfinite, prod

from optimizer.cost import compute_cost
from optimizer.model import (
    Convention,
    Cost,
    LogicalJoin,
    PhysicalJoin,
    PhysicalTableScan,
    RelNode,
    TableScan,
    TraitSet,
)
from optimizer.predicates import is_equi_join


@dataclass(frozen=True)
class Relation:
    """A scan's base-table identity, cardinality, and optional query alias."""

    table: str
    row_count: float
    alias: str | None = None


@dataclass
class JoinEdge:
    """A join condition between two tables."""

    left_table: str
    right_table: str
    condition: str
    selectivity: float = 0.01


@dataclass
class JoinOrderingResult:
    """Result of join ordering for a table subset."""

    plan: RelNode
    cost: Cost
    tables: frozenset[str]


@dataclass
class JoinReorderTrace:
    """Records the join reorder process for learning."""

    partitions_evaluated: int = 0
    candidates_generated: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    all_plans: list[tuple[str, RelNode, Cost]] = field(default_factory=list)

    def log_plan(self, tables_str: str, plan: RelNode, cost: Cost) -> None:
        self.all_plans.append((tables_str, plan, cost))


class JoinReorderer:
    """
    DP-style join order optimizer.
    Like System R's join ordering algorithm.
    """

    def __init__(self, tables: dict[str, float | Relation], join_edges: list[JoinEdge]):
        """
        Args:
            tables: {relation_name: row_count or Relation metadata}
            join_edges: join conditions between tables
        """
        if not tables:
            raise ValueError("At least one table is required")
        self.relations = {
            name: value if isinstance(value, Relation) else Relation(name, value)
            for name, value in tables.items()
        }
        if any(not isfinite(r.row_count) or r.row_count < 0 for r in self.relations.values()):
            raise ValueError("Row counts must be finite and nonnegative")
        for edge in join_edges:
            if (
                edge.left_table not in tables
                or edge.right_table not in tables
                or edge.left_table == edge.right_table
            ):
                raise ValueError("Join edges must connect distinct known tables")
            if not isfinite(edge.selectivity) or not 0 <= edge.selectivity <= 1:
                raise ValueError("Selectivity must lie in [0, 1]")
        self.tables = {name: relation.row_count for name, relation in self.relations.items()}
        self.join_edges = join_edges
        self.table_names = frozenset(tables.keys())
        self.cache: dict[frozenset[str], JoinOrderingResult] = {}
        self.trace = JoinReorderTrace()

    def optimize(self) -> JoinOrderingResult:
        """Find the optimal join order for all tables."""
        self.cache.clear()
        self.trace = JoinReorderTrace()
        result = self._dp(self.table_names)
        return result

    def _dp(self, subset: frozenset[str]) -> JoinOrderingResult:
        """
        Find the best plan for a subset of tables using DP.
        Like Calcite's findBestJoinOrder().
        """
        # Cache hit
        if subset in self.cache:
            self.trace.cache_hits += 1
            return self.cache[subset]

        self.trace.cache_misses += 1

        # Base case: single table
        if len(subset) == 1:
            table_name = next(iter(subset))
            scan = PhysicalTableScan(
                table=self.relations[table_name].table,
                row_count=self.tables[table_name],
                trait_set=TraitSet(convention=Convention.ENUMERABLE),
            )
            if self.relations[table_name].alias is not None:
                scan.alias = self.relations[table_name].alias
            result = JoinOrderingResult(
                plan=scan,
                cost=compute_cost(scan),
                tables=subset,
            )
            self.cache[subset] = result
            self.trace.log_plan(table_name, scan, result.cost)
            return result

        # DP: enumerate all proper partitions (S1, S2) where S1 ∪ S2 = subset
        best_result: JoinOrderingResult | None = None

        tables_list = sorted(subset)
        # Every unordered bipartition exactly once, then both orientations.
        anchor, rest = tables_list[0], tables_list[1:]
        for size in range(len(rest)):
            for extra in combinations(rest, size):
                s1 = frozenset((anchor, *extra))
                s2 = subset - s1
                self.trace.partitions_evaluated += 1
                left_result, right_result = self._dp(s1), self._dp(s2)
                edges = self._find_join_edges(s1, s2)
                condition = " AND ".join(f"({e.condition})" for e in edges) or "TRUE"
                selectivity = prod(e.selectivity for e in edges)
                for left, right in ((left_result, right_result), (right_result, left_result)):
                    self.trace.candidates_generated += 1
                    join = PhysicalJoin(
                        left.plan,
                        right.plan,
                        condition,
                        "HashJoin"
                        if edges and is_equi_join(condition, left.plan, right.plan)
                        else "NestedLoop",
                        TraitSet(convention=Convention.ENUMERABLE),
                        selectivity,
                    )
                    cost = compute_cost(join)
                    self.trace.log_plan(
                        f"({','.join(sorted(left.tables))}) join ({','.join(sorted(right.tables))})",
                        join,
                        cost,
                    )
                    if best_result is None or cost < best_result.cost:
                        best_result = JoinOrderingResult(join, cost, subset)
        assert best_result is not None
        self.cache[subset] = best_result
        return best_result

    def _find_join_edges(self, s1: frozenset[str], s2: frozenset[str]) -> list[JoinEdge]:
        """Find join conditions that connect tables in S1 with tables in S2."""
        edges = []
        for edge in self.join_edges:
            if (edge.left_table in s1 and edge.right_table in s2) or (
                edge.left_table in s2 and edge.right_table in s1
            ):
                edges.append(edge)
        return edges

    def get_all_table_permutations(self) -> list[list[str]]:
        """Get all valid table orderings (for display purposes)."""
        tables = sorted(self.tables.keys())
        return list(combinations_generator(tables))

    def explain(self) -> str:
        """Explain the join reorder results."""
        lines = [
            "=" * 70,
            f"  Join Reorder Results (DP, {len(self.tables)} tables)",
            "=" * 70,
            f"Tables: {', '.join(sorted(self.tables.keys()))}",
            f"Join edges: {len(self.join_edges)}",
            "",
            f"Partitions evaluated: {self.trace.partitions_evaluated}",
            f"Candidates generated: {self.trace.candidates_generated}",
            f"Cache hits: {self.trace.cache_hits}",
            f"Cache misses: {self.trace.cache_misses}",
            f"Total plans considered: {len(self.trace.all_plans)}",
            "",
            "Top 5 Plans by Cost:",
            "-" * 70,
        ]

        # Sort by cost
        sorted_plans = sorted(
            (
                entry
                for entry in self.trace.all_plans
                if frozenset(_collect_tables(entry[1])) == self.table_names
            ),
            key=lambda x: x[2],
        )

        for i, (tables_str, plan, cost) in enumerate(sorted_plans[:5], 1):
            lines.append(f"  {i}. [{tables_str}]")
            lines.append(f"     Plan: {plan.explain_name()}")
            lines.append(f"     Cost: {cost}")
            lines.append("")

        if sorted_plans:
            lines.append(f"Best Plan: {sorted_plans[0][1].explain_name()}")
            lines.append(f"Best Cost: {sorted_plans[0][2]}")

        return "\n".join(lines)


def combinations_generator(tables: list[str]) -> list[list[str]]:
    """Generate all permutations of tables (for display)."""
    if len(tables) <= 1:
        return [tables[:]]

    result = []
    for i, t in enumerate(tables):
        rest = tables[:i] + tables[i + 1 :]
        for perm in combinations_generator(rest):
            result.append([t] + perm)
    return result


def extract_tables_and_joins(root: RelNode) -> tuple[dict[str, Relation], list[JoinEdge]]:
    """Extract only bare inner joins with provable two-relation predicates.

    Filters/projects/aggregates and ambiguous predicates are rejected rather
    than discarded. Aliased scans retain their relation identity.
    """
    from optimizer.predicates import referenced_tables, relation_names

    tables, edges = {}, []

    def visit(rel):
        if isinstance(rel, TableScan):
            name = getattr(rel, "alias", rel.table).lower()
            if name in tables:
                raise ValueError("Repeated relation requires distinct aliases")
            tables[name] = Relation(rel.table, rel._rc, getattr(rel, "alias", None))
        elif isinstance(rel, LogicalJoin):
            visit(rel.left)
            visit(rel.right)
            if rel.condition.strip().upper() == "TRUE":
                return
            refs = referenced_tables(rel.condition)
            left = refs & relation_names(rel.left) if refs else set()
            right = refs & relation_names(rel.right) if refs else set()
            if not refs or len(refs) != 2 or len(left) != 1 or len(right) != 1:
                raise ValueError(
                    "Join reordering requires a predicate referencing exactly two known relations"
                )
            edges.append(
                JoinEdge(next(iter(left)), next(iter(right)), rel.condition, rel.selectivity)
            )
        else:
            raise ValueError("Join reordering supports only bare table scans and inner joins")

    visit(root)
    return tables, edges


def _collect_tables(rel: RelNode) -> list[str]:
    """Collect all table names from a RelNode subtree."""
    result = []
    if isinstance(rel, (TableScan, PhysicalTableScan)):
        result.append(getattr(rel, "alias", rel.table).lower())
    else:
        for child in rel.inputs:
            result.extend(_collect_tables(child))
    return result
