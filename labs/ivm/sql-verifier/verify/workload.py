"""Strict finite, typed, signed-multiset input and deterministic evidence encoding."""

import hashlib
import json
import re
from collections import Counter
from datetime import date

from ..core.typed_values import arrow_type, decimal_spec, decimal_value, json_scalar
from ..duckdb_frontend import integer


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
            default=json_scalar,
        ).encode()
    ).hexdigest()


def entries(value):
    return sorted(
        ({"row": list(row), "weight": weight} for row, weight in value.items() if weight),
        key=lambda item: json.dumps(item["row"], ensure_ascii=False, default=json_scalar),
    )


def difference(new, old):
    result = Counter(new)
    result.subtract(old)
    return {row: weight for row, weight in result.items() if weight}


def apply(state, delta):
    result = Counter(state)
    result.update(delta)
    if any(count < 0 for count in result.values()):
        raise ValueError("source retraction exceeds existing multiplicity")
    return {row: count for row, count in result.items() if count}


class Workload:
    def __init__(self, data):
        if not isinstance(data, dict):
            raise ValueError("workload must be an object")
        self.catalog = data.get("catalog")
        if not isinstance(self.catalog, dict) or not self.catalog:
            raise ValueError("catalog must be a nonempty mapping")
        for table, columns in self.catalog.items():
            if not isinstance(columns, list) or not columns or len(set(columns)) != len(columns):
                raise ValueError("catalog columns must be nonempty and unique")
            if any(
                not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name)
                for name in [table, *columns]
            ):
                raise ValueError("source identifiers must be lowercase ASCII identifiers")
        declarations = data.get("types", {})
        if not isinstance(declarations, dict) or set(declarations) - set(self.catalog):
            raise ValueError("types references unknown tables")
        aliases = {"INTEGER": "BIGINT", "TEXT": "VARCHAR"}
        self.types = {}
        for table, columns in self.catalog.items():
            kinds = declarations.get(table, ["BIGINT"] * len(columns))
            if not isinstance(kinds, list) or len(kinds) != len(columns):
                raise ValueError("declared type count differs from column count")
            kinds = [aliases.get(kind, kind) for kind in kinds]
            for kind in kinds:
                arrow_type(kind)
                if kind not in {"BIGINT", "VARCHAR", "BOOLEAN", "DATE"} and not decimal_spec(kind):
                    raise ValueError("unsupported source declared type: " + kind)
            self.types[table] = dict(zip(columns, kinds))
        epochs = data.get("epochs", [])
        if not isinstance(epochs, list):
            raise ValueError("epochs must be a list")
        self.deltas = [self.changes(data.get("initial", {}), initial=True)]
        self.deltas.extend(self.changes(epoch) for epoch in epochs)
        state = {name: {} for name in self.catalog}
        self.states = []
        for delta in self.deltas:
            state = {name: apply(state[name], delta.get(name, {})) for name in self.catalog}
            self.states.append(state)
        self.identity = digest(
            {
                "catalog": self.catalog,
                "types": self.types,
                "deltas": [
                    {name: entries(bag) for name, bag in delta.items()} for delta in self.deltas
                ],
            }
        )

    def row(self, table, row):
        if not isinstance(row, (list, tuple)) or len(row) != len(self.catalog[table]):
            raise ValueError("row column count differs from catalog")
        normalized = []
        for value, kind in zip(row, self.types[table].values()):
            if value is None:
                normalized.append(None)
                continue
            if decimal_spec(kind):
                normalized.append(decimal_value(value, kind))
                continue
            if kind == "DATE":
                if isinstance(value, str):
                    value = date.fromisoformat(value)
                if type(value) is not date:
                    raise ValueError("DATE requires an ISO date")
                normalized.append(value)
                continue
            expected = {"BIGINT": int, "VARCHAR": str, "BOOLEAN": bool}[kind]
            if type(value) is not expected:
                raise ValueError("row does not match declared type " + kind)
            if kind == "BIGINT":
                integer(value)
            normalized.append(value)
        return tuple(normalized)

    def changes(self, changes, initial=False):
        if not isinstance(changes, dict) or set(changes) - set(self.catalog):
            raise ValueError("epoch/initial references unknown tables")
        result = {}
        for table, values in changes.items():
            if not isinstance(values, list):
                raise ValueError("table updates must be a list")
            counts = Counter()
            for entry in values:
                if initial:
                    row, weight = entry, 1
                else:
                    if not isinstance(entry, dict) or set(entry) != {"row", "weight"}:
                        raise ValueError("update requires row and weight")
                    row, weight = entry["row"], entry["weight"]
                    if type(weight) is not int:
                        raise ValueError("weight must be an integer, not bool")
                counts[self.row(table, row)] += weight
            result[table] = {row: weight for row, weight in counts.items() if weight}
        return result
