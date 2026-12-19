"""Compile generic relational IR into synchronous DBSP delta operators.

This adapter is independent of SQL parsing and query identities. Physical join
choices are executed by different algorithms. Nested TopK retains bag membership;
root ordering is exposed separately from the weighted result bag.
"""

from __future__ import annotations

from decimal import Decimal, localcontext
from functools import cmp_to_key, partial

from ..core import ivm
from ..core.relational import (
    Agg,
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
    call,
    conjuncts,
    eval_expr,
)


def bind(expression, schema, evaluator=eval_expr):
    missing = expression.refs - set(schema)
    if missing:
        raise ValueError("unknown columns: " + ", ".join(sorted(missing)))
    return lambda row: evaluator(expression, dict(zip(schema, row)))


def bind_predicate(expression, schema, evaluator=eval_expr):
    # Double NOT applies the IR's SQL truth conversion to numeric/string values.
    return bind(call("not", call("not", expression)), schema, evaluator)


def equality_keys(join):
    """Extract crossing deterministic expression equalities; retain residuals."""
    keys, residual = [], []
    left_names, right_names = set(join.left.schema), set(join.right.schema)
    for predicate in conjuncts(join.condition):
        if predicate.op == "eq":
            a, b = predicate.args
            if a.refs and b.refs and a.refs <= left_names and b.refs <= right_names:
                keys.append((a, b))
                continue
            if a.refs and b.refs and b.refs <= left_names and a.refs <= right_names:
                keys.append((b, a))
                continue
        residual.append(predicate)
    return keys, residual


class NestedLoopDeltaJoin(ivm.Node):
    """Unindexed inner delta join, scanning complete retained opposite inputs.

    Maintains raw traces, not keyed indexes. Candidate work counts every tested
    pair, including predicates that fail. Both traces are updated only after
    evaluating dL*Rold + Lold*dR + dL*dR.
    """

    def __init__(self, left, right, predicate):
        super().__init__(left, right)
        self.predicate = predicate
        self.left_trace, self.right_trace = {}, {}

    def _pairs(self, left, right, output):
        for a, aw in left.items():
            for b, bw in right.items():
                self.metrics["join_pair_visits"] += 1
                self.metrics["trace_rows_visited"] += 1
                row = a + b
                value = self.predicate(row)
                if value is True:
                    weight = output.get(row, 0) + aw * bw
                    if weight:
                        output[row] = weight
                    else:
                        output.pop(row, None)

    def _evaluate(self, initial=False):
        ld, rd = (parent.delta for parent in self.parents)
        result = {}
        self._pairs(ld, self.right_trace, result)
        self._pairs(self.left_trace, rd, result)
        self._pairs(ld, rd, result)
        for trace, delta in ((self.left_trace, ld), (self.right_trace, rd)):
            for row, weight in delta.items():
                new = trace.get(row, 0) + weight
                if new:
                    trace[row] = new
                else:
                    trace.pop(row, None)
        return result


def aggregate_value(aggregate, members, argument):
    if argument is None:
        return sum(members.values())
    if aggregate.function == "single_value":
        if sum(members.values()) > 1:
            raise ValueError("scalar subquery returned more than one row")
        return argument(next(iter(members))) if members else None
    counts = {}
    for row, weight in members.items():
        value = argument(row)
        if value is not None:
            counts[value] = counts.get(value, 0) + weight
    if aggregate.distinct:
        counts = {value: 1 for value, weight in counts.items() if weight}
    count = sum(counts.values())
    if aggregate.function == "count":
        return count
    if not count:
        return None
    if aggregate.function == "min":
        return min(counts)
    if aggregate.function == "max":
        return max(counts)
    total = sum(value * weight for value, weight in counts.items())
    return total / count if aggregate.function == "avg" else total


def ordering_key(orders, schema, evaluator=eval_expr):
    """A comparator-backed key handles strings, DESC and explicit NULL ordering."""
    evaluators = [(order, bind(order.expression, schema, evaluator)) for order in orders]

    def compare(a, b):
        for order, evaluate in evaluators:
            left, right = evaluate(a), evaluate(b)
            nulls_first = not order.descending if order.nulls_first is None else order.nulls_first
            if left is None or right is None:
                result = 0 if left is right else (-1 if (left is None) == nulls_first else 1)
            else:
                result = (left > right) - (left < right)
                if order.descending:
                    result = -result
            if result:
                return result
        return 0

    return cmp_to_key(compare)


class Executable:
    """A compiled circuit with a separate legal rendering of root SQL order."""

    def __init__(
        self,
        plan,
        catalog,
        evaluator=eval_expr,
        checked_aggregates=False,
        source_types=None,
        incremental_aggregates=False,
        aggregate_algorithms=None,
    ):
        self.evaluator = evaluator
        self.checked_aggregates = checked_aggregates
        self.source_types = source_types
        self.incremental_aggregates = incremental_aggregates
        self.aggregate_algorithms = (
            dict(aggregate_algorithms) if aggregate_algorithms is not None else None
        )
        self.plan = plan
        self.schema = plan.schema
        self.catalog = catalog
        self.sources = {}
        self.cache = {}
        self.physical_nodes = []
        node = self._compile(plan)
        self.circuit = ivm.Circuit({"result": node})
        self.order_key = (
            ordering_key(plan.orders, plan.schema, self.evaluator)
            if isinstance(plan, Sort)
            else None
        )

    def _compile(self, plan):
        binder = partial(bind, evaluator=self.evaluator)
        predicate_binder = partial(bind_predicate, evaluator=self.evaluator)
        if plan in self.cache:
            return self.cache[plan]
        if isinstance(plan, Scan):
            if plan.table not in self.catalog:
                raise ValueError("unknown table: " + plan.table)
            source = self.sources.setdefault(plan.table, ivm.Source(plan.table))
            source_schema = tuple(self.catalog[plan.table])
            if not set(plan.columns) <= set(source_schema):
                raise ValueError("scan references unknown source columns")
            positions = tuple(source_schema.index(column) for column in plan.columns)
            node = ivm.Map(source, lambda row: tuple(row[i] for i in positions))
        elif isinstance(plan, Filter):
            predicate = predicate_binder(plan.predicate, plan.child.schema)
            node = ivm.Filter(self._compile(plan.child), lambda row: predicate(row) is True)
        elif isinstance(plan, Project):
            expressions = tuple(binder(expr, plan.child.schema) for _, expr in plan.items)
            node = ivm.Map(
                self._compile(plan.child), lambda row: tuple(e(row) for e in expressions)
            )
        elif isinstance(plan, Join):
            left, right = self._compile(plan.left), self._compile(plan.right)
            keys, residual = equality_keys(plan)
            algorithm = plan.algorithm
            if algorithm == "logical":
                algorithm = "indexed" if keys else "nested_loop"
            lw, rw = len(plan.left.schema), len(plan.right.schema)

            def project(a, b):
                if plan.kind in {"semi", "anti"}:
                    return a
                return (a if a is not None else (None,) * lw) + (
                    b if b is not None else (None,) * rw
                )

            if algorithm == "nested_loop" and plan.kind == "inner":
                node = NestedLoopDeltaJoin(
                    left,
                    right,
                    predicate_binder(plan.condition, plan.left.schema + plan.right.schema),
                )
            else:
                if __package__:
                    from .join_nodes import PredicateJoin
                else:
                    from join_nodes import PredicateJoin
                if algorithm == "indexed" and not keys:
                    raise ValueError("indexed joins require crossing equality keys")
                left_keys = (
                    tuple(binder(a, plan.left.schema) for a, _ in keys)
                    if algorithm == "indexed"
                    else ()
                )
                right_keys = (
                    tuple(binder(b, plan.right.schema) for _, b in keys)
                    if algorithm == "indexed"
                    else ()
                )
                node = PredicateJoin(
                    left,
                    right,
                    lambda row: tuple(e(row) for e in left_keys),
                    lambda row: tuple(e(row) for e in right_keys),
                    predicate_binder(plan.condition, plan.left.schema + plan.right.schema),
                    plan.kind,
                    project,
                )
            self.physical_nodes.append(
                {
                    "operator": "join",
                    "algorithm": algorithm,
                    "kind": plan.kind,
                    "schema": plan.schema,
                }
            )
        elif isinstance(plan, Aggregate):
            group_expressions = tuple(binder(expr, plan.child.schema) for _, expr in plan.groups)
            arguments = tuple(
                None if agg.argument is None else binder(agg.argument, plan.child.schema)
                for agg in plan.aggregates
            )

            def transform(key, members):
                return {
                    key
                    + tuple(
                        self._aggregate_value(agg, members, argument)
                        for agg, argument in zip(plan.aggregates, arguments)
                    ): 1
                }

            def grouping_key(row):
                return tuple(e(row) for e in group_expressions)

            retractable = self._retractable_algorithm(plan)
            if retractable is not None:
                from .aggregate_nodes import RetractableAggregate

                node = RetractableAggregate(
                    self._compile(plan.child),
                    grouping_key,
                    plan.aggregates,
                    arguments,
                    self._check_aggregate_result,
                    global_group=not plan.groups,
                )
                algorithm = retractable
            else:
                node = ivm.Group(
                    self._compile(plan.child),
                    grouping_key,
                    transform,
                    empty_key=() if not plan.groups else None,
                )
                algorithm = "group_rescan"
            self.physical_nodes.append(
                {"operator": "aggregate", "algorithm": algorithm, "schema": plan.schema}
            )
        elif isinstance(plan, Window):
            if __package__:
                from .window_nodes import window_node
            else:
                from window_nodes import window_node
            node = self._compile(plan.child)
            for window in plan.windows:
                partitions = tuple(binder(e, plan.child.schema) for e in window.partitions)
                argument = binder(window.argument, plan.child.schema) if window.argument else None
                order = (
                    ordering_key(window.orders, plan.child.schema, self.evaluator)
                    if window.orders
                    else None
                )
                aggregate = (
                    Agg(window.function, window.argument, window.alias)
                    if window.function not in {"rank", "dense_rank", "row_number"}
                    else None
                )
                calculate = partial(self._aggregate_value, aggregate) if aggregate else None
                node = window_node(
                    node,
                    lambda row, exprs=partitions: tuple(e(row) for e in exprs),
                    order,
                    window.function,
                    argument,
                    calculate,
                    window.frame,
                )
        elif isinstance(plan, Distinct):
            node = ivm.Distinct(self._compile(plan.child))
        elif isinstance(plan, Union):
            if plan.operation == "union":
                node = ivm.Union(self._compile(plan.left), self._compile(plan.right))
                if not plan.all:
                    node = ivm.Distinct(node)
            else:
                node = ivm.SetOp(
                    self._compile(plan.left),
                    self._compile(plan.right),
                    plan.operation + ("_all" if plan.all else ""),
                )
        elif isinstance(plan, Sort):
            child = self._compile(plan.child)
            if plan.limit is None and not plan.offset:
                node = child
            else:
                key = ordering_key(plan.orders, plan.schema, self.evaluator)

                def select(group_key, members):
                    remaining = plan.limit if plan.limit is not None else sum(members.values())
                    skip, result = plan.offset, {}
                    for row in sorted(members, key=key):
                        weight = members[row]
                        skipped = min(skip, weight)
                        skip -= skipped
                        taken = min(weight - skipped, remaining)
                        if taken:
                            result[row] = taken
                            remaining -= taken
                        if remaining == 0:
                            break
                    return result

                node = ivm.Group(child, lambda row: (), select)
        else:
            raise ValueError("unsupported relation: " + type(plan).__name__)
        self.cache[plan] = node
        return node

    def _retractable_algorithm(self, plan):
        if not self.incremental_aggregates or self.source_types is None:
            return None
        from .aggregate_nodes import classify_retractable_aggregate

        eligible = classify_retractable_aggregate(plan, self.source_types)
        if self.aggregate_algorithms is not None and plan in self.aggregate_algorithms:
            selected = self.aggregate_algorithms[plan]
            if selected == "group_rescan":
                return None
            if selected not in {"retractable_exact", "retractable_extrema"} or selected != eligible:
                raise ValueError("ineligible physical aggregate algorithm: " + repr(selected))
            return selected
        return eligible

    def _aggregate_value(self, aggregate, members, argument):
        if self.checked_aggregates:
            with localcontext() as context:
                context.prec = 100
                value = aggregate_value(aggregate, members, argument)
        else:
            value = aggregate_value(aggregate, members, argument)
        return self._check_aggregate_result(aggregate, value)

    def _check_aggregate_result(self, aggregate, value):
        if self.checked_aggregates and aggregate.function == "avg" and value is not None:
            value = float(value)
        if self.checked_aggregates and value is not None:
            if isinstance(value, Decimal):
                from ..core.typed_values import decimal_value

                value = decimal_value(value, f"DECIMAL(38,{max(0, -value.as_tuple().exponent)})")
            bits = 64 if aggregate.function == "count" else 128
            if isinstance(value, int) and not -(2 ** (bits - 1)) <= value < 2 ** (bits - 1):
                raise OverflowError("DuckDB aggregate integer overflow")
        return value

    @property
    def state(self):
        return self.circuit.sinks["result"].state

    @property
    def metrics(self):
        return self.circuit.metrics

    def step(self, changes):
        unknown = set(changes) - set(self.catalog)
        if unknown:
            raise ValueError("unknown tables: " + ", ".join(sorted(unknown)))
        for name, delta in changes.items():
            if any(
                not isinstance(row, tuple) or len(row) != len(self.catalog[name]) for row in delta
            ):
                raise ValueError("input row does not match source schema: " + name)
        relevant = {name: delta for name, delta in changes.items() if name in self.circuit.sources}
        return self.circuit.step(relevant)["result"]

    def rows(self):
        result = [row for row, count in self.state.items() for _ in range(count)]
        return sorted(result, key=self.order_key) if self.order_key is not None else result


def compile_plan(plan: Rel, catalog) -> Executable:
    """Validate and instantiate a fresh generic relation-to-DBSP execution graph."""
    return Executable(plan, catalog)
