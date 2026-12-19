"""A small synchronous, in-memory incremental relational circuit.

Rows are tuples; a Bag maps rows to signed integer multiplicities. Deltas may
be negative, while materialized node states cannot. This is an operator
prototype, not a SQL parser, transactional database, or durable runtime.

Metrics count logical work, not machine instructions: delta_input_weight sums
absolute multiplicities at every operator input edge (including source input);
trace_rows_visited counts distinct retained rows supplied to join probes or
affected-group evaluation; join_pair_visits counts evaluated row pairs, without
multiplicity expansion; affected_keys counts operator/key recomputations.
Output delta tuple/weight counters include every node, including sources.
validation_rows_visited counts touched output/source rows checked for underflow;
state_rows_updated counts changed materialized rows, without full-state copies.
Generic Group and TopK scan an affected partition in full; global partitions
can therefore require a whole-input scan for a one-row update.
"""

from collections.abc import Callable, Iterable, Mapping
from typing import Any

Bag = dict[tuple, int]
_COUNTERS = (
    "delta_input_weight",
    "trace_rows_visited",
    "join_pair_visits",
    "affected_keys",
    "output_delta_tuples",
    "output_delta_weight",
    "validation_rows_visited",
    "state_rows_updated",
    "aggregate_argument_evaluations",
    "aggregate_value_updates",
)


def _put(target: Bag, row: tuple, weight: int) -> None:
    if not isinstance(row, tuple):
        raise TypeError("rows must be tuples")
    if not isinstance(weight, int) or isinstance(weight, bool):
        raise TypeError("weights must be integers, not bool")
    total = target.get(row, 0) + weight
    if total:
        target[row] = total
    else:
        target.pop(row, None)


def bag(rows: Iterable[tuple] | Mapping[tuple, int]) -> Bag:
    """Count an iterable of rows, or normalize an existing signed bag."""
    result: Bag = {}
    items = rows.items() if isinstance(rows, Mapping) else ((row, 1) for row in rows)
    for row, weight in items:
        _put(result, row, weight)
    return result


def add(*bags: Bag) -> Bag:
    """Add signed weights, keeping negative values and removing zeros."""
    result: Bag = {}
    for value in bags:
        for row, weight in value.items():
            _put(result, row, weight)
    return result


def difference(left: Bag, right: Bag) -> Bag:
    """Return left minus right, including negative result weights."""
    return add(left, {row: -weight for row, weight in right.items()})


def _nonnegative(value: Bag) -> Bag:
    result = bag(value)
    if any(weight < 0 for weight in result.values()):
        raise ValueError("a materialized bag cannot have negative multiplicity")
    return result


def _validate_changes(state: Bag, changes: Bag) -> None:
    for row, weight in changes.items():
        if state.get(row, 0) + weight < 0:
            raise ValueError("a materialized bag cannot have negative multiplicity")


def _apply_changes(state: Bag, changes: Bag) -> None:
    for row, weight in changes.items():
        _put(state, row, weight)


def _key_deltas(value: Bag, key: Callable) -> dict[Any, Bag]:
    groups: dict[Any, Bag] = {}
    for row, weight in value.items():
        _put(groups.setdefault(key(row), {}), row, weight)
    return groups


def _update_index(index: dict[Any, Bag], changes: dict[Any, Bag]) -> None:
    for key, delta in changes.items():
        group = index.setdefault(key, {})
        _apply_changes(group, delta)
        if group:
            continue
        else:
            index.pop(key, None)


def _joinable(key: Any) -> bool:
    # Ordinary SQL equality is UNKNOWN when any component is NULL.
    return key is not None and (not isinstance(key, tuple) or all(_joinable(part) for part in key))


class Node:
    """A materialized DAG node, evaluated once per synchronous source epoch."""

    def __init__(self, *parents: "Node"):
        self.parents = parents
        self.state: Bag = {}
        self.delta: Bag = {}
        self.metrics = dict.fromkeys(_COUNTERS, 0)

    def _evaluate(self, initial: bool = False) -> Bag:
        raise NotImplementedError

    def _run(self, initial: bool = False) -> None:
        self.metrics = dict.fromkeys(_COUNTERS, 0)
        self.metrics["delta_input_weight"] = sum(
            abs(weight) for parent in self.parents for weight in parent.delta.values()
        )
        self.delta = bag(self._evaluate(initial))
        _validate_changes(self.state, self.delta)
        _apply_changes(self.state, self.delta)
        self.metrics["validation_rows_visited"] = len(self.delta)
        self.metrics["state_rows_updated"] = len(self.delta)
        self.metrics["output_delta_tuples"] = len(self.delta)
        self.metrics["output_delta_weight"] = sum(map(abs, self.delta.values()))


class Source(Node):
    """An externally maintained table identified by a unique circuit name."""

    def __init__(self, name: str):
        super().__init__()
        self.name = name

    def _evaluate(self, initial: bool = False) -> Bag:
        return {}


class Map(Node):
    """Apply one tuple projection per changed row, consolidating collisions."""

    def __init__(self, parent: Node, project: Callable):
        super().__init__(parent)
        self.project = project

    def _evaluate(self, initial: bool = False) -> Bag:
        result: Bag = {}
        for row, weight in self.parents[0].delta.items():
            _put(result, self.project(row), weight)
        return result


class Filter(Node):
    """Keep rows whose predicate is true; callbacks implement SQL NULL rules."""

    def __init__(self, parent: Node, predicate: Callable):
        super().__init__(parent)
        self.predicate = predicate

    def _evaluate(self, initial: bool = False) -> Bag:
        return {row: weight for row, weight in self.parents[0].delta.items() if self.predicate(row)}


class Union(Node):
    """SQL UNION ALL: add the signed deltas of all inputs."""

    def _evaluate(self, initial: bool = False) -> Bag:
        return add(*(parent.delta for parent in self.parents))


class Distinct(Node):
    """Emit transitions across the zero/nonzero multiplicity threshold."""

    def __init__(self, parent: Node):
        super().__init__(parent)

    def _evaluate(self, initial: bool = False) -> Bag:
        parent = self.parents[0]
        result: Bag = {}
        for row, delta in parent.delta.items():
            new = parent.state.get(row, 0)
            _put(result, row, int(new > 0) - int(new - delta > 0))
        self.metrics["affected_keys"] = len(parent.delta)
        return result


class SetOp(Node):
    """SQL bag/set operations; NULL values compare equal as group keys."""

    def __init__(self, left: Node, right: Node, kind: str):
        super().__init__(left, right)
        if kind not in {"intersect_all", "except_all", "intersect", "except", "union"}:
            raise ValueError("unsupported set operation: " + kind)
        self.kind = kind

    def _count(self, left: int, right: int) -> int:
        if self.kind == "intersect_all":
            return min(left, right)
        if self.kind == "except_all":
            return max(left - right, 0)
        if self.kind == "intersect":
            return int(left > 0 and right > 0)
        if self.kind == "except":
            return int(left > 0 and right == 0)
        return int(left + right > 0)

    def _evaluate(self, initial: bool = False) -> Bag:
        left, right = self.parents
        touched = left.delta.keys() | right.delta.keys()
        self.metrics["affected_keys"] = len(touched)
        result: Bag = {}
        for row in touched:
            new_left, new_right = left.state.get(row, 0), right.state.get(row, 0)
            old_left = new_left - left.delta.get(row, 0)
            old_right = new_right - right.delta.get(row, 0)
            _put(result, row, self._count(new_left, new_right) - self._count(old_left, old_right))
        return result


class Join(Node):
    """Indexed SQL equijoin with synchronous changes on both input edges.

    Inner join uses dL*Rold + Lold*dR + dL*dR, probing retained key indexes.
    Other join kinds recompute only changed-key outputs before and after index
    updates. Outer joins require an explicit projection to define NULL padding
    even when an entire side has never contained a row. Semi/anti projections
    receive (left, None) and their default projection returns the left tuple.
    """

    def __init__(
        self,
        left: Node,
        right: Node,
        left_key: Callable,
        right_key: Callable,
        kind: str = "inner",
        project: Callable | None = None,
    ):
        super().__init__(left, right)
        if kind not in {"inner", "left", "full", "semi", "anti"}:
            raise ValueError("unsupported join kind: " + kind)
        if kind in {"left", "full"} and project is None:
            raise ValueError("outer joins require a projection defining NULL padding")
        self.left_key, self.right_key = left_key, right_key
        self.kind = kind
        self.project = project or (
            (lambda left, right: left)
            if kind in {"semi", "anti"}
            else (lambda left, right: left + right)
        )
        self.left_index: dict[Any, Bag] = {}
        self.right_index: dict[Any, Bag] = {}

    def _pairs(self, left: Bag, right: Bag, result: Bag) -> None:
        for left_row, left_weight in left.items():
            for right_row, right_weight in right.items():
                self.metrics["join_pair_visits"] += 1
                _put(result, self.project(left_row, right_row), left_weight * right_weight)

    def _partition(self, key: Any, left: Bag, right: Bag) -> Bag:
        self.metrics["trace_rows_visited"] += len(left) + len(right)
        result: Bag = {}
        matched = _joinable(key) and bool(left) and bool(right)
        if self.kind == "semi":
            if matched:
                for row, weight in left.items():
                    _put(result, self.project(row, None), weight)
            return result
        if self.kind == "anti":
            if not matched:
                for row, weight in left.items():
                    _put(result, self.project(row, None), weight)
            return result
        if matched:
            self._pairs(left, right, result)
        else:
            if self.kind in {"left", "full"}:
                for row, weight in left.items():
                    _put(result, self.project(row, None), weight)
            if self.kind == "full":
                for row, weight in right.items():
                    _put(result, self.project(None, row), weight)
        return result

    def _evaluate(self, initial: bool = False) -> Bag:
        left_delta = _key_deltas(self.parents[0].delta, self.left_key)
        right_delta = _key_deltas(self.parents[1].delta, self.right_key)
        touched = left_delta.keys() | right_delta.keys()
        self.metrics["affected_keys"] = len(touched)
        result: Bag = {}
        if self.kind == "inner":
            for key, delta in left_delta.items():
                if _joinable(key):
                    old_right = self.right_index.get(key, {})
                    self.metrics["trace_rows_visited"] += len(old_right)
                    self._pairs(delta, old_right, result)
            for key, delta in right_delta.items():
                if _joinable(key):
                    old_left = self.left_index.get(key, {})
                    self.metrics["trace_rows_visited"] += len(old_left)
                    self._pairs(old_left, delta, result)
            for key in left_delta.keys() & right_delta.keys():
                if _joinable(key):
                    self._pairs(left_delta[key], right_delta[key], result)
            _update_index(self.left_index, left_delta)
            _update_index(self.right_index, right_delta)
        else:
            before = add(
                *(
                    self._partition(
                        key, self.left_index.get(key, {}), self.right_index.get(key, {})
                    )
                    for key in touched
                )
            )
            _update_index(self.left_index, left_delta)
            _update_index(self.right_index, right_delta)
            after = add(
                *(
                    self._partition(
                        key, self.left_index.get(key, {}), self.right_index.get(key, {})
                    )
                    for key in touched
                )
            )
            result = difference(after, before)
        return result


class Group(Node):
    """Recompute transform(key, Bag) only for affected grouping keys.

    The callback receives a copy so accidental mutation cannot corrupt traces.
    empty_key=() retains a global empty group and evaluates it at circuit
    construction, deletion to empty, and subsequent changes to that key.
    """

    def __init__(self, parent: Node, key: Callable, transform: Callable, empty_key: Any = None):
        super().__init__(parent)
        self.key, self.transform, self.empty_key = key, transform, empty_key
        self.groups: dict[Any, Bag] = {}
        self.outputs: dict[Any, Bag] = {}

    def _evaluate(self, initial: bool = False) -> Bag:
        changes = _key_deltas(self.parents[0].delta, self.key)
        touched = set(changes)
        if initial and self.empty_key is not None:
            touched.add(self.empty_key)
        self.metrics["affected_keys"] = len(touched)
        _update_index(self.groups, changes)
        result: Bag = {}
        for key in touched:
            members = self.groups.get(key, {})
            self.metrics["trace_rows_visited"] += len(members)
            output = (
                _nonnegative(self.transform(key, dict(members)))
                if (members or (self.empty_key is not None and key == self.empty_key))
                else {}
            )
            for row, weight in difference(output, self.outputs.get(key, {})).items():
                _put(result, row, weight)
            if output:
                self.outputs[key] = output
            else:
                self.outputs.pop(key, None)
        return result


class TopK(Group):
    """Partitioned ORDER BY/OFFSET/LIMIT counting SQL row multiplicities.

    sort_key is an ordinary ascending Python key. Callers define SQL NULL and
    tie ordering explicitly. Equal keys use stable insertion order; a result
    bag intentionally does not expose the output sequence.
    """

    def __init__(
        self, parent: Node, key: Callable, sort_key: Callable, limit: int, offset: int = 0
    ):
        if any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0
            for value in (limit, offset)
        ):
            raise ValueError("limit and offset must be nonnegative integers")

        def select(group_key: Any, members: Bag) -> Bag:
            result: Bag = {}
            skip, remaining = offset, limit
            for row in sorted(members, key=sort_key):
                weight = members[row]
                skipped = min(skip, weight)
                skip -= skipped
                take = min(weight - skipped, remaining)
                if take:
                    result[row] = take
                    remaining -= take
                if not remaining:
                    break
            return result

        super().__init__(parent, key, select)


class Circuit:
    """Topological synchronous evaluation, with atomic source prevalidation.

    Invalid source deltas fail before any source changes. Expression failures
    during operator evaluation do NOT roll back: discard and rebuild a circuit
    after such an exception. The same Node object is evaluated once even when
    shared by many sinks or both sides of a self-join.
    """

    def __init__(self, sinks: dict[str, Node]):
        self.sinks = dict(sinks)
        self.nodes: list[Node] = []
        self.sources: dict[str, Source] = {}
        visited: set[Node] = set()
        visiting: set[Node] = set()

        def visit(node: Node) -> None:
            if node in visiting:
                raise ValueError("the circuit must be acyclic")
            if node in visited:
                return
            visiting.add(node)
            for parent in node.parents:
                visit(parent)
            visiting.remove(node)
            visited.add(node)
            self.nodes.append(node)
            if isinstance(node, Source):
                if node.name in self.sources and self.sources[node.name] is not node:
                    raise ValueError("duplicate source name: " + node.name)
                self.sources[node.name] = node

        for sink in self.sinks.values():
            visit(sink)
        if any(node.state for node in self.nodes):
            raise ValueError("construct circuits from fresh, unmaterialized nodes")
        for node in self.nodes:
            node._run(initial=True)
        self.metrics = dict.fromkeys(_COUNTERS, 0)

    def step(self, changes: dict[str, Bag]) -> dict[str, Bag]:
        unknown = changes.keys() - self.sources.keys()
        if unknown:
            raise ValueError("unknown sources: " + ", ".join(sorted(unknown)))
        prepared = {name: bag(changes.get(name, {})) for name in self.sources}
        # Validate every table before publishing the first source mutation.
        for name, source in self.sources.items():
            _validate_changes(source.state, prepared[name])
        for node in self.nodes:
            if isinstance(node, Source):
                node.metrics = dict.fromkeys(_COUNTERS, 0)
                node.delta = prepared[node.name]
                _apply_changes(node.state, node.delta)
                node.metrics["delta_input_weight"] = sum(map(abs, node.delta.values()))
                node.metrics["output_delta_tuples"] = len(node.delta)
                node.metrics["output_delta_weight"] = sum(map(abs, node.delta.values()))
                node.metrics["validation_rows_visited"] = len(node.delta)
                node.metrics["state_rows_updated"] = len(node.delta)
            else:
                node._run()
        self.metrics = {key: sum(node.metrics[key] for node in self.nodes) for key in _COUNTERS}
        return {name: dict(node.delta) for name, node in self.sinks.items()}
