"""Type rules for bound DBSP expressions and relational plans.

This layer consumes relational IR only. It never resolves SQL names or evaluates
workload rows; DuckDB is used by sql_values solely to bind empty-column types.
"""

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal

from ..core import relational as r
from ..core.sql_values import bound_type
from ..core.typed_values import arithmetic_type, decimal_spec

SourceTypes = Mapping[str, Mapping[str, str]]


def integer(value: int, bits: int = 64) -> int:
    """Check a signed SQL integer without accepting Python booleans."""
    if type(value) is not int or not -(2 ** (bits - 1)) <= value < 2 ** (bits - 1):
        raise OverflowError(f"signed {bits}-bit integer overflow")
    return value


def infer(expression: r.Expr, schema: Mapping[str, str]) -> str:
    """Infer a bound expression's SQL type, rejecting unsupported coercions."""
    if expression.op == "col":
        return schema[expression.value]
    if expression.op == "lit":
        value = expression.value
        if value is None:
            return "NULL"
        if type(value) is bool:
            return "BOOLEAN"
        if type(value) is int:
            integer(value)
            return "INTEGER" if -(2**31) <= value < 2**31 else "BIGINT"
        if isinstance(value, Decimal):
            digits = value.as_tuple()
            scale = max(0, -digits.exponent)
            return f"DECIMAL({max(len(digits.digits), scale + 1)},{scale})"
        if type(value) is datetime:
            return "TIMESTAMP"
        if type(value) is date:
            return "DATE"
        if type(value) is str:
            return "VARCHAR"
        raise ValueError("unsupported literal type")
    types = [infer(arg, schema) for arg in expression.args]
    nonnull = set(types) - {"NULL"}
    if expression.op == "cast":
        kind = expression.args[1].value
        if kind not in {
            "VARCHAR",
            "BOOLEAN",
            "DATE",
            "TIMESTAMP",
            "INTEGER",
            "BIGINT",
            "DOUBLE",
            "HUGEINT",
            "NULL",
        } and not decimal_spec(kind):
            raise ValueError("unsupported CAST target")
        if kind == "BOOLEAN" and types[0] not in {"BOOLEAN", "NULL"}:
            raise ValueError("BOOLEAN cast requires boolean input")
        return kind
    if expression.op in {"case", "coalesce"}:
        kinds = tuple(types[1:] if expression.op == "case" else types)
        if expression.op == "case" and types[0] not in {"BOOLEAN", "NULL"}:
            raise ValueError("CASE WHEN requires BOOLEAN")
        return bound_type("coalesce(a0,a1)", kinds)
    if expression.op in {"like", "concat", "lower", "upper", "length", "substring"}:
        expected = types[:1] if expression.op == "substring" else types
        if set(expected) - {"VARCHAR", "NULL"}:
            raise ValueError("string operation requires VARCHAR")
        if expression.op == "substring" and set(types[1:]) - {"INTEGER", "BIGINT", "NULL"}:
            raise ValueError("SUBSTRING requires integer positions")
        return (
            "BOOLEAN"
            if expression.op == "like"
            else "BIGINT"
            if expression.op == "length"
            else "VARCHAR"
        )
    if expression.op == "round":
        if expression.args[1].op != "lit" or type(expression.args[1].value) is not int:
            raise ValueError("ROUND precision must be a constant integer")
        digits = expression.args[1].value
        if not -38 <= digits <= 38:
            raise ValueError("ROUND precision is outside supported range")
        return bound_type(f"round(a0,{digits})", (types[0],))
    if expression.op == "extract":
        if types[1] not in {"DATE", "TIMESTAMP", "NULL"} or expression.args[0].value not in {
            "year",
            "month",
            "day",
        }:
            raise ValueError("unsupported EXTRACT field/type")
        return "BIGINT"
    if expression.op in {"is_null", "is_not_null"}:
        return "BOOLEAN"
    if expression.op in {"not", "and", "or"}:
        if nonnull - {"BOOLEAN"}:
            raise ValueError("predicates require BOOLEAN; implicit conversion is unsupported")
        return "BOOLEAN"

    def numeric(kind):
        return kind in {"INTEGER", "BIGINT", "HUGEINT", "DOUBLE"} or decimal_spec(kind) is not None

    if expression.op in {"eq", "ne", "lt", "le", "gt", "ge", "null_eq"}:
        if (
            len(nonnull) > 1
            and not all(numeric(k) for k in nonnull)
            and not nonnull <= {"DATE", "TIMESTAMP"}
        ):
            raise ValueError("comparison requires matching types")
        return "BOOLEAN"
    if expression.op in {"neg", "abs"} and all(numeric(k) for k in nonnull):
        return types[0]
    if expression.op == "div" and all(numeric(k) for k in nonnull):
        return "DOUBLE"
    if expression.op in {"add", "sub", "mul"} and all(numeric(k) for k in nonnull):
        if "DOUBLE" in nonnull:
            return "DOUBLE"
        if any(decimal_spec(k) for k in nonnull):
            return arithmetic_type(expression.op, tuple(types))
        return "HUGEINT" if "HUGEINT" in nonnull else "BIGINT" if "BIGINT" in nonnull else "INTEGER"
    raise ValueError("unsupported arithmetic/type combination: " + expression.op)


def types_of(plan: r.Rel, source_types: SourceTypes) -> dict[str, str]:
    """Return ordered output types while checking predicates and aggregates."""
    if isinstance(plan, r.Scan):
        return {
            f"{plan.alias or plan.table}.{name}": kind
            for name, kind in source_types[plan.table].items()
        }
    schemas = [types_of(child, source_types) for child in r.children(plan)]
    if isinstance(plan, r.Join):
        combined = {**schemas[0], **schemas[1]}
        if infer(plan.condition, combined) not in {"BOOLEAN", "NULL"}:
            raise ValueError("JOIN predicate requires BOOLEAN")
        return {name: combined[name] for name in plan.schema}
    if isinstance(plan, r.Union):
        if list(schemas[0].values()) != list(schemas[1].values()):
            raise ValueError("UNION input types differ; use explicit CAST")
        return schemas[0]
    source = schemas[0]
    if isinstance(plan, r.Filter):
        if infer(plan.predicate, source) not in {"BOOLEAN", "NULL"}:
            raise ValueError("WHERE predicate requires BOOLEAN")
        return source
    if isinstance(plan, (r.Sort, r.Distinct)):
        return source
    if isinstance(plan, r.Window):
        result = dict(source)
        for w in plan.windows:
            if w.function in {"rank", "dense_rank", "row_number"}:
                result[w.alias] = "BIGINT"
            else:
                result[w.alias] = types_of(
                    r.Aggregate(plan.child, (), (r.Agg(w.function, w.argument, w.alias),)),
                    source_types,
                )[w.alias]
        return result
    if isinstance(plan, r.Project):
        return {name: infer(expr, source) for name, expr in plan.items}
    if isinstance(plan, r.Aggregate):
        result = {name: infer(expr, source) for name, expr in plan.groups}
        for agg in plan.aggregates:
            kind = infer(agg.argument, source) if agg.argument else None
            if (
                agg.function in {"sum", "avg"}
                and kind not in {"BIGINT", "INTEGER", "HUGEINT", "DOUBLE", "NULL"}
                and not decimal_spec(kind)
            ):
                raise ValueError("numeric aggregate requires numeric input")
            if agg.function == "count":
                result[agg.alias] = "BIGINT"
            elif agg.function == "avg":
                result[agg.alias] = "DOUBLE"
            elif agg.function in {"min", "max", "single_value"}:
                result[agg.alias] = kind
            else:
                result[agg.alias] = (
                    f"DECIMAL(38,{decimal_spec(kind)[1]})"
                    if kind and decimal_spec(kind)
                    else "DOUBLE"
                    if kind == "DOUBLE"
                    else "HUGEINT"
                )
        return result
    raise ValueError("unsupported relation type")
