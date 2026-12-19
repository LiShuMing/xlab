"""Exercise SQL -> generic optimizer -> DBSP against independent SQLite SQL."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sqlite3
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from backend import compile_plan
from experiment import assert_bags, full_query, load_database, oracle_add, oracle_bag, row_equal
from optimizer import Optimizer, TableStats
from relational import Filter, Join, Scan, call, col, lit
from sql_frontend import parse_sql
from tpc_fixtures import EPOCH_LABELS, fixture
from tpc_queries import SCHEMAS, load_sql, sqlite_ddl

AUTO_QUERIES = ("tpch_q1", "tpch_q3", "tpcds_q3")


def statistics_for(tables, catalog, change_rate=0.01):
    return {
        name: TableStats(
            rows=sum(rows.values()),
            ndv={
                column: len({row[i] for row in rows if row[i] is not None})
                for i, column in enumerate(catalog[name])
            },
            change_rate=change_rate,
        )
        for name, rows in tables.items()
    }


def assert_rendering(executable, sql_rows, context):
    if executable.order_key is None:
        return
    # Bags and LIMIT membership are verified separately. Rows with equal
    # declared ORDER BY keys admit either order, as required by SQL.
    actual = executable.rows()
    expected = sorted(sql_rows, key=executable.order_key)
    if len(actual) != len(expected):
        raise AssertionError(context + ": wrong ordered cardinality")
    for a, b in zip(actual, expected, strict=True):
        if not row_equal(a, b) and executable.order_key(a) != executable.order_key(b):
            raise AssertionError(f"{context}: ordered rendering mismatch {a!r} {b!r}")
    keys = [executable.order_key(row) for row in sql_rows]
    if keys != sorted(keys):
        raise AssertionError(context + ": source SQL order does not match compiled order")


def run_automatic_tpc(asset_root, seed=7, budget=2000):
    base, epochs = fixture(seed=seed, scale=1)
    stats = statistics_for(base, SCHEMAS)
    report = {
        "seed": seed,
        "fixture_scale": 1,
        "statistics": {name: asdict(value) for name, value in stats.items()},
        "queries": {},
    }
    for query_id in AUTO_QUERIES:
        original_sql, oracle_sql, source = load_sql(query_id, asset_root)
        started = time.perf_counter()
        original = parse_sql(original_sql, SCHEMAS)
        parse_s = time.perf_counter() - started
        started = time.perf_counter()
        selected = Optimizer(stats, budget=budget).optimize(original)
        optimization_s = time.perf_counter() - started
        before, after = compile_plan(original, SCHEMAS), compile_plan(selected.plan, SCHEMAS)
        conn = sqlite3.connect(":memory:")
        conn.executescript(";\n".join(sqlite_ddl()))
        tables = {table: {} for table in SCHEMAS}
        empty_rows = conn.execute(oracle_sql).fetchall()
        previous = oracle_bag(empty_rows)
        assert_bags(before.state, previous, query_id + "/empty/original")
        assert_bags(after.state, previous, query_id + "/empty/optimized")
        record = {
            "source_path": source,
            "source_sql_sha256": hashlib.sha256(original_sql.encode()).hexdigest(),
            "oracle_sql": oracle_sql,
            "original_plan": repr(original),
            "explain": selected.explain(),
            "parse_ms": parse_s * 1000,
            "optimization_ms": optimization_s * 1000,
            "executed_original_joins": before.physical_nodes,
            "executed_selected_joins": after.physical_nodes,
            "epochs": [],
        }
        for epoch, changes in enumerate([base] + epochs):
            for name, delta in changes.items():
                tables[name] = oracle_add(tables[name], delta)
            load_ms = load_database(conn, tables) * 1000
            start = time.perf_counter()
            before_delta = before.step(changes)
            before_ms = (time.perf_counter() - start) * 1000
            start = time.perf_counter()
            after_delta = after.step(changes)
            after_ms = (time.perf_counter() - start) * 1000
            sql_rows, full_s = full_query(conn, oracle_sql, 1)
            expected = oracle_bag(sql_rows)
            expected_delta = oracle_add(expected, previous, sign=-1)
            for label, executable, delta in (
                ("original", before, before_delta),
                ("optimized", after, after_delta),
            ):
                context = f"{query_id}/{seed}/{epoch}/{label}"
                assert_bags(executable.state, expected, context + "/contents")
                assert_bags(delta, expected_delta, context + "/delta")
                assert_rendering(executable, sql_rows, context)
            previous = expected
            record["epochs"].append(
                {
                    "epoch": epoch,
                    "label": "bootstrap" if epoch == 0 else EPOCH_LABELS[epoch - 1],
                    "output_rows": sum(expected.values()),
                    "output_delta_tuples": len(expected_delta),
                    "original_ms": before_ms,
                    "optimized_ms": after_ms,
                    "full_sql_ms": full_s * 1000,
                    "oracle_reload_ms": load_ms,
                    "original_work": dict(before.metrics),
                    "optimized_work": dict(after.metrics),
                    "both_contents_and_deltas_verified": True,
                }
            )
        if not any(e["output_rows"] for e in record["epochs"]) or not any(
            e["output_delta_tuples"] for e in record["epochs"][1:]
        ):
            raise AssertionError(query_id + ": vacuous coverage")
        conn.close()
        report["queries"][query_id] = record
        print(
            f"automatic SQL verified: {query_id}, seed={seed}, {len(record['epochs'])} epochs",
            flush=True,
        )
    return report


def selective_join_experiment(size=1000, changed=100):
    """A separate unseen schema proves optimizer work reduction beyond TPC dispatch."""
    catalog = {
        "facts": ("id", "dimension_id", "amount"),
        "dimensions": ("id", "region_id"),
        "regions": ("id", "enabled"),
    }
    f, d, r = (
        Scan(name, catalog[name], alias)
        for name, alias in (("facts", "f"), ("dimensions", "d"), ("regions", "r"))
    )
    original = Filter(
        Join(
            Join(f, d, call("eq", col("f.dimension_id"), col("d.id"))),
            r,
            call("eq", col("d.region_id"), col("r.id")),
        ),
        call("eq", col("r.enabled"), lit(1)),
    )
    base = {
        "facts": {(i, i, i * 4): 1 for i in range(size)},
        "dimensions": {(i, i): 1 for i in range(size)},
        "regions": {(i, int(i == 0)): 1 for i in range(size)},
    }
    stats = statistics_for(base, catalog, change_rate=changed / size)
    result = Optimizer(stats).optimize(original)
    before, after = compile_plan(original, catalog), compile_plan(result.plan, catalog)
    measurements = []
    conn = sqlite3.connect(":memory:")
    for name, columns in catalog.items():
        conn.execute(f'CREATE TABLE "{name}" ({", ".join(columns)})')
        conn.executemany(
            f'INSERT INTO "{name}" VALUES ({", ".join("?" for _ in columns)})', base[name]
        )
    sql = """SELECT f.id,f.dimension_id,f.amount,d.id,d.region_id,r.id,r.enabled
             FROM facts f JOIN dimensions d ON f.dimension_id=d.id
             JOIN regions r ON d.region_id=r.id WHERE r.enabled=1"""
    previous = {}
    delta = {"facts": {(i, i, i * 4): -1 for i in range(changed)}}
    delta["facts"].update({(i, i, i * 4 + 1): 1 for i in range(changed)})
    for epoch, changes in enumerate((base, delta)):
        if epoch:
            conn.execute("UPDATE facts SET amount=amount+1 WHERE id < ?", (changed,))
        timings = {}
        deltas = {}
        for label, executable in (("original", before), ("optimized", after)):
            start = time.perf_counter()
            deltas[label] = executable.step(changes)
            timings[label] = (time.perf_counter() - start) * 1000
        expected = oracle_bag(conn.execute(sql).fetchall())
        for label, executable in (("original", before), ("optimized", after)):
            assert_bags(executable.state, expected, "selectivity/" + label)
            assert_bags(
                deltas[label], oracle_add(expected, previous, -1), "selectivity/delta/" + label
            )
        previous = expected
        measurements.append(
            {
                "epoch": epoch,
                "label": "bootstrap" if not epoch else "100_key_update",
                "timings_ms": timings,
                "original_work": dict(before.metrics),
                "optimized_work": dict(after.metrics),
                "output_rows": sum(expected.values()),
                "verified_against_sqlite": True,
            }
        )
    conn.close()
    if (
        not measurements[1]["optimized_work"]["join_pair_visits"]
        < measurements[1]["original_work"]["join_pair_visits"]
    ):
        raise AssertionError("selected plan did not reduce observed maintenance join work")
    return {
        "size": size,
        "changed_keys": changed,
        "original_plan": repr(original),
        "explain": result.explain(),
        "executed_original_joins": before.physical_nodes,
        "executed_selected_joins": after.physical_nodes,
        "measurements": measurements,
    }


def write_summary(path, report):
    count = sum(
        len(q["epochs"]) for run in report["automatic_tpc"] for q in run["queries"].values()
    )
    lines = [
        "# Python optimizer → DBSP 验证",
        "",
        "已实现通用关系 IR、SQL 子集解析、规则改写、有界连接搜索、成本模型和 DBSP 后端。",
        "",
        f"实际完整 TPCH Q1/Q3、TPCDS Q3 经通用前端解析，{count} 个查询 epoch 均同时核对原计划、优化计划的完整结果与带符号差分。",
        "",
        "SQL 参照独立使用 SQLite；数据是合成 witness，非 TPC 标准生成数据。",
        "",
        "| 查询 | 轮次 | 原计划累计候选连接对 | 优化后累计候选连接对 |",
        "|---|---:|---:|---:|",
    ]
    for query in AUTO_QUERIES:
        epochs = [e for run in report["automatic_tpc"] for e in run["queries"][query]["epochs"]]
        lines.append(
            f"| {query} | {len(epochs)} | {sum(e['original_work']['join_pair_visits'] for e in epochs)} | {sum(e['optimized_work']['join_pair_visits'] for e in epochs)} |"
        )
    selective = report["selective_join"]
    lines += [
        "",
        f"另一组全新表结构：每表 {selective['size']} 行，100 个事实键更新。",
        "",
        "| 阶段 | 原连接候选对 | 优化后候选对 | 原执行毫秒 | 优化后毫秒 |",
        "|---|---:|---:|---:|---:|",
    ]
    for epoch in selective["measurements"]:
        lines.append(
            f"| {epoch['label']} | {epoch['original_work']['join_pair_visits']} | {epoch['optimized_work']['join_pair_visits']} | {epoch['timings_ms']['original']:.3f} | {epoch['timings_ms']['optimized']:.3f} |"
        )
    lines += [
        "",
        "上述连接对是实际逻辑工作量，成本模型的预测值单独记录。计时只反映本机这次运行，不能视为正式 TPC 加速比。",
        "",
        "框架支持直接构造外/半/反连接等 IR；当前 SQL 前端显式拒绝子查询、CTE、窗口、HAVING、外连接语法及未支持函数。",
        "通用搜索有预算限制，当前枚举内连接区域的左深连接树；并非完整 Cascades，也没有完整 SQL 类型/DECIMAL 或持久化承诺。",
        "",
        "optimizer_results.json 保存 SQL/实现文件哈希、统计、预算、规则轨迹、前后计划、实际物理算法和逐 epoch 结果。",
    ]
    path.write_text("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--seeds", default="7,19")
    parser.add_argument("--budget", type=int, default=2000)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "results")
    args = parser.parse_args()
    if sqlite3.sqlite_version_info < (3, 39):
        parser.error("use an interpreter with SQLite >=3.39")
    filenames = [
        "relational.py",
        "optimizer.py",
        "sql_frontend.py",
        "backend.py",
        "ivm.py",
        "experiment.py",
        "tpc_queries.py",
        "tpc_fixtures.py",
        "optimizer_experiment.py",
    ]
    report = {
        "generated_utc": datetime.now(UTC).isoformat(),
        "command": [sys.executable] + sys.argv,
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
        },
        "search_budget": args.budget,
        "source_sha256": {
            name: hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
            for name in filenames
        },
        "automatic_tpc": [],
    }
    for seed in (int(value) for value in args.seeds.split(",")):
        report["automatic_tpc"].append(run_automatic_tpc(args.asset_root, seed, args.budget))
    report["selective_join"] = selective_join_experiment()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "optimizer_results.json").write_text(json.dumps(report, indent=2) + "\n")
    write_summary(args.output / "optimizer_verification.md", report)
    print("Report:", args.output.resolve() / "optimizer_verification.md")


if __name__ == "__main__":
    main()
