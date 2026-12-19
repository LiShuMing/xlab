"""Immutable named-column relational IR and a bounded SQL expression model.

Column identity is independent of tuple position. SQL NULL uses None and Boolean
operators use three-valued logic. Numeric operations use Python numeric values;
this prototype has no DECIMAL, overflow, collation or static SQL type contract.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any

_ARITY = {
    "col": 0,
    "lit": 0,
    "add": 2,
    "sub": 2,
    "mul": 2,
    "div": 2,
    "eq": 2,
    "ne": 2,
    "lt": 2,
    "le": 2,
    "gt": 2,
    "ge": 2,
    "and": 2,
    "or": 2,
    "not": 1,
    "neg": 1,
    "is_null": 1,
    "is_not_null": 1,
    "case": 3,
    "coalesce": 2,
    "cast": 2,
    "like": 2,
    "substring": 3,
    "concat": 2,
    "lower": 1,
    "upper": 1,
    "length": 1,
    "abs": 1,
    "extract": 2,
    "null_eq": 2,
    "round": 2,
}


@dataclass(frozen=True)
class Expr:
    """A deterministic supported scalar expression, suitable for memo keys."""

    op: str
    args: tuple["Expr", ...] = ()
    value: object = None

    def __post_init__(self):
        object.__setattr__(self, "args", tuple(self.args))
        if self.op not in _ARITY:
            raise ValueError("unsupported expression operation: " + self.op)
        if len(self.args) != _ARITY[self.op] or not all(isinstance(arg, Expr) for arg in self.args):
            raise ValueError("invalid expression arguments: " + self.op)
        if self.op == "col" and not isinstance(self.value, str):
            raise ValueError("a column reference requires a name")
        if self.op == "lit" and not isinstance(
            self.value, (type(None), bool, int, float, str, Decimal, date, datetime)
        ):
            raise ValueError("unsupported literal type")
        if self.op not in {"col", "lit"} and self.value is not None:
            raise ValueError("only column/literal expressions carry values")

    def _value_identity(self):
        value = self.value
        return type(value), value.as_tuple() if isinstance(value, Decimal) else value

    def __hash__(self):
        return hash((self.op, self.args, self._value_identity()))

    def __eq__(self, other):
        return isinstance(other, Expr) and (self.op, self.args, self._value_identity()) == (
            other.op,
            other.args,
            other._value_identity(),
        )

    @property
    def refs(self) -> frozenset[str]:
        if self.op == "col":
            return frozenset((self.value,))
        return frozenset().union(*(arg.refs for arg in self.args))


def col(name: str) -> Expr:
    return Expr("col", value=name)


def lit(value: object) -> Expr:
    return Expr("lit", value=value)


def call(op: str, *args: Expr) -> Expr:
    return Expr(op, tuple(args))


def _truth(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, str):
        # SQLite-style numeric-prefix Boolean coercion, rather than Python's
        # nonempty-string truthiness (which incorrectly makes "0" true).
        prefix = re.match(r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)", value, re.ASCII)
        return bool(float(prefix.group(1))) if prefix else False
    return bool(value)


def sql_truth(value: Any) -> bool | None:
    """Boolean coercion for WHERE/ON: callers keep only an exact True result."""
    return _truth(value)


def eval_expr(expr: Expr, values: Mapping[str, Any]) -> Any:
    """Evaluate SQL NULL/Boolean semantics; division by zero returns NULL."""
    if expr.op == "col":
        return values[expr.value]
    if expr.op == "lit":
        return expr.value
    if expr.op == "case":
        branch = 1 if eval_expr(expr.args[0], values) is True else 2
        return eval_expr(expr.args[branch], values)
    if expr.op == "coalesce":
        left = eval_expr(expr.args[0], values)
        return left if left is not None else eval_expr(expr.args[1], values)
    args = tuple(eval_expr(arg, values) for arg in expr.args)
    if expr.op in {
        "cast",
        "like",
        "substring",
        "concat",
        "lower",
        "upper",
        "length",
        "abs",
        "extract",
        "null_eq",
        "round",
    }:
        from .sql_values import scalar_value

        return scalar_value(expr.op, args)
    if expr.op == "is_null":
        return args[0] is None
    if expr.op == "is_not_null":
        return args[0] is not None
    if expr.op == "not":
        truth = _truth(args[0])
        return None if truth is None else not truth
    if expr.op in {"and", "or"}:
        left, right = map(_truth, args)
        if expr.op == "and":
            return (
                False
                if left is False or right is False
                else (None if None in (left, right) else True)
            )
        return True if left is True or right is True else (None if None in (left, right) else False)
    if any(value is None for value in args):
        return None
    if expr.op == "neg":
        return -args[0]
    left, right = args
    if expr.op == "div":
        if right == 0:
            return None
        if isinstance(left, int) and isinstance(right, int):
            quotient = abs(left) // abs(right)
            return -quotient if (left < 0) != (right < 0) else quotient
        return left / right
    return {
        "add": lambda: left + right,
        "sub": lambda: left - right,
        "mul": lambda: left * right,
        "eq": lambda: left == right,
        "ne": lambda: left != right,
        "lt": lambda: left < right,
        "le": lambda: left <= right,
        "gt": lambda: left > right,
        "ge": lambda: left >= right,
    }[expr.op]()


def conjuncts(expr: Expr) -> tuple[Expr, ...]:
    """Flatten only AND; OR is an indivisible predicate."""
    return conjuncts(expr.args[0]) + conjuncts(expr.args[1]) if expr.op == "and" else (expr,)


def conjunction(exprs: Iterable[Expr]) -> Expr:
    result = lit(True)
    for expr in exprs:
        if expr == lit(True):
            continue
        result = expr if result == lit(True) else call("and", result, expr)
    return result


def substitute(expr: Expr, replacements: Mapping[str, Expr]) -> Expr:
    """Capture-free substitution: column identities are globally named."""
    if expr.op == "col":
        return replacements.get(expr.value, expr)
    return replace(expr, args=tuple(substitute(arg, replacements) for arg in expr.args))


def _schema(names: Iterable[str]) -> tuple[str, ...]:
    result = tuple(names)
    if any(not isinstance(name, str) or not name for name in result):
        raise ValueError("column identities must be nonempty strings")
    if len(result) != len(set(result)):
        raise ValueError("duplicate or ambiguous column identities")
    return result


def _check(expr: Expr, schema: tuple[str, ...]) -> None:
    unknown = expr.refs - set(schema)
    if unknown:
        raise ValueError("unknown columns: " + ", ".join(sorted(unknown)))


class Rel:
    """Marker base class for immutable relational alternatives."""


@dataclass(frozen=True)
class Agg:
    function: str
    argument: Expr | None
    alias: str
    distinct: bool = False

    def __post_init__(self):
        if self.function not in {"count", "sum", "avg", "min", "max", "single_value"}:
            raise ValueError("unsupported aggregate: " + self.function)
        if self.argument is None and (self.function != "count" or self.distinct):
            raise ValueError("only COUNT(*) accepts an absent argument")


@dataclass(frozen=True)
class Order:
    expression: Expr
    descending: bool = False
    nulls_first: bool | None = None


@dataclass(frozen=True)
class Scan(Rel):
    table: str
    columns: tuple[str, ...]
    alias: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "columns", tuple(self.columns))
        _schema(self.schema)

    @property
    def schema(self) -> tuple[str, ...]:
        return tuple((self.alias or self.table) + "." + name for name in self.columns)


@dataclass(frozen=True)
class Filter(Rel):
    child: Rel
    predicate: Expr

    def __post_init__(self):
        _check(self.predicate, self.child.schema)

    @property
    def schema(self):
        return self.child.schema


@dataclass(frozen=True)
class Project(Rel):
    child: Rel
    items: tuple[tuple[str, Expr], ...]

    def __post_init__(self):
        object.__setattr__(self, "items", tuple(tuple(item) for item in self.items))
        _schema(self.schema)
        for _, expr in self.items:
            _check(expr, self.child.schema)

    @property
    def schema(self):
        return tuple(name for name, _ in self.items)


@dataclass(frozen=True)
class Join(Rel):
    left: Rel
    right: Rel
    condition: Expr
    kind: str = "inner"
    algorithm: str = "logical"

    def __post_init__(self):
        if self.kind not in {"inner", "left", "full", "semi", "anti"}:
            raise ValueError("unsupported join kind: " + self.kind)
        if self.algorithm not in {"logical", "indexed", "nested_loop"}:
            raise ValueError("unsupported join algorithm: " + self.algorithm)
        combined = _schema(self.left.schema + self.right.schema)
        _check(self.condition, combined)

    @property
    def schema(self):
        return (
            self.left.schema
            if self.kind in {"semi", "anti"}
            else self.left.schema + self.right.schema
        )


@dataclass(frozen=True)
class Aggregate(Rel):
    child: Rel
    groups: tuple[tuple[str, Expr], ...]
    aggregates: tuple[Agg, ...]

    def __post_init__(self):
        object.__setattr__(self, "groups", tuple(tuple(group) for group in self.groups))
        object.__setattr__(self, "aggregates", tuple(self.aggregates))
        _schema(self.schema)
        for _, expr in self.groups:
            _check(expr, self.child.schema)
        for agg in self.aggregates:
            if agg.argument is not None:
                _check(agg.argument, self.child.schema)

    @property
    def schema(self):
        return tuple(name for name, _ in self.groups) + tuple(agg.alias for agg in self.aggregates)


@dataclass(frozen=True)
class Distinct(Rel):
    child: Rel

    @property
    def schema(self):
        return self.child.schema


@dataclass(frozen=True)
class Union(Rel):
    left: Rel
    right: Rel
    all: bool = True
    operation: str = "union"

    def __post_init__(self):
        if self.operation not in {"union", "intersect", "except"}:
            raise ValueError("unsupported set operation")
        if len(self.left.schema) != len(self.right.schema):
            raise ValueError("UNION inputs require equal column counts")

    @property
    def schema(self):
        return self.left.schema


@dataclass(frozen=True)
class Sort(Rel):
    child: Rel
    orders: tuple[Order, ...]
    limit: int | None = None
    offset: int = 0

    def __post_init__(self):
        object.__setattr__(self, "orders", tuple(self.orders))
        for value in (self.offset,) if self.limit is None else (self.offset, self.limit):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError("OFFSET/LIMIT require nonnegative integers")
        for order in self.orders:
            _check(order.expression, self.child.schema)

    @property
    def schema(self):
        return self.child.schema


@dataclass(frozen=True)
class WindowSpec:
    function: str
    argument: Expr | None
    alias: str
    partitions: tuple[Expr, ...] = ()
    orders: tuple[Order, ...] = ()
    frame: str = "partition"


@dataclass(frozen=True)
class Window(Rel):
    child: Rel
    windows: tuple[WindowSpec, ...]

    def __post_init__(self):
        _schema(self.schema)
        for window in self.windows:
            if window.function not in {
                "row_number",
                "rank",
                "dense_rank",
                "sum",
                "avg",
                "count",
                "min",
                "max",
            } or window.frame not in {"partition", "rows", "range"}:
                raise ValueError("unsupported window function/frame")
            for expr in (
                *window.partitions,
                *(o.expression for o in window.orders),
                *((window.argument,) if window.argument else ()),
            ):
                _check(expr, self.child.schema)

    @property
    def schema(self):
        return self.child.schema + tuple(w.alias for w in self.windows)


def children(rel: Rel) -> tuple[Rel, ...]:
    if isinstance(rel, Scan):
        return ()
    if isinstance(rel, (Join, Union)):
        return rel.left, rel.right
    if isinstance(rel, (Filter, Project, Aggregate, Distinct, Sort, Window)):
        return (rel.child,)
    raise TypeError("unsupported relation: " + type(rel).__name__)


def replace_children(rel: Rel, newchildren: tuple[Rel, ...]) -> Rel:
    if len(newchildren) != len(children(rel)):
        raise ValueError("wrong child count")
    if isinstance(rel, Scan):
        return rel
    if isinstance(rel, (Join, Union)):
        return replace(rel, left=newchildren[0], right=newchildren[1])
    return replace(rel, child=newchildren[0])
