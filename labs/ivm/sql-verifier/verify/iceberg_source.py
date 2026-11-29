"""Local Iceberg v2 source with explicit snapshot vectors and audited file deltas."""

import json
import os
import time
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlparse

import pyarrow as pa
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.exceptions import NoSuchTableError

from .duckdb_runner import arrow_table, expand
from .workload import difference, digest, entries


class IcebergSource:
    def __init__(self, root, workload, batch_size=65536):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if type(batch_size) is not int or batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")
        self.batch_size = batch_size
        self.workload = workload
        self.catalog = SqlCatalog(
            "vela",
            uri="sqlite:///" + str(self.root / "catalog.db"),
            warehouse=(self.root / "warehouse").as_uri(),
        )

    def prepare(self, rewrites=()):
        path = self.root / "source.json"
        identity = digest({"workload": self.workload.identity, "rewrites": list(rewrites)})
        if path.exists():
            manifest = json.loads(path.read_text())
            if manifest["identity"] != identity:
                raise ValueError("source workload identity changed; use a new output directory")
            self.manifest = manifest
            return manifest["vectors"]
        namespace = "verify"
        if (namespace,) in self.catalog.list_namespaces():
            raise ValueError(
                "incomplete source preparation; retain it and use a new output directory"
            )
        self.catalog.create_namespace(namespace)
        tables = {}
        for name, declarations in self.workload.types.items():
            tables[name] = self.catalog.create_table(
                (namespace, name),
                schema=arrow_table([], declarations).schema,
                properties={"format-version": "2", "write.delete.mode": "copy-on-write"},
            )
        vectors = []
        for epoch, (state, delta) in enumerate(zip(self.workload.states, self.workload.deltas)):
            vector = {}
            for name, table in tables.items():
                changes = delta.get(name, {})
                if epoch in rewrites or any(weight < 0 for weight in changes.values()):
                    table.overwrite(arrow_table(expand(state[name]), self.workload.types[name]))
                elif changes:
                    table.append(arrow_table(expand(changes), self.workload.types[name]))
                snapshot = table.current_snapshot()
                vector[name] = snapshot.snapshot_id if snapshot else None
            vectors.append(vector)
        manifest = {
            "identity": identity,
            "vectors": vectors,
            "tables": {
                name: {
                    "uuid": str(table.metadata.table_uuid),
                    "schema": table.schema().model_dump_json(),
                }
                for name, table in tables.items()
            },
        }
        # No output can be committed until this preparation succeeds.
        pending = path.with_suffix(".pending")
        with pending.open("w") as file:
            file.write(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(pending, path)
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        self.manifest = manifest
        return vectors

    def table(self, name):
        try:
            table = self.catalog.load_table(("verify", name))
        except NoSuchTableError as error:
            raise ValueError("required source table is missing") from error
        identity = self.manifest["tables"][name]
        if str(table.metadata.table_uuid) != identity["uuid"]:
            raise ValueError("source table UUID changed")
        if table.schema().model_dump_json() != identity["schema"]:
            raise ValueError("source schema changed")
        if table.metadata.format_version != 2:
            raise ValueError("only Iceberg format v2 is supported")
        return table

    @staticmethod
    def ancestor(table, old, new):
        if old == new:
            return
        seen = set()
        while new is not None and new != old:
            if new in seen:
                raise ValueError("cyclic snapshot ancestry")
            seen.add(new)
            snapshot = table.snapshot_by_id(new)
            if snapshot is None:
                raise ValueError("required historical snapshot is missing")
            new = snapshot.parent_snapshot_id
        if new != old:
            raise ValueError("snapshot is not a descendant of the committed source version")

    def tasks(self, name, snapshot):
        table = self.table(name)
        head = table.current_snapshot()
        self.ancestor(table, snapshot, head.snapshot_id if head else None)
        if snapshot is None:
            return []
        if table.snapshot_by_id(snapshot) is None:
            raise ValueError("required historical snapshot is missing")
        # Inspect all manifests: unknown delete encodings must not be ignored by scan planning.
        target = table.snapshot_by_id(snapshot)
        for manifest in target.manifests(table.io):
            if int(manifest.content) != 0:
                raise ValueError("unsupported Iceberg delete manifest")
        tasks = list(table.scan(snapshot_id=snapshot).plan_files())
        if any(task.delete_files or int(task.file.content) != 0 for task in tasks):
            raise ValueError("unsupported Iceberg delete file")
        for task in tasks:
            self.local_path(task.file.file_path)
        return tasks

    def local_path(self, uri):
        parsed = urlparse(uri)
        if parsed.scheme not in {"", "file"} or parsed.netloc:
            raise ValueError("verification source requires local files")
        path = Path(unquote(parsed.path)).resolve()
        if not path.is_relative_to(self.root / "warehouse"):
            raise ValueError("source file leaves the verification warehouse")
        return path

    def scan_rows(self, table, snapshot):
        if snapshot is None:
            return []
        return (
            row
            for batch in table.scan(snapshot_id=snapshot)
            .to_arrow()
            .to_batches(max_chunksize=self.batch_size)
            for row in batch.to_pylist()
        )

    def read(self, vector):
        if set(vector) != set(self.workload.catalog):
            raise ValueError("snapshot vector differs from source catalog")
        result = {}
        for name, snapshot in vector.items():
            self.tasks(name, snapshot)
            rows = self.scan_rows(self.table(name), snapshot)
            result[name] = Counter(
                self.workload.row(name, [row[c] for c in self.workload.catalog[name]])
                for row in rows
            )
        return result

    def delta(self, previous, target, mode):
        start = time.perf_counter()
        metrics = {"mode": mode, "files_read": 0, "read_bytes": 0}
        changes = {}
        for name in self.workload.catalog:
            table = self.table(name)
            self.ancestor(table, previous[name], target[name])
            before = {task.file.file_path: task for task in self.tasks(name, previous[name])}
            after = {task.file.file_path: task for task in self.tasks(name, target[name])}
            if mode == "snapshot":
                old, new = {}, {}
                # Read each pinned snapshot through PyIceberg, independently of the file path.
                for snapshot, result in ((previous[name], old), (target[name], new)):
                    rows = self.scan_rows(table, snapshot)
                    result.update(
                        Counter(
                            self.workload.row(name, [row[c] for c in self.workload.catalog[name]])
                            for row in rows
                        )
                    )
                metrics["files_read"] += len(before) + len(after)
                # PyIceberg does not expose physical read counters here.
                metrics["read_bytes"] = None
                changes[name] = difference(new, old)
            elif mode == "files":
                counts = Counter()
                for paths, tasks, sign in (
                    (after.keys() - before.keys(), after, 1),
                    (before.keys() - after.keys(), before, -1),
                ):
                    for uri in sorted(paths):
                        raw = self.local_path(uri).read_bytes()
                        metrics["read_bytes"] += len(raw)
                        metrics["files_read"] += 1
                        batches = pq.ParquetFile(pa.BufferReader(raw)).iter_batches(
                            batch_size=self.batch_size, columns=self.workload.catalog[name]
                        )
                        for row in (row for batch in batches for row in batch.to_pylist()):
                            counts[
                                self.workload.row(
                                    name, [row[c] for c in self.workload.catalog[name]]
                                )
                            ] += sign
                changes[name] = {row: weight for row, weight in counts.items() if weight}
            else:
                raise ValueError("read_mode must be snapshot or files")
        metrics["extraction_ms"] = 1000 * (time.perf_counter() - start)
        metrics["delta_sha256"] = digest({name: entries(value) for name, value in changes.items()})
        return changes, metrics
