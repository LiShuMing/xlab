"""Bind SQL scalar, aggregate and window expressions to named-column IR.

The caller owns query scopes and fresh column identities. This binder owns no
catalog or query recursion and receives the allocator explicitly.
"""

import calendar
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal

import sqlglot
from sqlglot import exp

from ..core import relational as r
from ..core.sql_values import coerce
from .expression_types import integer

_AGGREGATE_FUNCTIONS = {
    exp.Count: "count",
    exp.Sum: "sum",
    exp.Avg: "avg",
    exp.Min: "min",
    exp.Max: "max",
}
_UNARY_OPERATIONS = {
    exp.Not: "not",
    exp.Neg: "neg",
    exp.Abs: "abs",
    exp.Lower: "lower",
    exp.Upper: "upper",
    exp.Length: "length",
}
_BINARY_OPERATIONS = {
    exp.Add: "add",
    exp.Sub: "sub",
    exp.Mul: "mul",
    exp.Div: "div",
    exp.EQ: "eq",
    exp.NEQ: "ne",
    exp.LT: "lt",
    exp.LTE: "le",
    exp.GT: "gt",
    exp.GTE: "ge",
    exp.And: "and",
    exp.Or: "or",
    exp.Like: "like",
    exp.DPipe: "concat",
    exp.NullSafeEQ: "null_eq",
}

ColumnScope = Mapping[str, Mapping[str, str]]
BindExpression = Callable[[exp.Expression], r.Expr]


def _window_frame(spec: exp.WindowSpec | None, ordered: bool) -> str:
    frame = "range" if ordered else "partition"
    if spec:
        args = spec.args
        if (
            str(args.get("start")).upper() != "UNBOUNDED"
            or str(args.get("start_side")).upper() != "PRECEDING"
        ):
            raise ValueError("window frame start requires UNBOUNDED PRECEDING")
        end = str(args.get("end")).upper()
        if end == "UNBOUNDED" and str(args.get("end_side")).upper() == "FOLLOWING":
            frame = "partition"
        elif end == "CURRENT ROW" and str(args.get("kind")).upper() in {
            "ROWS",
            "RANGE",
        }:
            frame = str(args["kind"]).lower()
        else:
            raise ValueError("unsupported window frame end")
        if args.get("exclude"):
            raise ValueError("window EXCLUDE unsupported")
    return frame


def _filtered_aggregate(node: exp.Filter) -> exp.AggFunc:
    """Encode FILTER as a nullable argument, preserving DISTINCT placement."""
    filtered = node.this.copy()
    argument = filtered.this
    if isinstance(argument, exp.Star):
        argument = exp.Literal.number(1)
    if isinstance(argument, exp.Distinct):
        if len(argument.expressions) != 1:
            raise ValueError("multiargument aggregate DISTINCT unsupported")
        filtered.set(
            "this",
            exp.Distinct(
                expressions=[
                    exp.Case(ifs=[exp.If(this=node.expression.this, true=argument.expressions[0])])
                ]
            ),
        )
    else:
        filtered.set("this", exp.Case(ifs=[exp.If(this=node.expression.this, true=argument)]))
    return filtered


def _date_interval(node: exp.Expression, scalar: BindExpression) -> r.Expr:
    left = scalar(node.this)
    if left.op == "cast" and left.args[1].value == "DATE" and left.args[0].op == "lit":
        left = r.lit(coerce(left.args[0].value, "DATE"))
    interval = node.expression
    if (
        left.op != "lit"
        or type(left.value) is not date
        or not isinstance(interval.this, exp.Literal)
    ):
        raise ValueError("only constant DATE interval expressions supported")
    count = int(interval.this.this) * (-1 if isinstance(node, exp.Sub) else 1)
    unit, value = interval.args["unit"].name.upper(), left.value
    if unit == "DAY":
        value += timedelta(days=count)
    elif unit in {"MONTH", "YEAR"}:
        month = value.year * 12 + value.month - 1 + count * (12 if unit == "YEAR" else 1)
        year, month = divmod(month, 12)
        value = value.replace(
            year=year,
            month=month + 1,
            day=min(value.day, calendar.monthrange(year, month + 1)[1]),
        )
    else:
        raise ValueError("unsupported interval unit")
    return r.lit(datetime.combine(value, datetime.min.time()))


class ScalarBinder:
    """Translate expressions using a compilation-local name allocator."""

    def __init__(self, fresh: Callable[[], str]):
        self._fresh = fresh

    def bind(
        self,
        node: exp.Expression,
        scope: ColumnScope,
        group_refs: Mapping[str, str] | None = None,
        aggregates: dict[str, r.Agg] | None = None,
        windows: dict[str, r.WindowSpec] | None = None,
    ) -> r.Expr:
        """Bind a scalar, recording aggregates/windows only where permitted.

        Args:
            node: SQLGlot expression in the current query block.
            scope: Visible SQL aliases mapped to bound column identities.
            group_refs: Grouped SQL expressions mapped to aggregate output names.
            aggregates: Mutable aggregate registry, or None to reject aggregates.
            windows: Mutable window registry, or None to reject windows.

        Returns:
            An immutable expression referencing only bound column identities.

        Raises:
            ValueError: Names are ambiguous or the expression is unsupported here.
            OverflowError: An integer literal exceeds signed 64-bit bounds.
        """

        def scalar(n):
            return self.bind(n, scope, group_refs, aggregates, windows)

        if isinstance(node, exp.Paren):
            return scalar(node.this)
        key = node.sql(dialect="duckdb")
        if group_refs is not None and key in group_refs:
            return r.col(group_refs[key])
        if isinstance(node, exp.Window):
            return self._bind_window(node, key, scalar, windows)
        if isinstance(node, exp.Filter) and isinstance(node.this, exp.AggFunc):
            return scalar(_filtered_aggregate(node))
        if type(node) in _AGGREGATE_FUNCTIONS:
            return self._bind_aggregate(node, key, scope, aggregates)
        if isinstance(node, exp.Column):
            return self._bind_column(node, scope, group_refs)
        if isinstance(node, exp.Null):
            return r.lit(None)
        if isinstance(node, exp.Boolean):
            return r.lit(node.this)
        if isinstance(node, exp.Literal):
            if node.is_string:
                return r.lit(node.this)
            if not node.is_int:
                if "e" in node.this.lower():
                    raise ValueError("floating literals unsupported; use DOUBLE cast")
                return r.lit(Decimal(node.this))
            return r.lit(integer(int(node.this)))
        if isinstance(node, exp.Case):
            value = scalar(node.args["default"]) if node.args.get("default") else r.lit(None)
            base = scalar(node.this) if node.this else None
            for branch in reversed(node.args["ifs"]):
                condition = scalar(branch.this)
                if base is not None:
                    condition = r.call("eq", base, condition)
                value = r.call("case", condition, scalar(branch.args["true"]), value)
            return value
        if isinstance(node, exp.Coalesce):
            values = [scalar(node.this), *(scalar(e) for e in node.expressions)]
            result = values[-1]
            for value in reversed(values[:-1]):
                result = r.call("coalesce", value, result)
            return result
        if isinstance(node, exp.Nullif):
            a, b = scalar(node.this), scalar(node.expression)
            return r.call("case", r.call("eq", a, b), r.lit(None), a)
        if isinstance(node, exp.In):
            if node.args.get("query") or node.args.get("unnest"):
                raise ValueError("IN subquery requires semijoin lowering")
            value = scalar(node.this)
            terms = [r.call("eq", value, scalar(item)) for item in node.expressions]
            while len(terms) > 1:
                terms = [
                    r.call("or", terms[i], terms[i + 1]) if i + 1 < len(terms) else terms[i]
                    for i in range(0, len(terms), 2)
                ]
            return terms[0] if terms else r.lit(False)
        if type(node) is exp.Cast:
            kind = node.to.sql(dialect="duckdb").upper().replace(" ", "")
            if kind == "TEXT":
                kind = "VARCHAR"
            return r.call("cast", scalar(node.this), r.lit(kind))
        if isinstance(node, (exp.Add, exp.Sub)) and isinstance(node.expression, exp.Interval):
            return _date_interval(node, scalar)
        if isinstance(node, exp.Between):
            if any(v for k, v in node.args.items() if k not in {"this", "low", "high"}):
                raise ValueError("unsupported BETWEEN modifier")
            value = scalar(node.this)
            return r.call(
                "and",
                r.call("ge", value, scalar(node.args["low"])),
                r.call("le", value, scalar(node.args["high"])),
            )
        if type(node) in _UNARY_OPERATIONS:
            if (
                isinstance(node, exp.Neg)
                and isinstance(node.this, exp.Literal)
                and node.this.is_int
            ):
                return r.lit(integer(-int(node.this.this)))
            return r.call(_UNARY_OPERATIONS[type(node)], scalar(node.this))
        if isinstance(node, exp.Is) and isinstance(node.expression, exp.Null):
            return r.call("is_null", scalar(node.this))
        if isinstance(node, exp.Substring):
            return r.call(
                "substring",
                scalar(node.this),
                scalar(node.args.get("start") or exp.Literal.number(1)),
                scalar(node.args.get("length") or exp.Literal.number(2**31 - 1)),
            )
        if isinstance(node, exp.Round):
            return r.call(
                "round",
                scalar(node.this),
                scalar(node.args.get("decimals") or exp.Literal.number(0)),
            )
        if isinstance(node, exp.Extract):
            return r.call("extract", r.lit(node.this.name.lower()), scalar(node.expression))
        if type(node) in _BINARY_OPERATIONS:
            return r.call(
                _BINARY_OPERATIONS[type(node)], scalar(node.this), scalar(node.expression)
            )
        raise ValueError("unsupported SQL expression: " + type(node).__name__)

    def _bind_window(self, node, key, scalar, windows):
        if (
            windows is None
            or node.args.get("alias")
            or any(
                v
                for k, v in node.args.items()
                if k not in {"this", "partition_by", "order", "spec", "over"}
            )
        ):
            raise ValueError("unsupported named/modified window")
        if key not in windows:
            function = node.this
            names = {exp.RowNumber: "row_number", **_AGGREGATE_FUNCTIONS}
            function_name = (
                function.name.lower()
                if isinstance(function, exp.Anonymous)
                else names.get(type(function))
            )
            if function_name not in {
                "row_number",
                "rank",
                "dense_rank",
                "sum",
                "avg",
                "count",
                "min",
                "max",
            } or isinstance(function.this, exp.Distinct):
                raise ValueError("unsupported window function")
            argument = (
                None
                if function_name in {"rank", "dense_rank", "row_number"}
                or isinstance(function.this, exp.Star)
                or function.this is None
                else scalar(function.this)
            )
            partitions = tuple(scalar(n) for n in node.args.get("partition_by", []))
            order = node.args.get("order")
            orders = (
                tuple(
                    r.Order(
                        scalar(o.this),
                        bool(o.args.get("desc")),
                        bool(o.args.get("nulls_first")),
                    )
                    for o in order.expressions
                )
                if order
                else ()
            )
            frame = _window_frame(node.args.get("spec"), bool(orders))
            windows[key] = r.WindowSpec(
                function_name, argument, self._fresh() + "_window", partitions, orders, frame
            )
        return r.col(windows[key].alias)

    def _bind_aggregate(self, node, key, scope, aggregates):
        if aggregates is None:
            raise ValueError("aggregate not allowed here")
        if node.args.get("expressions"):
            raise ValueError("multiple aggregate arguments unsupported")
        if key not in aggregates:
            argument, distinct = node.this, isinstance(node.this, exp.Distinct)
            if distinct:
                if len(argument.expressions) != 1:
                    raise ValueError("multiple DISTINCT arguments unsupported")
                argument = argument.expressions[0]
            argument = None if isinstance(argument, exp.Star) else self.bind(argument, scope)
            aggregates[key] = r.Agg(
                _AGGREGATE_FUNCTIONS[type(node)], argument, self._fresh() + "_agg", distinct
            )
        return r.col(aggregates[key].alias)

    def _bind_column(self, node, scope, group_refs):
        if node.db or node.catalog:
            raise ValueError("qualified database columns unsupported")
        if group_refs is not None and not node.table.startswith("__scalar"):
            # Grouped column equivalence must use bound identity, not spelling.
            bound = self.bind(node, scope)
            for text, name in group_refs.items():
                if self.bind(sqlglot.parse_one(text, read="duckdb"), scope) == bound:
                    return r.col(name)
            raise ValueError("selected column must belong to GROUP BY")
        name = node.name.lower()
        aliases = [node.table.lower()] if node.table else [a for a in scope if name in scope[a]]
        if len(aliases) != 1 or aliases[0] not in scope or name not in scope[aliases[0]]:
            raise ValueError("unknown or ambiguous column: " + node.sql())
        return r.col(scope[aliases[0]][name])
