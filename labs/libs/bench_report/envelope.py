"""Builders and strict validators for the bench-report-v1 JSON contract."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .runtime import iso_now, write_json_atomic

SCHEMA_VERSION: str = "1.0"
ScalarValue = str | int | float | bool

ALLOWED_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "lab",
        "title",
        "seed",
        "env",
        "summary",
        "sections",
        "generated_at",
        "suite",
        "notes",
        "metadata",
    }
)
REQUIRED_ENV_KEYS: tuple[str, ...] = ("os", "cpu", "git_sha")


def _require_non_empty_str(value: Any, field_path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_path} must be a non-empty string")
    return value


def _validate_scalar(value: Any, field_path: str) -> ScalarValue:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field_path} must be a finite number")
        return value
    if isinstance(value, str):
        return value
    raise ValueError(
        f"{field_path} must be a string, finite number, or boolean, got {type(value).__name__}"
    )


def _validate_scalar_mapping(
    mapping: Any,
    field_path: str,
    *,
    drop_none: bool = False,
) -> dict[str, ScalarValue]:
    if not isinstance(mapping, Mapping):
        raise ValueError(f"{field_path} must be a mapping")
    cleaned: dict[str, ScalarValue] = {}
    for key, value in mapping.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"{field_path} keys must be non-empty strings")
        if value is None and drop_none:
            continue
        cleaned[key] = _validate_scalar(value, f"{field_path}.{key}")
    return cleaned


def make_row(label: str, metrics: Mapping[str, Any]) -> dict[str, Any]:
    """Create a validated bench-report-v1 metric row (omitting None entries)."""
    return {
        "label": _require_non_empty_str(label, "row.label"),
        "metrics": _validate_scalar_mapping(metrics, "row.metrics", drop_none=True),
    }


def make_section(heading: str, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Create a validated bench-report-v1 section."""
    validated_rows = [
        make_row(row["label"], row["metrics"])
        if isinstance(row, Mapping) and "label" in row and "metrics" in row
        else (_raise_invalid_row(index))
        for index, row in enumerate(rows)
    ]
    return {
        "heading": _require_non_empty_str(heading, "section.heading"),
        "rows": validated_rows,
    }


def _raise_invalid_row(index: int) -> dict[str, Any]:
    raise ValueError(f"section.rows[{index}] must be a mapping with 'label' and 'metrics'")


def validate_report(payload: Mapping[str, Any]) -> None:
    """Validate a mapping against the bench-report-v1 JSON contract."""
    if not isinstance(payload, Mapping):
        raise ValueError("report payload must be a JSON object")

    unknown = sorted(set(payload.keys()) - ALLOWED_TOP_LEVEL_KEYS)
    if unknown:
        raise ValueError(f"unknown top-level keys: {', '.join(unknown)}")

    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f'schema_version must be "{SCHEMA_VERSION}"')

    _require_non_empty_str(payload.get("lab"), "lab")
    _require_non_empty_str(payload.get("title"), "title")

    seed = payload.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")

    env = payload.get("env")
    if not isinstance(env, Mapping):
        raise ValueError("env must be an object")
    for key in REQUIRED_ENV_KEYS:
        _require_non_empty_str(env.get(key), f"env.{key}")
    for key, value in env.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("env keys must be non-empty strings")
        if value is not None:
            _validate_scalar(value, f"env.{key}")

    _validate_scalar_mapping(payload.get("summary"), "summary")

    sections = payload.get("sections")
    if not isinstance(sections, list):
        raise ValueError("sections must be a list")
    for sec_idx, section in enumerate(sections):
        sec_path = f"sections[{sec_idx}]"
        if not isinstance(section, Mapping):
            raise ValueError(f"{sec_path} must be an object")
        extra_sec = sorted(set(section.keys()) - {"heading", "rows"})
        if extra_sec:
            raise ValueError(f"{sec_path} has unknown keys: {', '.join(extra_sec)}")
        _require_non_empty_str(section.get("heading"), f"{sec_path}.heading")
        rows = section.get("rows")
        if not isinstance(rows, list):
            raise ValueError(f"{sec_path}.rows must be a list")
        for row_idx, row in enumerate(rows):
            row_path = f"{sec_path}.rows[{row_idx}]"
            if not isinstance(row, Mapping):
                raise ValueError(f"{row_path} must be an object")
            extra_row = sorted(set(row.keys()) - {"label", "metrics"})
            if extra_row:
                raise ValueError(f"{row_path} has unknown keys: {', '.join(extra_row)}")
            _require_non_empty_str(row.get("label"), f"{row_path}.label")
            _validate_scalar_mapping(row.get("metrics"), f"{row_path}.metrics")

    if "generated_at" in payload:
        _require_non_empty_str(payload["generated_at"], "generated_at")
    if "suite" in payload:
        _require_non_empty_str(payload["suite"], "suite")
    if "notes" in payload:
        notes = payload["notes"]
        if not isinstance(notes, list) or not all(isinstance(item, str) for item in notes):
            raise ValueError("notes must be a list of strings")
    if "metadata" in payload and not isinstance(payload["metadata"], Mapping):
        raise ValueError("metadata must be an object")


def build_report(
    *,
    lab: str,
    title: str,
    seed: int,
    env: Mapping[str, Any],
    summary: Mapping[str, Any],
    sections: Sequence[Mapping[str, Any]],
    generated_at: str | None = None,
    suite: str | None = None,
    notes: Sequence[str] | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct and strictly validate a bench-report-v1 JSON envelope."""
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "lab": lab,
        "title": title,
        "seed": seed,
        "env": dict(env),
        "summary": _validate_scalar_mapping(summary, "summary", drop_none=True),
        "sections": [
            {
                "heading": section["heading"],
                "rows": [
                    {
                        "label": row["label"],
                        "metrics": _validate_scalar_mapping(
                            row["metrics"],
                            f"sections[{sec_idx}].rows[{row_idx}].metrics",
                            drop_none=True,
                        ),
                    }
                    for row_idx, row in enumerate(section["rows"])
                ],
            }
            for sec_idx, section in enumerate(sections)
        ],
        "generated_at": generated_at or iso_now(),
    }
    if suite is not None:
        payload["suite"] = suite
    if notes is not None:
        payload["notes"] = list(notes)
    if metadata is not None:
        payload["metadata"] = dict(metadata)
    validate_report(payload)
    return payload


def write_report(path: Path, payload: Mapping[str, Any]) -> Path:
    """Validate and atomically write a bench-report-v1 JSON report to disk."""
    validate_report(payload)
    return write_json_atomic(path, payload, allow_nan=False)
