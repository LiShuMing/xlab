"""Verify SQL over actual local Iceberg snapshots, Cascades, DBSP and DuckDB."""

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import sys
import time
from pathlib import Path

import duckdb

from .core.typed_values import json_scalar
from .verify.checkpoint import TRACE_FORMAT, dump_verifier_trace, load_verifier_trace
from .verify.commit import publish, read_commit, read_trace, result_bag, writer_lock
from .verify.duckdb_runner import Verifier
from .verify.iceberg_source import IcebergSource
from .verify.workload import Workload, difference, digest

IMPLEMENTED_MODULES = (
    "vela_dbsp.cli",
    "vela_dbsp.core.ivm",
    "vela_dbsp.core.relational",
    "vela_dbsp.core.sql_values",
    "vela_dbsp.core.typed_values",
    "vela_dbsp.duckdb_frontend",
    "vela_dbsp.engine.aggregate_nodes",
    "vela_dbsp.engine.backend",
    "vela_dbsp.engine.join_nodes",
    "vela_dbsp.engine.window_nodes",
    "vela_dbsp.frontend.expression_evaluator",
    "vela_dbsp.frontend.expression_types",
    "vela_dbsp.frontend.grouping",
    "vela_dbsp.frontend.query_binder",
    "vela_dbsp.frontend.scalar_binder",
    "vela_dbsp.frontend.scalar_subquery",
    "vela_dbsp.frontend.select_binder",
    "vela_dbsp.frontend.sql_text",
    "vela_dbsp.planner.cascades_backend",
    "vela_dbsp.planner.cost_model",
    "vela_dbsp.planner.explain",
    "vela_dbsp.planner.join_rules",
    "vela_dbsp.planner.optimizer",
    "vela_dbsp.verify.checkpoint",
    "vela_dbsp.verify.commit",
    "vela_dbsp.verify.duckdb_runner",
    "vela_dbsp.verify.iceberg_source",
    "vela_dbsp.verify.workload",
)


def implementation_identity():
    """Hash every implementation module so changed code rejects a committed output."""
    import cascades.planner
    import optimizer.model

    modules = [importlib.import_module(name) for name in IMPLEMENTED_MODULES]
    result = {
        module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
        for module in (*modules, cascades.planner, optimizer.model)
    }
    return result


def verify(case_path, output, fault=lambda phase: None, budget=2000, resume_mode="checkpoint"):
    if resume_mode not in {"checkpoint", "replay"}:
        raise ValueError("resume_mode must be checkpoint or replay")
    case_path, output = Path(case_path).resolve(), Path(output).resolve()
    case = json.loads(case_path.read_text())
    if not isinstance(case, dict) or not isinstance(case.get("sql"), str):
        raise ValueError("case requires a relative SQL file path")
    if set(case) - {"catalog", "types", "initial", "epochs", "sql", "read_mode", "rewrite_epochs"}:
        raise ValueError("unknown case fields")
    sql_path = (case_path.parent / case["sql"]).resolve()
    if not sql_path.is_relative_to(case_path.parent):
        raise ValueError("SQL must be inside the case directory")
    sql = sql_path.read_text()
    sql_sha256 = hashlib.sha256(sql.encode()).hexdigest()
    workload = Workload(case)
    mode = case.get("read_mode", "snapshot")
    if mode not in {"snapshot", "files"}:
        raise ValueError("read_mode must be snapshot or files")
    rewrites = case.get("rewrite_epochs", [])
    if not isinstance(rewrites, list) or any(
        type(i) is not int or not 0 <= i < len(workload.states) for i in rewrites
    ):
        raise ValueError("invalid rewrite_epochs")
    versions = {
        name: importlib.metadata.version(name)
        for name in ("duckdb", "pyiceberg", "pyarrow", "sqlglot", "vela-dbsp", "vela-optimizer")
    }
    impl_hashes = implementation_identity()
    with writer_lock(output):
        start = time.perf_counter()
        verifier = Verifier(sql, workload, budget=budget)
        compile_ms = 1000 * (time.perf_counter() - start)
        try:
            identity = digest(
                {
                    "workload": workload.identity,
                    "sql": sql,
                    "mode": mode,
                    "rewrites": rewrites,
                    "implementation": impl_hashes,
                    "versions": versions,
                    "plan": verifier.explain["plan"],
                }
            )
            committed = read_commit(output)
            if committed and committed["identity"] != identity:
                raise ValueError(
                    "committed query/plan/input identity differs; use a new output directory"
                )
            source = IcebergSource(output / "source", workload)
            vectors = source.prepare(rewrites)
            previous = {name: None for name in workload.catalog}
            first = 0
            rebuild_ms = 0.0
            checkpoint_load_ms = 0.0
            resumed_from_checkpoint = False
            replayed_source_rows = 0
            if committed:
                first = committed["epoch"] + 1
                if not 0 < first <= len(vectors) or vectors[first - 1] != committed["vector"]:
                    raise ValueError("committed snapshot vector differs from prepared source")
                previous = committed["vector"]
                committed_bag = result_bag(output, committed)
                if resume_mode == "checkpoint":
                    start = time.perf_counter()
                    trace_payload = read_trace(output, committed)
                    expected_header = {
                        "format": TRACE_FORMAT,
                        "identity": identity,
                        "commit_id": committed["commit_id"],
                        "epoch": committed["epoch"],
                        "vector": committed["vector"],
                        "sql_sha256": sql_sha256,
                        "plan": verifier.explain["plan"],
                        "versions": versions,
                        "implementation": impl_hashes,
                    }
                    load_verifier_trace(verifier, trace_payload, expected_header, committed_bag)
                    checkpoint_load_ms = 1000 * (time.perf_counter() - start)
                    resumed_from_checkpoint = True
                else:
                    start = time.perf_counter()
                    restored = source.read(previous)
                    replayed_source_rows = sum(
                        sum(table_bag.values()) for table_bag in restored.values()
                    )
                    verifier.step(restored, restored, -1)
                    if committed_bag != verifier.previous:
                        raise AssertionError(
                            "cold reconstruction differs from committed Arrow result"
                        )
                    rebuild_ms = 1000 * (time.perf_counter() - start)
            records = []
            for epoch in range(first, len(vectors)):
                epoch_start = time.perf_counter()
                vector = vectors[epoch]
                changes, metrics = source.delta(previous, vector, mode)
                validation_start = time.perf_counter()
                current = source.read(vector)
                old = source.read(previous)
                for name in workload.catalog:
                    if current[name] != workload.states[epoch][name]:
                        raise AssertionError(
                            "Iceberg visible rows differ from independent generated input"
                        )
                    if changes[name] != difference(current[name], old[name]):
                        raise AssertionError(
                            "source delta differs from independent pinned snapshot scans"
                        )
                validation_ms = 1000 * (time.perf_counter() - validation_start)
                record = verifier.step(current, changes, epoch)
                fault("after_compute")
                commit_id = digest({"identity": identity, "vector": vector, "epoch": epoch})
                trace_header = {
                    "format": TRACE_FORMAT,
                    "identity": identity,
                    "commit_id": commit_id,
                    "epoch": epoch,
                    "vector": vector,
                    "sql_sha256": sql_sha256,
                    "plan": verifier.explain["plan"],
                    "versions": versions,
                    "implementation": impl_hashes,
                }
                trace_payload = dump_verifier_trace(verifier, trace_header)
                record.update(
                    {
                        "snapshot_vector": vector,
                        "source": metrics,
                        "source_validation_ms": validation_ms,
                        "explain": verifier.explain,
                        "versions": versions,
                        "implementation": impl_hashes,
                        "precommit_ms": 1000 * (time.perf_counter() - epoch_start),
                    }
                )
                commit_start = time.perf_counter()
                committed = publish(
                    output,
                    identity,
                    vector,
                    verifier.oracle_types,
                    verifier.previous,
                    record,
                    fault,
                    trace=trace_payload,
                )
                record["checkpoint_sha256"] = committed.get("trace_sha256")
                record["checkpoint_bytes"] = committed.get("trace_bytes", 0)
                record["publication_ms"] = 1000 * (time.perf_counter() - commit_start)
                record["total_epoch_ms"] = 1000 * (time.perf_counter() - epoch_start)
                records.append(record)
                previous = vector
            report = {
                "status": "verified",
                "completed_epochs": len(vectors),
                "executed_epochs": len(records),
                "resumed_from_epoch": first - 1,
                "resumed_from_checkpoint": resumed_from_checkpoint,
                "replayed_source_rows": replayed_source_rows,
                "checkpoint_sha256": committed.get("trace_sha256") if committed else None,
                "checkpoint_bytes": committed.get("trace_bytes", 0) if committed else 0,
                "checkpoint_load_ms": checkpoint_load_ms,
                "compile_ms": compile_ms,
                "cold_rebuild_ms": rebuild_ms,
                "commit_id": committed["commit_id"],
                "epochs": records,
                "versions": versions,
                "identity": identity,
                "limits": "local single writer; v2 COW only; persistent local operator trace "
                "checkpoint; full source validation and full output publication included; "
                "not a speedup claim",
            }
            (output / "verification.json").write_text(
                json.dumps(report, indent=2, allow_nan=False, default=json_scalar) + "\n"
            )
            return report
        finally:
            verifier.close()


def explain_command(args) -> str:
    from .planner.explain import PRESET_SCHEMAS, explain_sql
    from .planner.optimizer import TableStats

    if args.case is not None:
        case_path = Path(args.case).resolve()
        case = json.loads(case_path.read_text())
        sql_path = (case_path.parent / case["sql"]).resolve()
        if not sql_path.is_relative_to(case_path.parent):
            raise ValueError("SQL must be inside the case directory")
        sql = sql_path.read_text()
        workload = Workload(case)
        initial = workload.states[0]
        stats = {
            name: TableStats(
                sum(initial[name].values()),
                {
                    col: len({row[i] for row in initial[name] if row[i] is not None})
                    for i, col in enumerate(columns)
                },
            )
            for name, columns in workload.catalog.items()
        }
        text, _ = explain_sql(
            sql,
            workload.catalog,
            workload.types,
            stats=stats,
            budget=args.budget,
            verbose=args.verbose,
        )
        return text

    if args.sql is None:
        raise ValueError("explain requires either --case or --sql")
    sql = args.sql
    if "\n" not in args.sql:
        try:
            sql_path = Path(args.sql)
            if sql_path.is_file():
                sql = sql_path.read_text()
        except OSError:
            pass
    if args.preset is not None:
        types, stats = PRESET_SCHEMAS[args.preset]
        catalog = {table: list(cols) for table, cols in types.items()}
    elif args.schema is not None:
        raw = json.loads(Path(args.schema).read_text())
        types = raw["types"] if "types" in raw else raw
        catalog = {table: list(cols) for table, cols in types.items()}
        stats = {
            table: TableStats(
                entry.get("rows", 1000),
                entry.get("ndv", {}),
                entry.get("change_rate", 0.01),
            )
            for table, entry in raw.get("stats", {}).items()
        } or None
    else:
        raise ValueError("explain with --sql requires --preset or --schema")
    text, _ = explain_sql(
        sql, catalog, types, stats=stats, budget=args.budget, verbose=args.verbose
    )
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("verify")
    run.add_argument("--case", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--budget", type=int, default=2000)
    run.add_argument("--resume-mode", choices=("checkpoint", "replay"), default="checkpoint")
    exp = sub.add_parser("explain", help="Print text EXPLAIN for an incremental DBSP plan")
    exp.add_argument("--case", type=Path, help="Verification case JSON file")
    exp.add_argument("--sql", type=str, help="SQL file path or inline SQL statement")
    exp.add_argument("--schema", type=Path, help="Schema JSON mapping table -> {col: type}")
    exp.add_argument("--preset", choices=("tpch", "tpcds"), help="Built-in schema & stats preset")
    exp.add_argument("--budget", type=int, default=2000)
    exp.add_argument(
        "--verbose", action="store_true", help="Include original plan and rule firings"
    )
    args = parser.parse_args()
    try:
        if args.command == "explain":
            print(explain_command(args))
            return 0
        report = verify(args.case, args.output, budget=args.budget, resume_mode=args.resume_mode)
        print(
            json.dumps(
                {
                    key: report[key]
                    for key in (
                        "status",
                        "completed_epochs",
                        "executed_epochs",
                        "resumed_from_checkpoint",
                        "commit_id",
                    )
                }
            )
        )
    except (
        ValueError,
        TypeError,
        AssertionError,
        RuntimeError,
        OSError,
        OverflowError,
        duckdb.Error,
    ) as error:
        print(json.dumps({"status": "error", "message": str(error)}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
