"""Run explicit incremental TPC plans against independent full SQLite queries.

Uses only the standard library. SQLite >= 3.39 is required for FULL OUTER JOIN.
The synthetic fixture is a semantic witness, not an official TPC data set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sqlite3
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import tpc_fixtures as fixtures
import tpc_queries as queries
from ivm import Circuit, Join, Source, add, bag


def row_equal(left, right):
    """Compare SQLite REAL with Python arithmetic, preserving NULL/string identity."""
    if len(left) != len(right):
        return False
    for a, b in zip(left, right, strict=True):
        if isinstance(a, int) and isinstance(b, int):
            if a != b:
                return False
        elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if not math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9):
                return False
        elif a != b:
            return False
    return True


def oracle_bag(rows):
    """Independent bag construction: never call tested ivm algebra for the oracle."""
    result = {}
    for row in rows:
        row = tuple(row)
        result[row] = result.get(row, 0) + 1
    return result


def oracle_add(left, right, sign=1):
    result = dict(left)
    for row, weight in right.items():
        updated = result.get(row, 0) + sign * weight
        if updated:
            result[row] = updated
        else:
            result.pop(row, None)
    return result


def assert_bags(actual, expected, context):
    """Signed weighted multiset comparison, allowing only documented REAL tolerance."""
    remaining = dict(expected)
    for row, weight in actual.items():
        todo = abs(weight)
        for other, count in list(remaining.items()):
            if (weight > 0) != (count > 0) or not row_equal(row, other):
                continue
            taken = min(todo, abs(count))
            todo -= taken
            rest = abs(count) - taken
            if rest:
                remaining[other] = rest if count > 0 else -rest
            else:
                del remaining[other]
            if not todo:
                break
        if todo:
            raise AssertionError(
                f"{context}: unexpected {row!r} weight {weight}; expected {expected!r}"
            )
    if remaining:
        raise AssertionError(f"{context}: missing {remaining!r}; actual {actual!r}")


def rows_of(relation):
    for row, weight in relation.items():
        if weight < 0:
            raise ValueError("cannot load a negative materialized state")
        for _ in range(weight):
            yield row


def source_identity(asset_root):
    records = {}
    for query_id in queries.QUERY_IDS:
        original, adapted, path = queries.load_sql(query_id, asset_root)
        records[query_id] = {
            "path": str(path),
            "source_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "sqlite_sql": adapted,
        }
    return records


def load_database(conn, tables):
    start = time.perf_counter()
    for table, columns in queries.SCHEMAS.items():
        conn.execute(f'DELETE FROM "{table}"')
        placeholders = ",".join("?" for _ in columns)
        conn.executemany(
            f'INSERT INTO "{table}" VALUES ({placeholders})', rows_of(tables.get(table, {}))
        )
    conn.commit()
    return time.perf_counter() - start


def full_query(conn, sql, repetitions):
    timings = []
    result = None
    for _ in range(repetitions):
        start = time.perf_counter()
        result = conn.execute(sql).fetchall()
        timings.append(time.perf_counter() - start)
    return result, statistics.median(timings)


def check_order(query_id, state, sql_rows):
    """The oracle already applies ORDER BY/LIMIT; check the plan's legal rendering too.

    Result bags must match separately. Equal original ORDER BY keys admit any ordering;
    this does not invent a unique order for SQL ties.
    """
    key = queries.ORDER_KEYS.get(query_id)
    if key is None:
        return
    rendered = sorted(rows_of(state), key=key)
    expected = sorted(sql_rows, key=key)
    if len(rendered) != len(sql_rows):
        raise AssertionError(f"{query_id}: ordered cardinality mismatch")
    for a, b in zip(rendered, expected, strict=True):
        if not row_equal(a, b) and key(a) != key(b):
            raise AssertionError(f"{query_id}: order keys differ: {a!r}, {b!r}")
    # SQLite's returned sequence itself must follow the declared key contract.
    original_keys = [key(row) for row in sql_rows]
    if original_keys != sorted(original_keys):
        raise AssertionError(f"{query_id}: SQL ORDER BY and plan sort contract differ")


def run_tpc(asset_root, scale, seed, repetitions):
    base, epochs = fixtures.fixture(seed=seed, scale=scale)
    conn = sqlite3.connect(":memory:")
    conn.executescript(";\n".join(queries.sqlite_ddl()))
    tables = {name: {} for name in queries.SCHEMAS}
    circuits = {}
    sql = {}
    previous = {}
    bootstrap = {}
    coverage = {}
    initialization = {}
    for query_id in queries.QUERY_IDS:
        start = time.perf_counter()
        circuits[query_id] = queries.build_query(query_id)
        initialization[query_id] = time.perf_counter() - start
        _, sql[query_id], _ = queries.load_sql(query_id, asset_root)
        empty, _ = full_query(conn, sql[query_id], 1)
        previous[query_id] = oracle_bag(empty)
        assert_bags(
            circuits[query_id].sinks["result"].state,
            previous[query_id],
            f"{query_id}/initial empty",
        )
        coverage[query_id] = {
            "nonempty_bootstrap": False,
            "changed_after_bootstrap": 0,
            "epochs_checked": 0,
        }

    records = []
    all_changes = [base] + epochs
    for epoch, changes in enumerate(all_changes):
        for table, delta in changes.items():
            tables[table] = oracle_add(tables[table], delta)
            if any(weight < 0 for weight in tables[table].values()):
                raise ValueError(f"fixture invalid retraction at epoch {epoch}: {table}")
        load_s = load_database(conn, tables)
        for query_id, circuit in circuits.items():
            relevant = {name: delta for name, delta in changes.items() if name in circuit.sources}
            start = time.perf_counter()
            emitted = circuit.step(relevant)["result"]
            maintenance_s = time.perf_counter() - start
            sql_rows, full_s = full_query(conn, sql[query_id], repetitions)
            expected = oracle_bag(sql_rows)
            assert_bags(
                circuit.sinks["result"].state, expected, f"{query_id}/epoch {epoch}/contents"
            )
            expected_delta = oracle_add(expected, previous[query_id], sign=-1)
            assert_bags(emitted, expected_delta, f"{query_id}/epoch {epoch}/delta")
            check_order(query_id, circuit.sinks["result"].state, sql_rows)
            changed = bool(expected_delta)
            coverage[query_id]["epochs_checked"] += 1
            if epoch == 0:
                coverage[query_id]["nonempty_bootstrap"] = bool(expected)
                bootstrap[query_id] = expected
            elif changed:
                coverage[query_id]["changed_after_bootstrap"] += 1
            previous[query_id] = expected
            records.append(
                {
                    "query": query_id,
                    "scale": scale,
                    "seed": seed,
                    "epoch": epoch,
                    "input_rows": sum(
                        sum(state.values())
                        for name, state in tables.items()
                        if name in circuit.sources
                    ),
                    "delta_input_weight": sum(
                        abs(w) for delta in relevant.values() for w in delta.values()
                    ),
                    "output_rows": sum(expected.values()),
                    "output_delta_tuples": len(emitted),
                    "output_delta_weight": sum(abs(w) for w in emitted.values()),
                    "maintenance_ms": maintenance_s * 1000,
                    "full_sql_ms": full_s * 1000,
                    "oracle_reload_ms_all_tables": load_s * 1000,
                    "metrics": dict(circuit.metrics),
                    "contents_and_delta_verified": True,
                    "ordered_membership_and_rendering_verified": query_id in queries.ORDER_KEYS,
                }
            )
    for query_id, record in coverage.items():
        if not record["nonempty_bootstrap"] or not record["changed_after_bootstrap"]:
            raise AssertionError(f"{query_id}: vacuous qualification {record}")
    conn.close()
    return {
        "scale": scale,
        "seed": seed,
        "graph_construction_ms": {k: v * 1000 for k, v in initialization.items()},
        "coverage": coverage,
        "records": records,
    }


def join_scaling(sizes=(100, 1000, 10000), deltas=(1, 10, 100)):
    """Controlled one-to-one join: input size and changed-key count vary independently.

    The oracle uses a fresh dictionary join of both full inputs, independently of the DAG.
    All keys are unique here. This deliberately does not imply skew/fanout performance.
    """
    records = []
    for size in sizes:
        for count in deltas:
            if count > size:
                continue
            left, right = Source("left"), Source("right")
            circuit = Circuit(
                {
                    "result": Join(
                        left,
                        right,
                        lambda r: r[0],
                        lambda r: r[0],
                        project=lambda a, b: (a[0], a[1], b[1]),
                    )
                }
            )
            base_left = bag((i, i * 2) for i in range(size))
            base_right = bag((i, i * 3) for i in range(size))
            circuit.step({"left": base_left, "right": base_right})
            changes = bag((i, i * 2 + 1) for i in range(count))
            changes = add(changes, {row: -1 for row in list(base_left)[:count]})
            start = time.perf_counter()
            circuit.step({"left": changes})
            maintenance_s = time.perf_counter() - start
            full_left = oracle_add(base_left, changes)
            start = time.perf_counter()
            lookup = {row[0]: row[1] for row in base_right}
            expected = oracle_bag((row[0], row[1], lookup[row[0]]) for row in full_left)
            full_s = time.perf_counter() - start
            assert_bags(circuit.sinks["result"].state, expected, "join scaling")
            records.append(
                {
                    "base_rows_per_side": size,
                    "changed_keys": count,
                    "maintenance_ms": maintenance_s * 1000,
                    "full_python_ms": full_s * 1000,
                    "metrics": dict(circuit.metrics),
                    "full_join_rows_scanned": size * 2,
                    "verified": True,
                }
            )
    return records


def write_summary(path, report):
    lines = [
        "# DBSP Python verification",
        "",
        f"Generated: {report['generated_utc']}",
        "",
        f"Python {report['environment']['python']}; SQLite {report['environment']['sqlite']}.",
        "",
        "Verified: full output bags and signed output deltas against independent SQLite SQL after every epoch.",
        "Synthetic witness data; explicit hand-built plans. No SQL compiler, durable recovery, typed DECIMAL proof or official TPC performance claim.",
        "",
        "| Query | Scale/seed runs | Checked epochs | Later changed results |",
        "|---|---:|---:|---:|",
    ]
    for query in queries.QUERY_IDS:
        cases = [run["coverage"][query] for run in report["tpc_runs"]]
        lines.append(
            f"| {query} | {len(cases)} | {sum(c['epochs_checked'] for c in cases)} | {sum(c['changed_after_bootstrap'] for c in cases)} |"
        )
    lines += [
        "",
        "Controlled indexed join experiment (one-to-one keys; bootstrap excluded):",
        "",
        "| Rows per side | Changed keys | Candidate join pairs visited | Full oracle rows scanned | Incremental ms | Full Python ms |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for r in report["join_scaling"]:
        lines.append(
            f"| {r['base_rows_per_side']} | {r['changed_keys']} | {r['metrics'].get('join_pair_visits', '?')} | {r['full_join_rows_scanned']} | {r['maintenance_ms']:.3f} | {r['full_python_ms']:.3f} |"
        )
    lines += [
        "",
        "Timings are local observations, not a speedup certification. Source validation/state publication costs are included in maintenance; oracle table reload is recorded separately from full SQL evaluation.",
        "Affected-group/window/TopK work may scan a whole touched partition; inspect per-epoch trace counters in results.json.",
        "Not covered: all 22/99 query compilation, real generator/refresh streams, complete SQL types, general RANGE/ROWS windows, recursive deletions, checkpoint/crash/sink consistency, bounded state retention.",
        "",
        "See results.json for source SQL SHA256, exact SQLite translations, environment, commands, seeds and all individual epoch counters.",
    ]
    path.write_text("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--scales", default="1,10,100")
    parser.add_argument("--seeds", default="7,19")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "results")
    args = parser.parse_args()
    if sqlite3.sqlite_version_info < (3, 39):
        parser.error("SQLite >=3.39 required for the legacy experiments")
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    scales, seeds = (
        [int(s) for s in args.scales.split(",")],
        [int(s) for s in args.seeds.split(",")],
    )
    if any(s < 1 for s in scales):
        parser.error("scales must be positive fixture replication factors")
    repo = Path(__file__).resolve().parent.parent
    report = {
        "generated_utc": datetime.now(UTC).isoformat(),
        "command": [sys.executable] + sys.argv,
        "environment": {
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
        },
        "optd_head": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True
        ).strip(),
        "executed_source_sha256": {
            name: hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
            for name in [
                "experiment.py",
                "ivm.py",
                "tpc_queries.py",
                "tpc_fixtures.py",
                "test_ivm.py",
                "test_experiment.py",
            ]
        },
        "source_sql": source_identity(args.asset_root),
        "scope": "synthetic witness correctness and local work observations; no official TPC result",
        "tpc_runs": [],
    }
    for scale in scales:
        for seed in seeds:
            run = run_tpc(args.asset_root, scale, seed, args.repetitions)
            report["tpc_runs"].append(run)
            print(
                f"verified scale={scale} seed={seed}: {len(run['records'])} query epochs",
                flush=True,
            )
    report["join_scaling"] = join_scaling()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "results.json").write_text(json.dumps(report, indent=2) + "\n")
    write_summary(args.output / "verification.md", report)
    print(f"Report: {args.output.resolve() / 'verification.md'}")


if __name__ == "__main__":
    main()
