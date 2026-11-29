"""Independent scalar SQL semantics used by the typed incremental evaluator."""

import math
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from functools import lru_cache

import duckdb
import pyarrow as pa
import pyarrow.compute as pc

from .typed_values import arrow_type, decimal_spec, decimal_value


@lru_cache(maxsize=512)
def bound_type(expression, kinds):
    """Bind a compiler-owned expression over empty columns, never workload data."""
    for kind in kinds:
        if kind != "HUGEINT":
            arrow_type(kind)
    columns = ",".join(f"a{i} {'INTEGER' if k == 'NULL' else k}" for i, k in enumerate(kinds))
    # NULL columns must remain untyped SQL NULL in the expression.
    for i, kind in reversed(list(enumerate(kinds))):
        if kind == "NULL":
            expression = re.sub(rf"\ba{i}\b", "NULL", expression)
    with duckdb.connect(config={"threads": 1}) as connection:
        connection.execute(f"CREATE TABLE bound_types ({columns})")
        return connection.execute(f"DESCRIBE SELECT {expression} FROM bound_types").fetchone()[1]


def coerce(value, kind):
    if value is None:
        return None
    if decimal_spec(kind):
        with localcontext() as context:
            context.prec = 100
            value = Decimal(value).quantize(
                Decimal(1).scaleb(-decimal_spec(kind)[1]), rounding=ROUND_HALF_UP
            )
        return decimal_value(value, kind)
    if kind in {"INTEGER", "BIGINT", "HUGEINT"}:
        if isinstance(value, float):
            value = int(round(value))
        elif isinstance(value, Decimal):
            value = int(value.to_integral_value(rounding=ROUND_HALF_UP))
        elif isinstance(value, str):
            value = int(value.strip())
        else:
            value = int(value)
        bits = {"INTEGER": 32, "BIGINT": 64, "HUGEINT": 128}[kind]
        if not -(2 ** (bits - 1)) <= value < 2 ** (bits - 1):
            raise OverflowError("SQL integer cast overflow")
        return value
    if kind == "DOUBLE":
        value = float(value)
        if not math.isfinite(value):
            raise ValueError("nonfinite DOUBLE results are unsupported")
        return value
    if kind == "DATE":
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, str):
            pieces = value.split("-")
            if len(pieces) != 3:
                raise ValueError("DATE requires year-month-day")
            return date(*map(int, pieces))
        if type(value) is not date:
            raise ValueError("unsupported DATE cast")
        return value
    if kind == "TIMESTAMP":
        if type(value) is date:
            return datetime.combine(value, datetime.min.time())
        return datetime.fromisoformat(value) if isinstance(value, str) else value
    if kind == "VARCHAR":
        if isinstance(value, bool):
            return str(value).lower()
        return str(value)
    if kind == "BOOLEAN" and isinstance(value, bool):
        return value
    if kind == "NULL":
        return None
    raise ValueError("unsupported scalar cast to " + kind)


@lru_cache(maxsize=4096)
def unicode_case(value, upper):
    # Arrow and DuckDB use simple Unicode case mappings, unlike Python's
    # expansion/context-sensitive mappings (e.g. sharp S and final sigma).
    if value.isascii():
        return value.upper() if upper else value.lower()
    function = pc.utf8_upper if upper else pc.utf8_lower
    return function(pa.scalar(value)).as_py()


def scalar_value(op, args):
    if op == "case":
        return args[1] if args[0] is True else args[2]
    if op == "coalesce":
        return args[0] if args[0] is not None else args[1]
    if op == "cast":
        return coerce(args[0], args[1])
    if op == "null_eq":
        return args[0] == args[1]
    if any(a is None for a in args):
        return None
    if op == "like":
        pattern = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in args[1])
        return re.fullmatch(pattern, args[0], flags=re.DOTALL) is not None
    if op == "substring":
        value, start, length = args
        if type(start) is not int or type(length) is not int:
            raise ValueError("SUBSTRING positions must be integers")
        position = start - 1 if start >= 0 else len(value) + start
        lo, hi = (position, position + length) if length >= 0 else (position + length, position)
        return value[max(0, lo) : max(0, hi)]
    if op == "concat":
        return args[0] + args[1]
    if op == "lower":
        return unicode_case(args[0], False)
    if op == "upper":
        return unicode_case(args[0], True)
    if op == "length":
        return len(args[0])
    if op == "round":
        value, digits = args
        with localcontext() as context:
            context.prec = 100
            rounded = Decimal(str(value)).quantize(
                Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP
            )
        return (
            float(rounded)
            if isinstance(value, float)
            else int(rounded)
            if isinstance(value, int)
            else rounded
        )
    if op == "abs":
        return abs(args[0])
    if op == "extract":
        part, value = args
        if part.lower() not in {"year", "month", "day"}:
            raise ValueError("unsupported EXTRACT field")
        return getattr(value, part.lower())
    raise ValueError("unsupported SQL scalar operation: " + op)
