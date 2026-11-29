"""Single-writer, fsynced, local result publication with immutable Arrow generations."""

import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.ipc as ipc

from ..core.typed_values import arrow_type, json_scalar
from .checkpoint import TRACE_FORMAT
from .workload import digest, entries


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def writer_lock(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".writer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("another writer owns this verification directory") from error
        yield


def read_commit(root):
    root = Path(root)
    path = root / "committed.json"
    if not path.exists():
        return None
    result = json.loads(path.read_text())
    keys = ["result", "report"]
    if "trace" in result:
        keys.append("trace")
    for key in keys:
        name = result[key]
        if not isinstance(name, str) or Path(name).name != name:
            raise ValueError("invalid committed artifact path")
        content = (root / name).read_bytes()
        if hashlib.sha256(content).hexdigest() != result[key + "_sha256"]:
            raise ValueError("committed artifact checksum mismatch")
    return result


def read_trace(root, committed):
    """Read and parse the verified operator trace named by committed.json."""
    if "trace" not in committed:
        raise ValueError("committed manifest has no operator trace checkpoint")
    name = committed["trace"]
    if not isinstance(name, str) or Path(name).name != name:
        raise ValueError("invalid committed trace path")
    raw = (Path(root) / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != committed.get("trace_sha256"):
        raise ValueError("committed trace checksum mismatch")
    return json.loads(raw.decode("utf-8"))


def result_bag(root, committed):
    with pa.memory_map(str(Path(root) / committed["result"]), "r") as stream:
        rows = ipc.open_file(stream).read_all().to_pylist()
    return {
        tuple(
            int(row[name])
            if committed["types"][name] == "HUGEINT" and row[name] is not None
            else row[name]
            for name in committed["columns"]
        ): row["__weight"]
        for row in rows
    }


def publish(root, identity, vector, types, value, record, fault=lambda phase: None, trace=None):
    root = Path(root)
    commit_id = digest({"identity": identity, "vector": vector, "epoch": record["epoch"]})
    result_name = f"{record['epoch']:05d}-{commit_id}.arrow"
    rows = entries(value)
    arrays = []
    for i, kind in enumerate(types.values()):
        values = [row["row"][i] for row in rows]
        if kind == "HUGEINT":
            values = [Decimal(v) if v is not None else None for v in values]
            dtype = pa.decimal256(39, 0)
        else:
            dtype = arrow_type(kind)
        arrays.append(pa.array(values, type=dtype))
    arrays.append(pa.array([row["weight"] for row in rows], type=pa.int64()))
    table = pa.Table.from_arrays(arrays, names=[*types, "__weight"])
    with (root / result_name).open("wb") as file:
        with ipc.new_file(file, table.schema) as stream:
            stream.write_table(table)
        file.flush()
        os.fsync(file.fileno())
    fault("after_result")
    trace_manifest = {}
    if trace is not None:
        trace_name = f"{record['epoch']:05d}-{commit_id}.trace.json"
        trace_bytes = json.dumps(trace, sort_keys=True, allow_nan=False).encode("utf-8") + b"\n"
        with (root / trace_name).open("wb") as file:
            file.write(trace_bytes)
            file.flush()
            os.fsync(file.fileno())
        fault("after_trace")
        trace_manifest = {
            "trace": trace_name,
            "trace_sha256": hashlib.sha256(trace_bytes).hexdigest(),
            "trace_bytes": len(trace_bytes),
            "trace_format": TRACE_FORMAT,
        }
    report_name = result_name + ".json"
    with (root / report_name).open("w") as file:
        json.dump(record, file, sort_keys=True, allow_nan=False, default=json_scalar)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    manifest = {
        "identity": identity,
        "commit_id": commit_id,
        "epoch": record["epoch"],
        "vector": vector,
        "types": types,
        "columns": list(types),
        "result": result_name,
        "report": report_name,
        "result_sha256": hashlib.sha256((root / result_name).read_bytes()).hexdigest(),
        "report_sha256": hashlib.sha256((root / report_name).read_bytes()).hexdigest(),
        **trace_manifest,
    }
    sync_directory(root)
    pending = root / "committed.pending"
    with pending.open("w") as file:
        json.dump(manifest, file, sort_keys=True)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    fault("before_manifest")
    os.replace(pending, root / "committed.json")
    sync_directory(root)
    fault("after_manifest")
    return manifest
