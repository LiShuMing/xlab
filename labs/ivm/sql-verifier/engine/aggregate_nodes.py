"""Retractable aggregate state for exact counts/sums and ordered extrema."""

import heapq
from dataclasses import dataclass, field
from decimal import localcontext

from ..core import ivm

_EXACT_SUM_TYPES = frozenset({"INTEGER", "BIGINT", "HUGEINT", "NULL"})
_COMPARABLE_EXTREMA_TYPES = frozenset(
    {
        "INTEGER",
        "BIGINT",
        "HUGEINT",
        "DOUBLE",
        "VARCHAR",
        "BOOLEAN",
        "DATE",
        "TIMESTAMP",
        "NULL",
    }
)


def classify_retractable_aggregate(plan, source_types):
    """Return physical aggregate algorithm name, or None to fall back to rescan.

    Floating SUM/AVG, scalar cardinality checks (single_value) and untyped
    callers stay on group_rescan. Extrema (MIN/MAX) over supported comparable
    types use ExtremaAccumulator inside RetractableAggregate.
    """
    if source_types is None:
        return None
    from ..core.typed_values import decimal_spec
    from ..frontend.expression_types import infer, types_of

    schema = types_of(plan.child, source_types)
    has_extrema = False
    for aggregate in plan.aggregates:
        if aggregate.function == "count":
            continue
        if aggregate.function in {"sum", "avg"}:
            kind = infer(aggregate.argument, schema)
            if kind not in _EXACT_SUM_TYPES and not decimal_spec(kind):
                return None
            continue
        if aggregate.function in {"min", "max"}:
            kind = infer(aggregate.argument, schema)
            if kind not in _COMPARABLE_EXTREMA_TYPES and not decimal_spec(kind):
                return None
            has_extrema = True
            continue
        return None
    return "retractable_extrema" if has_extrema else "retractable_exact"


@dataclass(frozen=True, slots=True)
class _MaxKey:
    """Invert comparison order for max-heap storage over any comparable SQL value."""

    value: object

    def __lt__(self, other: "_MaxKey") -> bool:
        return other.value < self.value


@dataclass
class Accumulator:
    """Maintain non-NULL count and exact sum; DISTINCT keeps value multiplicity."""

    count: int = 0
    total: object = 0
    values: dict = field(default_factory=dict)

    def update(self, aggregate, value, weight):
        if value is None:
            return
        contribution = weight
        if aggregate.distinct:
            old = self.values.get(value, 0)
            new = old + weight
            if new < 0:
                raise ValueError("aggregate DISTINCT value multiplicity underflow")
            contribution = int(new > 0) - int(old > 0)
            if new:
                self.values[value] = new
            else:
                self.values.pop(value, None)
        self.count += contribution
        if aggregate.function != "count":
            self.total += value * contribution

    def result(self, aggregate):
        if aggregate.function == "count":
            return self.count
        if not self.count:
            return None
        return self.total / self.count if aggregate.function == "avg" else self.total


@dataclass
class ExtremaAccumulator:
    """Maintain retractable MIN/MAX with a lazy-deletion heap and 2x compaction."""

    is_max: bool
    counts: dict = field(default_factory=dict)
    heap: list = field(default_factory=list)

    def _entry(self, value):
        return _MaxKey(value) if self.is_max else value

    def _unwrap(self, entry):
        return entry.value if self.is_max else entry

    def update(self, aggregate, value, weight):
        if value is None:
            return
        old = self.counts.get(value, 0)
        new = old + weight
        if new < 0:
            raise ValueError("aggregate extrema value multiplicity underflow")
        if new:
            self.counts[value] = new
            if old == 0:
                heapq.heappush(self.heap, self._entry(value))
        else:
            self.counts.pop(value, None)
            if len(self.heap) > 2 * len(self.counts) + 64:
                self.heap = [self._entry(existing) for existing in self.counts]
                heapq.heapify(self.heap)

    def result(self, aggregate):
        if not self.counts:
            return None
        while self.heap and self._unwrap(self.heap[0]) not in self.counts:
            heapq.heappop(self.heap)
        return self._unwrap(self.heap[0])


def _make_accumulator(aggregate):
    if aggregate.function in {"min", "max"}:
        return ExtremaAccumulator(aggregate.function == "max")
    return Accumulator()


@dataclass
class GroupState:
    rows: int
    values: list[Accumulator | ExtremaAccumulator]
    output: tuple | None = None


class RetractableAggregate(ivm.Node):
    """Apply changed rows without retaining or rescanning a group's input rows.

    Eligibility is checked by the typed backend. Floating sums/averages and
    scalar cardinality checks stay on the reference group-rescan path. Each
    changed distinct tuple evaluates each argument once, independent of group
    size and tuple weight. Numeric checks run on the consolidated epoch result.
    """

    def __init__(self, parent, key, aggregates, arguments, check, global_group=False):
        super().__init__(parent)
        self.key, self.aggregates, self.arguments = key, aggregates, arguments
        self.check, self.global_group = check, global_group
        self.groups = {}

    def _evaluate(self, initial=False):
        changes = ivm._key_deltas(self.parents[0].delta, self.key)
        if initial and self.global_group:
            changes.setdefault((), {})
        self.metrics["affected_keys"] = len(changes)
        output = {}
        with localcontext() as context:
            context.prec = 100
            for key, delta in changes.items():
                group = self.groups.setdefault(
                    key,
                    GroupState(0, [_make_accumulator(agg) for agg in self.aggregates]),
                )
                if group.output is not None:
                    ivm._put(output, group.output, -1)
                for row, weight in delta.items():
                    group.rows += weight
                    for aggregate, argument, value in zip(
                        self.aggregates, self.arguments, group.values
                    ):
                        self.metrics["aggregate_value_updates"] += 1
                        if argument is not None:
                            self.metrics["aggregate_argument_evaluations"] += 1
                        value.update(
                            aggregate, argument(row) if argument is not None else 1, weight
                        )
                if group.rows < 0:
                    raise ValueError("aggregate group multiplicity underflow")
                if group.rows or self.global_group:
                    group.output = key + tuple(
                        self.check(aggregate, value.result(aggregate))
                        for aggregate, value in zip(self.aggregates, group.values)
                    )
                    ivm._put(output, group.output, 1)
                else:
                    del self.groups[key]
        return output
