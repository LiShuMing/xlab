"""Bounded source sampling and observable workload coverage, not SQL execution."""

from collections import Counter
from threading import Timer

import duckdb
import sqlglot
from sqlglot import exp

from ..frontend.sql_text import normalize_sql


def joined_sample(connection, sql, schema, limit, timeout_seconds=5):
    """Retain qualifying physical source rows for a flat inner-join SELECT.

    Selection SQL is only a data-preparation aid. The verifier always executes
    the original SQL. Row identities prevent join fanout from inventing source
    duplicates, while distinct physical duplicates remain distinct input rows.
    Complex shapes, empty matches and interrupted selection use a labelled prefix.
    The input connection must be dedicated to this sampling invocation.
    """
    if limit < 1 or timeout_seconds <= 0:
        raise ValueError("sample limit and timeout must be positive")
    statement = sqlglot.parse_one(normalize_sql(sql), read="duckdb")
    reason = _unsupported_shape(statement, schema)
    if reason:
        return _prefix(connection, schema, limit), {"kind": "generator_prefix", "reason": reason}
    sources = [statement.args["from"].this] + [j.this for j in statement.args.get("joins", [])]
    selection = statement.copy()
    selection.set(
        "expressions",
        [exp.column("rowid", t.alias_or_name).as_(f"__row_{i}") for i, t in enumerate(sources)],
    )
    for field in ("group", "having", "order", "limit", "offset", "distinct"):
        selection.set(field, None)
    selection = selection.limit(limit)
    timer = Timer(timeout_seconds, connection.interrupt)
    timer.daemon = True
    timer.start()
    try:
        identities = connection.execute(selection.sql(dialect="duckdb")).fetchall()
    except duckdb.Error as error:
        reason = f"selection {type(error).__name__}"
        identities = []
    finally:
        timer.cancel()
        timer.join()
    if not identities:
        return _prefix(connection, schema, limit), {
            "kind": "generator_prefix",
            "reason": reason or "no qualifying joined rows at supplied generator scale",
        }
    selected = {table: set() for table in schema}
    for record in identities:
        for source, rowid in zip(sources, record):
            selected[source.name.lower()].add(rowid)
    result = {}
    for table, rowids in selected.items():
        columns = ",".join(_quote(c) for c in schema[table])
        result[table] = [
            list(row)
            for row in connection.execute(
                f"SELECT {columns} FROM {_quote(table)} "
                "WHERE rowid IN (SELECT unnest(?)) ORDER BY rowid",
                [sorted(rowids)],
            ).fetchall()
        ]
    return result, {"kind": "generator_joined", "selected_join_tuples": len(identities)}


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def _prefix(connection, schema, limit):
    return {
        table: [
            list(row)
            for row in connection.execute(
                f"SELECT {','.join(_quote(c) for c in columns)} FROM {_quote(table)} LIMIT ?",
                [limit],
            ).fetchall()
        ]
        for table, columns in schema.items()
    }


def _unsupported_shape(statement, schema):
    if not isinstance(statement, exp.Select) or statement.args.get("with"):
        return "set operations/CTEs require a different sampling strategy"
    from_clause = statement.args.get("from")
    if not from_clause or from_clause.expressions:
        return "sampling requires one FROM source"
    joins = statement.args.get("joins", [])
    if any(j.side or j.kind.upper() not in {"", "INNER", "CROSS"} for j in joins):
        return "outer/semi/anti joins require a different sampling strategy"
    sources = [from_clause.this] + [j.this for j in joins]
    if any(not isinstance(t, exp.Table) or t.name.lower() not in schema for t in sources):
        return "derived or unknown source"
    if any(isinstance(n, (exp.Subquery, exp.Exists)) for n in statement.walk()):
        return "subqueries require a different sampling strategy"
    if any("rowid" in columns for columns in schema.values()):
        return "source shadows physical rowid"
    return None


def coverage_metrics(records, empty_epoch=6):
    """Separate returned rows, nonempty-input effects and maintenance changes.

    Compare bags against the lifecycle's actual all-empty input epoch: a scalar
    COUNT=0/SUM=NULL row must not alone count as evidence of effective coverage.
    Differences still do not prove every SQL branch or predicate was exercised.
    """
    empty = next(record for record in records if record["epoch"] == empty_epoch)
    baseline = Counter(tuple(row) for row in empty["oracle_rows"])
    changed = [record["epoch"] for record in records[1:] if record["optimized"]["delta"]]
    return {
        "has_nonempty_result": any(record["oracle_rows"] for record in records),
        "differs_from_empty_input": any(
            Counter(tuple(row) for row in record["oracle_rows"]) != baseline for record in records
        ),
        "empty_input_output_rows": len(empty["oracle_rows"]),
        "has_output_changes": bool(changed),
        "changed_maintenance_epochs": changed,
    }
