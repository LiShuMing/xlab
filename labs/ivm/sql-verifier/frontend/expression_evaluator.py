"""Evaluate typed bound expressions independently of the DuckDB oracle.

CASE/COALESCE preserve lazy branches. Numeric coercion uses the compiler's bound
types rather than Python's implicit arithmetic rules.
"""

from collections.abc import Callable, Mapping
from datetime import date, datetime
from decimal import Decimal, localcontext
from functools import partial

from ..core import relational as r
from ..core.sql_values import coerce
from ..core.typed_values import decimal_spec, decimal_value
from .expression_types import SourceTypes, infer, integer, types_of


def evaluate(
    expression: r.Expr,
    values: Mapping[str, object],
    expression_types: Mapping[r.Expr, str] | None = None,
) -> object:
    """Evaluate a bound expression with SQL NULL, laziness and checked numerics.

    Args:
        expression: Immutable bound expression, with no unresolved SQL names.
        values: Row values keyed by bound column identity.
        expression_types: Types inferred from the compiled plan, when required.

    Returns:
        The independent scalar result; SQL NULL is represented by None.

    Raises:
        ValueError: A required bound type or finite division result is unavailable.
        OverflowError: Checked integer or decimal arithmetic exceeds its bounds.
    """
    if expression.op in {"col", "lit"}:
        return r.eval_expr(expression, values)
    kind = expression_types.get(expression) if expression_types else None
    if expression.op == "case":
        condition = evaluate(expression.args[0], values, expression_types)
        value = evaluate(expression.args[1 if condition is True else 2], values, expression_types)
        return coerce(value, kind) if kind else value
    if expression.op == "coalesce":
        left = evaluate(expression.args[0], values, expression_types)
        value = left if left is not None else evaluate(expression.args[1], values, expression_types)
        return coerce(value, kind) if kind else value
    args = tuple(evaluate(arg, values, expression_types) for arg in expression.args)
    if expression.op == "div":
        if any(a is None for a in args):
            return None
        if args[1] == 0:
            raise ValueError("nonfinite division results are unsupported")
        return coerce(float(args[0]) / float(args[1]), "DOUBLE")
    if kind == "DOUBLE" and expression.op in {"add", "sub", "mul", "neg", "abs"}:
        args = tuple(float(a) if a is not None else None for a in args)
    if expression.op in {"eq", "ne", "lt", "le", "gt", "ge", "null_eq"} and any(
        isinstance(a, float) for a in args
    ):
        args = tuple(float(a) if isinstance(a, (int, Decimal)) else a for a in args)
    if expression.op in {"eq", "ne", "lt", "le", "gt", "ge"} and all(a is not None for a in args):
        if any(type(a) is datetime for a in args):
            args = tuple(
                datetime.combine(a, datetime.min.time()) if type(a) is date else a for a in args
            )
    with localcontext() as context:
        context.prec = 100
        result = r.eval_expr(r.call(expression.op, *(r.lit(arg) for arg in args)), {})
    if expression.op in {"add", "sub", "mul", "neg", "abs", "round"} and result is not None:
        kind = expression_types.get(expression) if expression_types else None
        if isinstance(result, Decimal):
            if kind is None or not decimal_spec(kind):
                raise ValueError("decimal arithmetic requires a bound result type")
            result = decimal_value(result, kind)
        else:
            if kind == "DOUBLE":
                return coerce(result, kind)
            integer(result, {"INTEGER": 32, "HUGEINT": 128}.get(kind, 64))
    return result


def make_evaluator(
    plan: r.Rel, source_types: SourceTypes
) -> Callable[[r.Expr, Mapping[str, object]], object]:
    """Capture expression types for one plan without evaluating workload rows."""
    bound = {}

    def visit(node):
        child_types = [visit(child) for child in r.children(node)]
        schema = {k: v for part in child_types for k, v in part.items()}
        expressions = []
        if isinstance(node, r.Join):
            expressions = [node.condition]
        elif isinstance(node, r.Filter):
            expressions = [node.predicate]
        elif isinstance(node, r.Project):
            expressions = [expr for _, expr in node.items]
        elif isinstance(node, r.Aggregate):
            expressions = [expr for _, expr in node.groups] + [
                a.argument for a in node.aggregates if a.argument
            ]

        def record(expr):
            for arg in expr.args:
                record(arg)
            bound[expr] = infer(expr, schema)

        if isinstance(node, r.Window):
            for w in node.windows:
                expressions.extend(w.partitions)
                expressions.extend(o.expression for o in w.orders)
                if w.argument:
                    expressions.append(w.argument)
        for expr in expressions:
            record(expr)
        return types_of(node, source_types)

    visit(plan)
    return partial(evaluate, expression_types=bound)
