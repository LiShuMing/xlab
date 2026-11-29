"""Data-only persistent operator trace encoding and fail-closed restoration.

Traces serialize pure typed scalar data, insertion-ordered bags, keyed join/group
indexes, and retractable aggregate accumulators without pickling callables.
Every header field and circuit node topology entry is validated before injection.
"""

from __future__ import annotations

import heapq
import math
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from ..core import ivm
from ..engine.aggregate_nodes import (
    Accumulator,
    ExtremaAccumulator,
    GroupState,
    RetractableAggregate,
)
from ..engine.backend import NestedLoopDeltaJoin
from ..engine.join_nodes import PredicateJoin

TRACE_FORMAT = "vela-dbsp-trace-v1"
HEADER_FIELDS = (
    "format",
    "identity",
    "commit_id",
    "epoch",
    "vector",
    "sql_sha256",
    "plan",
    "versions",
    "implementation",
)
_SUPPORTED_NODE_TYPES = (
    ivm.Source,
    ivm.Map,
    ivm.Filter,
    ivm.Union,
    ivm.Distinct,
    ivm.SetOp,
    PredicateJoin,
    ivm.Join,
    NestedLoopDeltaJoin,
    ivm.TopK,
    ivm.Group,
    RetractableAggregate,
)


def encode_scalar(value: Any) -> Any:
    """Encode one SQL scalar with unambiguous JSON tags for exact round-trips."""
    if value is None or type(value) is bool or type(value) is int or type(value) is str:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("trace cannot encode nonfinite float")
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("trace cannot encode nonfinite Decimal")
        return {"$decimal": str(value)}
    if type(value) is datetime:
        return {"$datetime": value.isoformat()}
    if type(value) is date:
        return {"$date": value.isoformat()}
    raise TypeError("unsupported trace scalar type: " + type(value).__name__)


def decode_scalar(raw: Any) -> Any:
    """Decode one tagged JSON scalar, validating Decimal/date/float domains."""
    if raw is None or type(raw) is bool or type(raw) is int or type(raw) is str:
        return raw
    if type(raw) is float:
        if not math.isfinite(raw):
            raise ValueError("trace contains nonfinite float")
        return raw
    if isinstance(raw, dict):
        if len(raw) != 1:
            raise ValueError("malformed tagged trace scalar")
        tag, payload = next(iter(raw.items()))
        if type(payload) is not str:
            raise ValueError("tagged trace scalar payload must be a string")
        if tag == "$decimal":
            try:
                value = Decimal(payload)
            except InvalidOperation as error:
                raise ValueError("invalid Decimal in trace") from error
            if not value.is_finite():
                raise ValueError("nonfinite Decimal in trace")
            if len(value.as_tuple().digits) > 100:
                raise ValueError("Decimal exceeds supported precision in trace")
            return value
        if tag == "$date":
            return date.fromisoformat(payload)
        if tag == "$datetime":
            return datetime.fromisoformat(payload)
        raise ValueError("unknown trace scalar tag: " + tag)
    raise ValueError("unsupported JSON value in trace scalar: " + type(raw).__name__)


def encode_key(key: Any) -> Any:
    """Encode a scalar or tuple key (used for row tuples and join/group keys)."""
    if isinstance(key, tuple):
        return [encode_key(item) for item in key]
    return encode_scalar(key)


def decode_key(raw: Any) -> Any:
    """Decode a scalar or tuple key."""
    if isinstance(raw, list):
        return tuple(decode_key(item) for item in raw)
    return decode_scalar(raw)


def _check_weight(weight: Any, allow_negative: bool = True) -> int:
    if type(weight) is not int:
        raise ValueError("trace bag weight must be an integer")
    if weight == 0:
        raise ValueError("trace bag weight must be nonzero")
    if not allow_negative and weight < 0:
        raise ValueError("materialized trace bag cannot contain negative weight")
    return weight


def encode_bag(bag: dict[tuple, int]) -> list[list[Any]]:
    """Encode an insertion-ordered bag as [[row, weight], ...]."""
    return [[encode_key(row), _check_weight(weight)] for row, weight in bag.items()]


def decode_bag(raw: Any, allow_negative: bool = False) -> dict[tuple, int]:
    """Decode a bag preserving exact dictionary insertion order."""
    if not isinstance(raw, list):
        raise ValueError("trace bag must be a list")
    result: dict[tuple, int] = {}
    for entry in raw:
        if not isinstance(entry, list) or len(entry) != 2 or not isinstance(entry[0], list):
            raise ValueError("malformed trace bag entry")
        row = decode_key(entry[0])
        weight = _check_weight(entry[1], allow_negative=allow_negative)
        if row in result:
            raise ValueError("duplicate row key in trace bag")
        result[row] = weight
    return result


def encode_index(index: dict[Any, dict[tuple, int]]) -> list[list[Any]]:
    """Encode a keyed partition map preserving key and bag insertion order."""
    return [[encode_key(key), encode_bag(bag)] for key, bag in index.items()]


def decode_index(raw: Any) -> dict[Any, dict[tuple, int]]:
    """Decode a keyed partition map preserving insertion order."""
    if not isinstance(raw, list):
        raise ValueError("trace index must be a list")
    result: dict[Any, dict[tuple, int]] = {}
    for entry in raw:
        if not isinstance(entry, list) or len(entry) != 2:
            raise ValueError("malformed trace index entry")
        key = decode_key(entry[0])
        if key in result:
            raise ValueError("duplicate key in trace index")
        result[key] = decode_bag(entry[1], allow_negative=False)
    return result


def _encode_accumulator(acc: Accumulator | ExtremaAccumulator) -> dict[str, Any]:
    if isinstance(acc, ExtremaAccumulator):
        return {
            "kind": "extrema",
            "is_max": acc.is_max,
            "counts": [
                [encode_scalar(val), _check_weight(cnt, allow_negative=False)]
                for val, cnt in acc.counts.items()
            ],
        }
    if isinstance(acc, Accumulator):
        return {
            "kind": "exact",
            "count": acc.count,
            "total": encode_scalar(acc.total),
            "values": [
                [encode_scalar(val), _check_weight(cnt, allow_negative=False)]
                for val, cnt in acc.values.items()
            ],
        }
    raise ValueError("unsupported accumulator type: " + type(acc).__name__)


def _decode_accumulator(raw: Any) -> Accumulator | ExtremaAccumulator:
    if not isinstance(raw, dict) or "kind" not in raw:
        raise ValueError("malformed accumulator in trace")
    kind = raw["kind"]
    if kind == "extrema":
        is_max = raw.get("is_max")
        if type(is_max) is not bool or not isinstance(raw.get("counts"), list):
            raise ValueError("malformed extrema accumulator in trace")
        counts = {}
        for item in raw["counts"]:
            if not isinstance(item, list) or len(item) != 2:
                raise ValueError("malformed extrema count entry")
            val = decode_scalar(item[0])
            cnt = _check_weight(item[1], allow_negative=False)
            counts[val] = cnt
        acc = ExtremaAccumulator(is_max=is_max, counts=counts)
        acc.heap = [acc._entry(val) for val in counts]
        heapq.heapify(acc.heap)
        return acc
    if kind == "exact":
        count = raw.get("count")
        if type(count) is not int or count < 0 or not isinstance(raw.get("values"), list):
            raise ValueError("malformed exact accumulator in trace")
        values = {}
        for item in raw["values"]:
            if not isinstance(item, list) or len(item) != 2:
                raise ValueError("malformed DISTINCT value entry")
            val = decode_scalar(item[0])
            cnt = _check_weight(item[1], allow_negative=False)
            values[val] = cnt
        return Accumulator(count=count, total=decode_scalar(raw["total"]), values=values)
    raise ValueError("unknown accumulator kind: " + str(kind))


def dump_circuit(executable) -> dict[str, Any]:
    """Serialize all stateful nodes in topological Circuit.nodes order."""
    nodes = []
    for index, node in enumerate(executable.circuit.nodes):
        if type(node) not in _SUPPORTED_NODE_TYPES:
            raise ValueError(
                "unsupported circuit node for trace checkpoint: " + type(node).__name__
            )
        entry: dict[str, Any] = {
            "index": index,
            "kind": type(node).__name__,
            "state": encode_bag(node.state),
        }
        if isinstance(node, ivm.Join):
            entry["left_index"] = encode_index(node.left_index)
            entry["right_index"] = encode_index(node.right_index)
        elif isinstance(node, NestedLoopDeltaJoin):
            entry["left_trace"] = encode_bag(node.left_trace)
            entry["right_trace"] = encode_bag(node.right_trace)
        elif isinstance(node, ivm.Group):
            entry["groups"] = encode_index(node.groups)
            entry["outputs"] = encode_index(node.outputs)
        elif isinstance(node, RetractableAggregate):
            entry["groups"] = [
                {
                    "key": encode_key(key),
                    "rows": group.rows,
                    "output": None if group.output is None else encode_key(group.output),
                    "values": [_encode_accumulator(acc) for acc in group.values],
                }
                for key, group in node.groups.items()
            ]
        nodes.append(entry)
    return {"nodes": nodes}


def load_circuit(executable, payload: Any) -> None:
    """Validate topology and inject deserialized state into a compiled circuit."""
    if not isinstance(payload, dict) or not isinstance(payload.get("nodes"), list):
        raise ValueError("malformed circuit trace payload")
    entries = payload["nodes"]
    nodes = executable.circuit.nodes
    if len(entries) != len(nodes):
        raise ValueError("trace topology node count differs from compiled circuit")
    for index, (entry, node) in enumerate(zip(entries, nodes)):
        if type(node) not in _SUPPORTED_NODE_TYPES:
            raise ValueError(
                "unsupported circuit node for trace checkpoint: " + type(node).__name__
            )
        if not isinstance(entry, dict) or entry.get("index") != index:
            raise ValueError(f"trace topology index mismatch at node {index}")
        if entry.get("kind") != type(node).__name__:
            raise ValueError(
                f"trace topology kind mismatch at node {index}: "
                f"expected {type(node).__name__}, got {entry.get('kind')}"
            )
        node.state = decode_bag(entry.get("state"), allow_negative=False)
        node.delta = {}
        node.metrics = dict.fromkeys(ivm._COUNTERS, 0)
        if isinstance(node, ivm.Join):
            node.left_index = decode_index(entry.get("left_index"))
            node.right_index = decode_index(entry.get("right_index"))
        elif isinstance(node, NestedLoopDeltaJoin):
            node.left_trace = decode_bag(entry.get("left_trace"), allow_negative=False)
            node.right_trace = decode_bag(entry.get("right_trace"), allow_negative=False)
        elif isinstance(node, ivm.Group):
            node.groups = decode_index(entry.get("groups"))
            node.outputs = decode_index(entry.get("outputs"))
        elif isinstance(node, RetractableAggregate):
            raw_groups = entry.get("groups")
            if not isinstance(raw_groups, list):
                raise ValueError("malformed retractable aggregate groups in trace")
            restored: dict[Any, GroupState] = {}
            for item in raw_groups:
                if not isinstance(item, dict):
                    raise ValueError("malformed retractable group state entry")
                key = decode_key(item.get("key"))
                rows = item.get("rows")
                if type(rows) is not int or rows < 0:
                    raise ValueError("invalid retractable group row count in trace")
                raw_output = item.get("output")
                output = None if raw_output is None else decode_key(raw_output)
                raw_values = item.get("values")
                if not isinstance(raw_values, list) or len(raw_values) != len(node.aggregates):
                    raise ValueError("retractable aggregate slot count mismatch in trace")
                restored[key] = GroupState(
                    rows=rows,
                    values=[_decode_accumulator(acc) for acc in raw_values],
                    output=output,
                )
            node.groups = restored
    executable.circuit.metrics = dict.fromkeys(ivm._COUNTERS, 0)


def dump_verifier_trace(verifier, header: dict[str, Any]) -> dict[str, Any]:
    """Build a complete trace payload for both verifier circuits and baseline."""
    missing = [field for field in HEADER_FIELDS if field not in header]
    if missing:
        raise ValueError("trace header missing fields: " + ", ".join(missing))
    return {
        **{field: header[field] for field in HEADER_FIELDS},
        "previous": encode_bag(dict(verifier.previous)),
        "circuits": {
            name: dump_circuit(executable) for name, executable in verifier.executables.items()
        },
    }


def load_verifier_trace(
    verifier,
    payload: Any,
    expected_header: dict[str, Any],
    committed_bag: dict[tuple, int],
) -> None:
    """Validate trace header, restore both circuits, and verify against Arrow."""
    if not isinstance(payload, dict):
        raise ValueError("trace checkpoint must be a JSON object")
    for field in HEADER_FIELDS:
        if field not in payload:
            raise ValueError(f"trace header missing required field: {field}")
        if payload[field] != expected_header[field]:
            raise ValueError(f"trace header mismatch on field: {field}")
    circuits = payload.get("circuits")
    if not isinstance(circuits, dict) or set(circuits) != set(verifier.executables):
        raise ValueError("trace checkpoint circuit set differs from verifier")
    previous = decode_bag(payload.get("previous"), allow_negative=False)
    for name, executable in verifier.executables.items():
        load_circuit(executable, circuits[name])
    verifier.previous = Counter(previous)
    if verifier.previous != committed_bag:
        raise AssertionError("loaded trace baseline differs from committed Arrow result")
    for name, executable in verifier.executables.items():
        if executable.state != committed_bag:
            raise AssertionError(f"loaded {name} circuit state differs from committed Arrow result")
