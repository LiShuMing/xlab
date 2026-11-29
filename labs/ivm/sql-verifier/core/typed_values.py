"""Exact scalar interchange and compiler-only decimal type binding."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from functools import lru_cache

import duckdb
import pyarrow as pa


def decimal_spec(kind):
    match = re.fullmatch(r"DECIMAL\(([1-9][0-9]?),([0-9]+)\)", kind)
    if not match:
        return None
    precision, scale = map(int, match.groups())
    if not 0 <= scale <= precision <= 38:
        raise ValueError("DECIMAL requires 0 <= scale <= precision <= 38")
    return precision, scale


def arrow_type(kind):
    simple = {
        "BIGINT": pa.int64(),
        "INTEGER": pa.int32(),
        "VARCHAR": pa.string(),
        "BOOLEAN": pa.bool_(),
        "DOUBLE": pa.float64(),
        "DATE": pa.date32(),
        "TIMESTAMP": pa.timestamp("us"),
        "NULL": pa.null(),
    }
    if kind in simple:
        return simple[kind]
    spec = decimal_spec(kind)
    if spec:
        return pa.decimal128(*spec)
    raise ValueError("unsupported declared type: " + kind)


def json_scalar(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError("not a supported JSON SQL scalar: " + type(value).__name__)


def decimal_value(value, kind):
    precision, scale = decimal_spec(kind)
    if not isinstance(value, (str, Decimal, int)) or isinstance(value, bool):
        raise ValueError("DECIMAL requires an exact string, integer or Decimal")
    try:
        with localcontext() as context:
            context.prec = 100
            result = Decimal(value)
            if not result.is_finite():
                raise ValueError("DECIMAL must be finite")
            normalized = result.quantize(Decimal(1).scaleb(-scale))
            if normalized != result:
                raise ValueError("DECIMAL scale loss is unsupported")
            if abs(normalized) >= Decimal(10) ** (precision - scale):
                raise OverflowError("DECIMAL precision overflow")
            return normalized
    except InvalidOperation as error:
        raise ValueError("invalid exact DECIMAL") from error


@lru_cache(maxsize=128)
def arithmetic_type(op, kinds):
    # Bind types only, never evaluate workload rows or reuse oracle results.
    # DuckDB's decimal width promotion includes its 18/38 digit storage policy.
    if op not in {"add", "sub", "mul"}:
        raise ValueError("unsupported decimal arithmetic")
    for kind in kinds:
        if kind != "HUGEINT":
            arrow_type(kind)
    symbol = {"add": "+", "sub": "-", "mul": "*"}[op]
    with duckdb.connect(config={"threads": 1}) as connection:
        connection.execute(f"CREATE TABLE bound_types (a {kinds[0]}, b {kinds[1]})")
        return connection.execute(f"DESCRIBE SELECT a {symbol} b AS v FROM bound_types").fetchone()[
            1
        ]
