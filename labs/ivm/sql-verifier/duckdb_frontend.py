"""Compatible entry point for typed DuckDB SQL compilation.

SQL text is parsed here, query/scalar binders produce immutable relational IR,
and expression_types/evaluator provide independent runtime semantics. Historical
imports remain available from this module.
"""

from collections.abc import Mapping, Sequence

import sqlglot
from sqlglot import exp

from .core.relational import Rel
from .frontend.expression_evaluator import evaluate as evaluate
from .frontend.expression_evaluator import make_evaluator as make_evaluator
from .frontend.expression_types import SourceTypes
from .frontend.expression_types import infer as infer
from .frontend.expression_types import integer as integer
from .frontend.expression_types import types_of as types_of
from .frontend.query_binder import Binder as Binder
from .frontend.sql_text import normalize_sql


def parse(
    sql: str, catalog: Mapping[str, Sequence[str]], source_types: SourceTypes
) -> tuple[Rel, dict[str, str]]:
    """Bind one supported DuckDB query to a typed incremental plan.

    Args:
        sql: Original SQL text; lexical compatibility is normalized internally.
        catalog: Source table names and ordered columns.
        source_types: SQL declarations keyed by source table and column.

    Returns:
        An immutable relational plan and its ordered output types.

    Raises:
        ValueError: SQL is malformed, ambiguous, multi-statement or unsupported.
        OverflowError: An integer literal exceeds the supported bounds.
    """
    try:
        statements = [
            s
            for s in sqlglot.parse(normalize_sql(sql), read="duckdb")
            if s is not None and not isinstance(s, exp.Semicolon)
        ]
    except sqlglot.errors.ParseError as error:
        raise ValueError("invalid DuckDB SQL: " + str(error)) from error
    if len(statements) != 1:
        raise ValueError("expected one query; split multiple statements explicitly")
    binder = Binder(catalog, source_types)
    plan = binder.query(statements[0], {})
    return plan, types_of(plan, source_types)
