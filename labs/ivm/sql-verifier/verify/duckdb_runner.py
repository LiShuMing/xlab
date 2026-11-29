"""Independent DuckDB full recomputation against actual Cascades/DBSP execution."""

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

import duckdb
import pyarrow as pa

from ..core import relational as r
from ..core.typed_values import arrow_type, json_scalar
from ..duckdb_frontend import make_evaluator, parse, types_of
from ..engine.backend import Executable
from ..frontend.sql_text import normalize_sql
from ..planner.cascades_backend import plan_circuit
from ..planner.optimizer import TableStats
from .workload import Workload, difference, entries

ARROW_TYPES = {"BIGINT": pa.int64(), "VARCHAR": pa.string(), "BOOLEAN": pa.bool_()}


def arrow_table(rows, declarations):
    values = list(rows)
    return pa.Table.from_arrays(
        [
            pa.array([row[i] for row in values], type=arrow_type(kind))
            for i, kind in enumerate(declarations.values())
        ],
        names=list(declarations),
    )


def expand(value):
    return (row for row, count in value.items() for _ in range(count))


def unoptimized(plan):
    node = r.replace_children(plan, tuple(unoptimized(c) for c in r.children(plan)))
    return replace(node, algorithm="nested_loop") if isinstance(node, r.Join) else node


class Verifier:
    def __init__(self, sql, workload, budget=2000):
        self.sql, self.workload = normalize_sql(sql), workload
        self.plan, self.result_types = parse(sql, workload.catalog, workload.types)
        if "__weight" in self.result_types:
            raise ValueError("reserved output name __weight")
        initial = workload.states[0]
        stats = {
            name: TableStats(
                sum(initial[name].values()),
                {
                    column: len({row[i] for row in initial[name] if row[i] is not None})
                    for i, column in enumerate(columns)
                },
            )
            for name, columns in workload.catalog.items()
        }
        planned = plan_circuit(
            self.plan,
            stats,
            budget=budget,
            source_types=workload.types,
            incremental_aggregates=True,
        )
        selected, self.explain = planned.plan, planned.explain
        if types_of(selected, workload.types) != self.result_types:
            raise AssertionError("optimizer changed output types")
        self.executables = {
            name: Executable(
                plan,
                workload.catalog,
                evaluator=make_evaluator(plan, workload.types),
                checked_aggregates=True,
                source_types=workload.types,
                incremental_aggregates=name == "optimized",
                aggregate_algorithms=planned.aggregate_algorithms if name == "optimized" else None,
            )
            for name, plan in [("original", unoptimized(self.plan)), ("optimized", selected)]
        }
        self.connection = duckdb.connect(config={"threads": 1})
        self.previous = Counter()
        self.oracle_types = None
        empty = {table: {} for table in workload.catalog}
        try:
            expected, _, _ = self.oracle(empty)
            for executable in self.executables.values():
                if executable.state != expected:
                    raise AssertionError("empty initialization differs from DuckDB")
            self.previous = expected
        except Exception:
            self.close()
            raise

    def close(self):
        self.connection.close()

    def oracle(self, sources):
        start = time.perf_counter()
        for table, declarations in self.workload.types.items():
            self.connection.register(
                "__vela_arrow_input", arrow_table(expand(sources[table]), declarations)
            )
            # DuckDB 1.1.3 + Arrow 14 decimal predicate pushdown can drop valid rows.
            # Materialize typed inputs before running original SQL, keeping that
            # interoperability defect out of the independent result oracle.
            self.connection.execute(
                f'CREATE OR REPLACE TEMP TABLE "{table}" AS SELECT * FROM __vela_arrow_input'
            )
            self.connection.unregister("__vela_arrow_input")
        load_ms = 1000 * (time.perf_counter() - start)
        description = self.connection.execute("DESCRIBE " + self.sql).fetchall()
        actual_kinds = [kind for _, kind, *_ in description]
        if len(actual_kinds) != len(self.result_types) or any(
            bound != actual
            for bound, actual in zip(self.result_types.values(), actual_kinds)
            if bound != "NULL"
        ):
            raise ValueError(
                "DuckDB output types differ from supported binding: " + repr(actual_kinds)
            )
        self.oracle_types = dict(zip(self.result_types, actual_kinds))
        self.oracle_columns = [name for name, *_ in description]
        start = time.perf_counter()
        rows = self.connection.execute(self.sql).fetchall()
        query_ms = 1000 * (time.perf_counter() - start)
        self.oracle_rows = rows
        return Counter(rows), load_ms, query_ms

    def step(self, sources, changes, epoch):
        expected, load_ms, query_ms = self.oracle(sources)
        expected_delta = difference(expected, self.previous)
        record = {
            "epoch": epoch,
            "verified": True,
            "oracle_rows": list(expand(expected)),
            "oracle_types": self.oracle_types,
            "oracle_columns": self.oracle_columns,
            "executed_sql_sha256": hashlib.sha256(self.sql.encode()).hexdigest(),
            "oracle_load_ms": load_ms,
            "oracle_query_ms": query_ms,
        }
        for name, executable in self.executables.items():
            start = time.perf_counter()
            delta = executable.step(changes)
            elapsed_ms = 1000 * (time.perf_counter() - start)
            if executable.state != expected or delta != expected_delta:
                raise AssertionError(name + ": complete result/signed delta differs from DuckDB")
            if executable.order_key is not None:
                rendered = executable.rows()
                if len(rendered) != len(self.oracle_rows) or any(
                    executable.order_key(a) != executable.order_key(b)
                    for a, b in zip(rendered, self.oracle_rows)
                ):
                    raise AssertionError(name + ": ORDER BY keys differ from DuckDB")
            record[name] = {
                "rows": executable.rows(),
                "delta": entries(delta),
                "metrics": executable.metrics,
                "execution_ms": elapsed_ms,
                "physical_nodes": executable.physical_nodes,
            }
        self.previous = expected
        return record


def run(sql, data, budget=2000):
    workload = Workload(data)
    verifier = Verifier(sql, workload, budget)
    try:
        records = [
            verifier.step(state, delta, i)
            for i, (state, delta) in enumerate(zip(workload.states, workload.deltas))
        ]
        return {
            "status": "verified",
            "environment": {"duckdb": duckdb.__version__, "threads": 1, "pyarrow": pa.__version__},
            "sql_sha256": hashlib.sha256(sql.encode()).hexdigest(),
            "workload_sha256": workload.identity,
            "explain": verifier.explain,
            "epochs": records,
            "limits": "typed DuckDB subset; in-memory state; JSON source",
        }
    finally:
        verifier.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sql", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--budget", type=int, default=2000)
    args = parser.parse_args()
    try:
        result = run(args.sql.read_text(), json.loads(args.input.read_text()), args.budget)
        text = (
            json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False, default=json_scalar)
            + "\n"
        )
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text)
            print(
                json.dumps(
                    {
                        "status": "verified",
                        "output": str(args.output.resolve()),
                        "epochs": len(result["epochs"]),
                    }
                )
            )
        else:
            print(text, end="")
    except (ValueError, TypeError, AssertionError, OSError, OverflowError, duckdb.Error) as error:
        print(json.dumps({"status": "error", "message": str(error)}), file=sys.stderr)
        return 2
    return 0
