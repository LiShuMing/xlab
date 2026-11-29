"""Explicit external TPC SQL audit and small-data Iceberg/DuckDB validation.

SQL assets are read only; local copies and reports go under the chosen output.
Witness data and key-bounded generator samples are labelled separately. Neither
is a standard TPC performance or refresh certification.
"""

import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp

from ..cli import verify
from ..core.typed_values import json_scalar
from ..duckdb_frontend import parse
from ..frontend.sql_text import normalize_sql
from .tpc_sampling import coverage_metrics, joined_sample
from .tpc_witnesses import CORRELATED, correlated_change, correlated_rows

SELECTED = {
    **CORRELATED,
    "tpch_q3": "benchmark_case/tpch/query/q03_shipping_priority.sql",
    "tpch_q5": "benchmark_case/tpch/query/q05_local_supplier_volume.sql",
    "tpch_q10": "benchmark_case/tpch/query/q10_returned_item.sql",
    "tpch_q6": "benchmark_case/tpch/query/q06_forecast_revenue_change.sql",
    "tpcds_q3": "benchmark_case/tpcds_1g/query/query3.sql",
    "tpcds_q42": "benchmark_case/tpcds_1g/query/query42.sql",
    "tpcds_q52": "benchmark_case/tpcds_1g/query/query52.sql",
    "tpcds_q55": "benchmark_case/tpcds_1g/query/query55.sql",
    "tpcds_q96": "benchmark_case/tpcds_1g/query/query96.sql",
}
SCHEMAS = {
    "customer": {
        "c_custkey": "BIGINT",
        "c_mktsegment": "VARCHAR",
        "c_nationkey": "BIGINT",
        "c_name": "VARCHAR",
        "c_acctbal": "DECIMAL(15,2)",
        "c_phone": "VARCHAR",
        "c_address": "VARCHAR",
        "c_comment": "VARCHAR",
    },
    "orders": {
        "o_orderkey": "BIGINT",
        "o_custkey": "BIGINT",
        "o_orderdate": "DATE",
        "o_shippriority": "BIGINT",
    },
    "lineitem": {
        "l_orderkey": "BIGINT",
        "l_extendedprice": "DECIMAL(15,2)",
        "l_discount": "DECIMAL(15,2)",
        "l_shipdate": "DATE",
        "l_quantity": "DECIMAL(15,2)",
    },
    "date_dim": {"d_date_sk": "BIGINT", "d_year": "BIGINT", "d_moy": "BIGINT"},
    "item": {
        "i_item_sk": "BIGINT",
        "i_brand_id": "BIGINT",
        "i_brand": "VARCHAR",
        "i_manufact_id": "BIGINT",
        "i_manager_id": "BIGINT",
        "i_category_id": "BIGINT",
        "i_category": "VARCHAR",
    },
    "store_sales": {
        "ss_sold_date_sk": "BIGINT",
        "ss_item_sk": "BIGINT",
        "ss_ext_sales_price": "DECIMAL(7,2)",
        "ss_sold_time_sk": "BIGINT",
        "ss_hdemo_sk": "BIGINT",
        "ss_store_sk": "BIGINT",
    },
    "household_demographics": {"hd_demo_sk": "BIGINT", "hd_dep_count": "BIGINT"},
    "time_dim": {"t_time_sk": "BIGINT", "t_hour": "BIGINT", "t_minute": "BIGINT"},
    "store": {"s_store_sk": "BIGINT", "s_store_name": "VARCHAR"},
}

SCHEMAS["customer"].update(
    c_nationkey="BIGINT",
    c_name="VARCHAR",
    c_acctbal="DECIMAL(15,2)",
    c_phone="VARCHAR",
    c_address="VARCHAR",
    c_comment="VARCHAR",
)
SCHEMAS["lineitem"].update(l_suppkey="BIGINT", l_returnflag="VARCHAR")
SCHEMAS.update(
    supplier={"s_suppkey": "BIGINT", "s_nationkey": "BIGINT"},
    nation={"n_nationkey": "BIGINT", "n_name": "VARCHAR", "n_regionkey": "BIGINT"},
    region={"r_regionkey": "BIGINT", "r_name": "VARCHAR"},
)

SCHEMAS["lineitem"].update(l_partkey="BIGINT")
SCHEMAS["supplier"].update(
    s_acctbal="DECIMAL(15,2)",
    s_name="VARCHAR",
    s_address="VARCHAR",
    s_phone="VARCHAR",
    s_comment="VARCHAR",
)
SCHEMAS.update(
    part={
        "p_partkey": "BIGINT",
        "p_size": "BIGINT",
        "p_type": "VARCHAR",
        "p_mfgr": "VARCHAR",
        "p_name": "VARCHAR",
        "p_brand": "VARCHAR",
        "p_container": "VARCHAR",
    },
    partsupp={
        "ps_partkey": "BIGINT",
        "ps_suppkey": "BIGINT",
        "ps_supplycost": "DECIMAL(15,2)",
        "ps_availqty": "BIGINT",
    },
)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, default=json_scalar, allow_nan=False) + "\n")


def read_sql(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path.stat().st_size > 1024 * 1024:
        raise ValueError("SQL asset is outside root or exceeds 1 MiB")
    raw = path.read_bytes()
    return raw.decode("utf-8"), hashlib.sha256(raw).hexdigest()


def inventory(root, schemas):
    records = []
    files = []
    for number in range(1, 23):
        matches = sorted((root / "benchmark_case/tpch/query").glob(f"q{number:02d}_*.sql"))
        if len(matches) != 1:
            raise ValueError(f"expected one TPCH Q{number} file")
        files.append(("tpch", number, str(matches[0].relative_to(root))))
    files.extend(("tpcds", n, f"benchmark_case/tpcds_1g/query/query{n}.sql") for n in range(1, 100))
    for suite, number, relative in files:
        sql, identity = read_sql(root, relative)
        record = {"suite": suite, "query": number, "file": relative, "sql_sha256": identity}
        try:
            parse(sql, {t: list(c) for t, c in schemas[suite].items()}, schemas[suite])
            record.update(status="compiles", reason=None)
        except (
            ValueError,
            TypeError,
            OverflowError,
            duckdb.Error,
            sqlglot.errors.SqlglotError,
        ) as error:
            record.update(status="unsupported", reason=str(error).splitlines()[0])
        records.append(record)
    return records


def compact_schema(sql):
    # Keep exactly the referenced source columns, with fixed benchmark types.
    statement = sqlglot.parse_one(sql, read="duckdb")
    tables = {
        table.alias_or_name.lower(): table.name.lower() for table in statement.find_all(exp.Table)
    }
    required = {name: set() for name in tables.values()}
    for column in statement.find_all(exp.Column):
        name = column.name.lower()
        options = (
            [tables[column.table.lower()]]
            if column.table
            else [t for t in required if name in SCHEMAS[t]]
        )
        # Output aliases in ORDER BY aren't source columns.
        if not options:
            continue
        if len(options) != 1 or name not in SCHEMAS[options[0]]:
            raise ValueError("unknown or ambiguous fixture column: " + column.sql())
        required[options[0]].add(name)
    return {t: {c: k for c, k in SCHEMAS[t].items() if c in required[t]} for t in required}


def witnesses(query, schema, seed):
    if query in CORRELATED:
        return correlated_rows(query, schema, seed)
    rows = {t: [] for t in schema}

    def add(table, **fields):
        if table in rows:
            rows[table].append([fields.get(c) for c in schema[table]])

    if query.startswith("tpch"):
        for n in range(1, 126):
            add(
                "customer",
                c_custkey=n,
                c_mktsegment="BUILDING",
                c_nationkey=n,
                c_name=f"Customer {n}",
                c_acctbal="100.00",
                c_phone="13-000-0000",
                c_address="Address",
                c_comment="Comment",
            )
            add("supplier", s_suppkey=n, s_nationkey=n)
            add("nation", n_nationkey=n, n_name=f"Nation {n}", n_regionkey=n)
            add("region", r_regionkey=n, r_name="ASIA")
            add(
                "orders",
                o_orderkey=n,
                o_custkey=n,
                o_orderdate="1993-11-15" if query == "tpch_q10" else "1994-02-01",
                o_shippriority=n % 3,
            )
            add(
                "lineitem",
                l_orderkey=n,
                l_extendedprice=f"{n * n + seed}.01",
                l_discount="0.06",
                l_shipdate="1995-03-16" if query == "tpch_q3" else "1994-02-01",
                l_quantity="12.00",
                l_suppkey=n,
                l_returnflag="R",
            )
    elif query == "tpcds_q96":
        add("household_demographics", hd_demo_sk=1, hd_dep_count=6)
        add("time_dim", t_time_sk=1, t_hour=16, t_minute=45)
        add("store", s_store_sk=1, s_store_name="ese")
        for _ in range(125):
            add("store_sales", ss_sold_time_sk=1, ss_hdemo_sk=1, ss_store_sk=1)
    else:
        year = {"tpcds_q3": 2000, "tpcds_q42": 2001, "tpcds_q52": 1998, "tpcds_q55": 2001}[query]
        add("date_dim", d_date_sk=1, d_year=year, d_moy=11)
        for n in range(1, 126):
            add(
                "item",
                i_item_sk=n,
                i_brand_id=n,
                i_brand=f"Brand {n:03d}",
                i_manufact_id=989,
                i_manager_id=89 if query == "tpcds_q55" else 1,
                i_category_id=n,
                i_category=f"Category {n:03d}",
            )
            add(
                "store_sales",
                ss_sold_date_sk=1,
                ss_item_sk=n,
                ss_ext_sales_price=f"{n * n + seed}.01",
            )
    return rows


def epochs(initial, schema, seed, count, query=None):
    if count < 12:
        raise ValueError("at least 12 maintenance epochs are required")
    rng = random.Random(seed)
    state = {t: list(rows) for t, rows in initial.items()}
    result = []

    def changes_for(values, weight):
        return {
            t: [{"row": row, "weight": weight} for row in rows]
            for t, rows in values.items()
            if rows
        }

    for index in range(count):
        changes = {}
        if index == 1:
            changes = changes_for({t: rows[:1] for t, rows in state.items()}, 1)
        elif index == 2:
            changes = changes_for({t: rows[:1] for t, rows in state.items()}, -1)
        elif index == 3 and query in CORRELATED:
            changes = correlated_change(query, state, schema)
        elif index == 3:
            fact = (
                "lineitem"
                if "lineitem" in state
                else "store_sales"
                if "store_sales" in state
                else next(iter(state))
            )
            if state[fact]:
                row = list(state[fact][0])
                column = next(
                    (
                        i
                        for i, c in enumerate(schema[fact])
                        if c in {"l_extendedprice", "ss_ext_sales_price"}
                    ),
                    None,
                )
                if column is not None:
                    row[column] = "99999.00"
                else:
                    row[0] = None
                changes[fact] = [{"row": state[fact][0], "weight": -1}, {"row": row, "weight": 1}]
        elif index == 4:
            fact = (
                "lineitem"
                if "lineitem" in state
                else "store_sales"
                if "store_sales" in state
                else next(iter(state))
            )
            if state[fact]:
                changes[fact] = [{"row": [None] * len(schema[fact]), "weight": 1}]
        elif index == 5:
            changes = changes_for(state, -1)
        elif index == 7:
            changes = changes_for(initial, 1)
        elif index >= 9:
            table = rng.choice(list(state))
            if state[table]:
                row = rng.choice(state[table])
                changes[table] = [{"row": row, "weight": -1 if rng.random() < 0.45 else 1}]
        for table, updates in changes.items():
            for update in updates:
                if update["weight"] > 0:
                    state[table].append(update["row"])
                else:
                    state[table].remove(update["row"])
        result.append(changes)
    return result


def sampled_rows(connection, query, sql, schema, limit):
    def fetch(table, condition="TRUE", params=()):
        columns = ",".join(f'"{c}"' for c in schema[table])
        return [
            list(row)
            for row in connection.execute(
                f'SELECT {columns} FROM "{table}" WHERE {condition}', params
            ).fetchall()
        ]

    def selected(table, key, values):
        return fetch(table, f'"{key}" IN (SELECT unnest(?))', [values]) if values else []

    if query == "tpch_q6":
        return {"lineitem": fetch("lineitem")}
    if query == "tpch_q3":
        keys = [
            r[0]
            for r in connection.execute(
                "SELECT o_orderkey FROM orders o JOIN customer c ON c.c_custkey=o.o_custkey WHERE c.c_mktsegment='BUILDING' AND o.o_orderdate<DATE '1995-03-15' ORDER BY o_orderkey LIMIT ?",
                [limit],
            ).fetchall()
        ]
        orders = selected("orders", "o_orderkey", keys)
        customer_keys = [row[list(schema["orders"]).index("o_custkey")] for row in orders]
        return {
            "orders": orders,
            "customer": selected("customer", "c_custkey", customer_keys),
            "lineitem": selected("lineitem", "l_orderkey", keys),
        }
    if query in {"tpch_q5", "tpch_q10"}:
        statement = sqlglot.parse_one(sql, read="duckdb")
        selection = statement.copy()
        pairs = [(t, c) for t in schema for c in schema[t]]
        selection.set(
            "expressions", [exp.column(c, t).as_(f"source_{i}") for i, (t, c) in enumerate(pairs)]
        )
        for field in ("group", "order", "limit", "offset"):
            selection.set(field, None)
        records = connection.execute(selection.limit(limit).sql(dialect="duckdb")).fetchall()
        result = {t: [] for t in schema}
        for record in records:
            for table in schema:
                row = [record[i] for i, (t, _) in enumerate(pairs) if t == table]
                if table == "lineitem" or row not in result[table]:
                    result[table].append(row)
        return result
    statement = sqlglot.parse_one(sql, read="duckdb")
    selection = statement.copy()
    selection.set("expressions", [exp.column(c, "store_sales") for c in schema["store_sales"]])
    for field in ("group", "order", "limit", "offset"):
        selection.set(field, None)
    selection = selection.limit(limit)
    facts = [list(r) for r in connection.execute(selection.sql(dialect="duckdb")).fetchall()]
    # Keep a deterministic nonmatching sample when the tiny generator lacks a
    # query's literal (e.g. manufacturer 989 or store name ese). Report emptiness.
    if not facts:
        facts = (
            fetch("store_sales", "ss_item_sk IS NOT NULL LIMIT " + str(limit))
            if "ss_item_sk" in schema["store_sales"]
            else fetch("store_sales", "TRUE LIMIT " + str(limit))
        )
    result = {"store_sales": facts}
    dimensions = {
        "date_dim": ("d_date_sk", "ss_sold_date_sk"),
        "item": ("i_item_sk", "ss_item_sk"),
        "time_dim": ("t_time_sk", "ss_sold_time_sk"),
        "household_demographics": ("hd_demo_sk", "ss_hdemo_sk"),
        "store": ("s_store_sk", "ss_store_sk"),
    }
    for table in schema:
        if table == "store_sales":
            continue
        key, foreign = dimensions[table]
        values = [row[list(schema["store_sales"]).index(foreign)] for row in facts]
        result[table] = selected(table, key, values)
    return result


def run_benchmark(
    asset_root,
    output,
    seeds=(7, 19),
    maintenance_epochs=14,
    generated_tpch=None,
    generated_tpcds=None,
    sample_rows=40,
    all_supported=False,
    queries=None,
    budget=2000,
):
    root, output = Path(asset_root).expanduser().resolve(), Path(output).resolve()
    if (output / "report.json").exists():
        raise ValueError("benchmark report already exists; use a new output directory")
    if not seeds or maintenance_epochs < 12:
        raise ValueError("supply at least one seed and 12 maintenance epochs")
    if not root.is_dir() or sample_rows < 1:
        raise ValueError("asset root must exist and sample_rows must be positive")
    # Schema comes from actual supplied generator databases. No private DDL is vendored.
    schemas = {"tpch": dict(SCHEMAS), "tpcds": dict(SCHEMAS)}
    databases = {"tpch": generated_tpch, "tpcds": generated_tpcds}
    for suite, database in databases.items():
        if database:
            with duckdb.connect(str(database), read_only=True) as connection:
                columns = connection.execute(
                    "SELECT table_name,column_name,data_type FROM information_schema.columns WHERE table_schema='main' ORDER BY table_name,ordinal_position"
                ).fetchall()
                actual = {}
                for table, column, kind in columns:
                    actual.setdefault(table, {})[column] = (
                        "BIGINT" if kind == "INTEGER" else kind.replace(" ", "")
                    )
                schemas[suite] = actual
    coverage = inventory(root, schemas)
    report = {
        "status": "running",
        "coverage": coverage,
        "cases": [],
        "limits": "original external SQL; bounded generator samples and adversarial witnesses; custom changes, not standard TPC refresh/performance certification",
    }
    write_json(output / "report.json", report)
    selected = dict(SELECTED)
    if all_supported or queries:
        if not generated_tpch or not generated_tpcds:
            raise ValueError("extended query selection requires both generator databases")
        selected = {
            f"{r['suite']}_q{r['query']}": r["file"] for r in coverage if r["status"] == "compiles"
        }
        if queries:
            unknown = set(queries) - set(selected)
            if unknown:
                raise ValueError("requested queries do not compile: " + ",".join(sorted(unknown)))
            selected = {q: p for q, p in selected.items() if q in queries}
    for query, relative in selected.items():
        sql, sql_hash = read_sql(root, relative)
        suite = query.split("_")[0]
        if query in SELECTED:
            schema = compact_schema(sql)
            datasets = [("adversarial", seed, witnesses(query, schema, seed)) for seed in seeds]
        else:
            names = {
                t.name.lower()
                for t in sqlglot.parse_one(normalize_sql(sql), read="duckdb").find_all(exp.Table)
                if t.name.lower() in schemas[suite]
            }
            schema = {t: schemas[suite][t] for t in sorted(names)}
            datasets = []
        if databases[suite]:
            with duckdb.connect(str(databases[suite]), read_only=True) as connection:
                if query in SELECTED and query not in CORRELATED:
                    initial = sampled_rows(connection, query, sql, schema, sample_rows)
                    sampling = {"kind": "generator_sample"}
                else:
                    initial, sampling = joined_sample(connection, sql, schema, sample_rows)
            datasets.append((sampling["kind"], seeds[0], initial))
        for kind, seed, initial in datasets:
            label = f"{query}-{kind}-{seed}"
            case_dir = output / "cases" / label
            case_dir.mkdir(parents=True, exist_ok=True)
            (case_dir / "query.sql").write_text(sql)
            data = {
                "sql": "query.sql",
                "read_mode": "files",
                "rewrite_epochs": [9],
                "catalog": {t: list(c) for t, c in schema.items()},
                "types": {t: list(c.values()) for t, c in schema.items()},
                "initial": initial,
                "epochs": epochs(
                    initial,
                    schema,
                    seed,
                    maintenance_epochs,
                    query=query if kind == "adversarial" else None,
                ),
            }
            write_json(case_dir / "case.json", data)
            record = {
                "query": query,
                "source_file": relative,
                "sql_sha256": sql_hash,
                "data_kind": kind,
                "seed": seed,
                "input_rows": {t: len(r) for t, r in initial.items()},
                "run_directory": str(output / "runs" / label),
            }
            if kind != "adversarial":
                record["sampling"] = sampling
            try:
                first = verify(case_dir / "case.json", output / "runs" / label, budget=budget)
                restart = verify(case_dir / "case.json", output / "runs" / label, budget=budget)
                if restart["executed_epochs"] != 0 or restart["commit_id"] != first["commit_id"]:
                    raise AssertionError("restart changed result identity or reapplied epochs")
                write_json(case_dir / "first-run.json", first)
                metrics = coverage_metrics(first["epochs"])
                if (
                    query in CORRELATED
                    and kind == "adversarial"
                    and (
                        not metrics["differs_from_empty_input"]
                        or not first["epochs"][4]["optimized"]["delta"]
                    )
                ):
                    raise AssertionError(
                        "correlated witness did not exercise its targeted transition"
                    )
                initial_record = first["epochs"][0] if first["epochs"] else None
                record.update(
                    status="verified",
                    completed_epochs=first["completed_epochs"],
                    executed_epochs=first["executed_epochs"],
                    restart_epochs=0,
                    commit_id=first["commit_id"],
                    initial_output_rows=len(initial_record["oracle_rows"])
                    if initial_record
                    else None,
                    **metrics,
                    versions=first["versions"],
                    executed_sql_sha256=hashlib.sha256(normalize_sql(sql).encode()).hexdigest(),
                    sql_normalized=normalize_sql(sql) != sql,
                )
            except Exception as error:
                record.update(status="failed", error_type=type(error).__name__, error=str(error))
            report["cases"].append(record)
            write_json(output / "report.json", report)
            print(
                json.dumps({k: record[k] for k in ("query", "data_kind", "seed", "status")}),
                flush=True,
            )
    report["status"] = (
        "verified_subset" if all(c["status"] == "verified" for c in report["cases"]) else "failed"
    )
    verified_queries = {
        query
        for query in selected
        if any(c["query"] == query for c in report["cases"])
        and all(c["status"] == "verified" for c in report["cases"] if c["query"] == query)
    }
    for record in coverage:
        query = f"{record['suite']}_q{record['query']}"
        executed = [c for c in report["cases"] if c["query"] == query]
        record["e2e_status"] = (
            "verified"
            if query in verified_queries
            else "failed"
            if executed
            else "not_executed"
            if record["status"] == "compiles"
            else "unsupported"
        )
    report["summary"] = {
        "query_count": len(coverage),
        "compiler": dict(Counter(r["status"] for r in coverage)),
        "e2e": dict(Counter(r["e2e_status"] for r in coverage)),
        "case_status": dict(Counter(c["status"] for c in report["cases"])),
        "effective_coverage": {
            field: sum(bool(c.get(field)) for c in report["cases"])
            for field in ("has_nonempty_result", "differs_from_empty_input", "has_output_changes")
        },
    }
    write_json(output / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--generated-tpch", type=Path)
    parser.add_argument("--generated-tpcds", type=Path)
    parser.add_argument("--epochs", type=int, default=14)
    parser.add_argument("--seeds", default="7,19")
    parser.add_argument("--sample-rows", type=int, default=40)
    parser.add_argument("--budget", type=int, default=2000)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--all-supported",
        action="store_true",
        help="execute every compiler-accepted file; new queries try bounded qualifying joins with labelled prefix fallback",
    )
    selection.add_argument(
        "--queries", help="comma-separated compiler-accepted query IDs, e.g. tpch_q1,tpcds_q7"
    )
    args = parser.parse_args()
    result = run_benchmark(
        args.asset_root,
        args.output,
        tuple(int(s) for s in args.seeds.split(",")),
        args.epochs,
        args.generated_tpch,
        args.generated_tpcds,
        args.sample_rows,
        args.all_supported,
        args.queries.split(",") if args.queries else None,
        args.budget,
    )
    print(json.dumps(result["summary"]))
    return 0 if result["status"] == "verified_subset" else 1


if __name__ == "__main__":
    raise SystemExit(main())
