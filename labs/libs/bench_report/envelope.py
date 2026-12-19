"""Builders and strict validators for the bench-report-v1 (1.0 / 1.1) JSON contract."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .runtime import iso_now, write_json_atomic

SCHEMA_VERSION: str = "1.0"
SCHEMA_VERSION_V1_1: str = "1.1"
SUPPORTED_SCHEMA_VERSIONS: frozenset[str] = frozenset({SCHEMA_VERSION, SCHEMA_VERSION_V1_1})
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
        "run",
        "metric_specs",
        "artifacts",
    }
)
REQUIRED_ENV_KEYS: tuple[str, ...] = ("os", "cpu", "git_sha")
ALLOWED_RUN_KEYS: frozenset[str] = frozenset(
    {"run_id", "git_branch", "git_dirty", "command", "tags", "duration_s", "status"}
)
ALLOWED_RUN_STATUSES: frozenset[str] = frozenset({"ok", "warn", "failed", "partial"})
ALLOWED_METRIC_SPEC_KEYS: frozenset[str] = frozenset(
    {"unit", "direction", "warn_pct", "fail_pct", "kind"}
)
ALLOWED_DIRECTIONS: frozenset[str] = frozenset({"lower_is_better", "higher_is_better", "info"})
ALLOWED_METRIC_KINDS: frozenset[str] = frozenset(
    {"throughput", "latency", "memory", "accuracy", "counter", "ratio", "other"}
)
ALLOWED_ARTIFACT_KEYS: frozenset[str] = frozenset(
    {"kind", "path", "sha256", "bytes", "description"}
)


def _require_non_empty_str(value: Any, field_path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_path} must be a non-empty string")
    return value


def _require_non_negative_number(value: Any, field_path: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_path} must be a non-negative finite number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{field_path} must be a finite number")
    if value < 0:
        raise ValueError(f"{field_path} must be >= 0")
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


def _validate_run(run: Any) -> dict[str, Any]:
    if not isinstance(run, Mapping):
        raise ValueError("run must be an object")
    extra = sorted(set(run.keys()) - ALLOWED_RUN_KEYS)
    if extra:
        raise ValueError(f"run has unknown keys: {', '.join(extra)}")
    cleaned: dict[str, Any] = {}
    for key in ("run_id", "git_branch", "command"):
        if key in run and run[key] is not None:
            cleaned[key] = _require_non_empty_str(run[key], f"run.{key}")
    if "git_dirty" in run and run["git_dirty"] is not None:
        if not isinstance(run["git_dirty"], bool):
            raise ValueError("run.git_dirty must be a boolean")
        cleaned["git_dirty"] = run["git_dirty"]
    if "tags" in run and run["tags"] is not None:
        tags = run["tags"]
        if not isinstance(tags, list) or not all(
            isinstance(tag, str) and tag.strip() for tag in tags
        ):
            raise ValueError("run.tags must be a list of non-empty strings")
        cleaned["tags"] = list(tags)
    if "duration_s" in run and run["duration_s"] is not None:
        cleaned["duration_s"] = _require_non_negative_number(run["duration_s"], "run.duration_s")
    if "status" in run and run["status"] is not None:
        status = _require_non_empty_str(run["status"], "run.status")
        if status not in ALLOWED_RUN_STATUSES:
            raise ValueError(f"run.status must be one of {sorted(ALLOWED_RUN_STATUSES)}")
        cleaned["status"] = status
    return cleaned


def _validate_metric_specs(metric_specs: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(metric_specs, Mapping):
        raise ValueError("metric_specs must be an object")
    cleaned: dict[str, dict[str, Any]] = {}
    for metric_name, spec in metric_specs.items():
        if not isinstance(metric_name, str) or not metric_name.strip():
            raise ValueError("metric_specs keys must be non-empty strings")
        spec_path = f"metric_specs.{metric_name}"
        if not isinstance(spec, Mapping):
            raise ValueError(f"{spec_path} must be an object")
        extra = sorted(set(spec.keys()) - ALLOWED_METRIC_SPEC_KEYS)
        if extra:
            raise ValueError(f"{spec_path} has unknown keys: {', '.join(extra)}")
        direction = _require_non_empty_str(spec.get("direction"), f"{spec_path}.direction")
        if direction not in ALLOWED_DIRECTIONS:
            raise ValueError(f"{spec_path}.direction must be one of {sorted(ALLOWED_DIRECTIONS)}")
        entry: dict[str, Any] = {"direction": direction}
        if "unit" in spec and spec["unit"] is not None:
            if not isinstance(spec["unit"], str):
                raise ValueError(f"{spec_path}.unit must be a string")
            entry["unit"] = spec["unit"]
        if "warn_pct" in spec and spec["warn_pct"] is not None:
            entry["warn_pct"] = _require_non_negative_number(
                spec["warn_pct"], f"{spec_path}.warn_pct"
            )
        if "fail_pct" in spec and spec["fail_pct"] is not None:
            entry["fail_pct"] = _require_non_negative_number(
                spec["fail_pct"], f"{spec_path}.fail_pct"
            )
        if "kind" in spec and spec["kind"] is not None:
            kind = _require_non_empty_str(spec["kind"], f"{spec_path}.kind")
            if kind not in ALLOWED_METRIC_KINDS:
                raise ValueError(f"{spec_path}.kind must be one of {sorted(ALLOWED_METRIC_KINDS)}")
            entry["kind"] = kind
        cleaned[metric_name] = entry
    return cleaned


def _validate_artifacts(artifacts: Any) -> list[dict[str, Any]]:
    if not isinstance(artifacts, list):
        raise ValueError("artifacts must be a list")
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(artifacts):
        art_path = f"artifacts[{idx}]"
        if not isinstance(item, Mapping):
            raise ValueError(f"{art_path} must be an object")
        extra = sorted(set(item.keys()) - ALLOWED_ARTIFACT_KEYS)
        if extra:
            raise ValueError(f"{art_path} has unknown keys: {', '.join(extra)}")
        entry: dict[str, Any] = {
            "kind": _require_non_empty_str(item.get("kind"), f"{art_path}.kind"),
            "path": _require_non_empty_str(item.get("path"), f"{art_path}.path"),
        }
        if "sha256" in item and item["sha256"] is not None:
            entry["sha256"] = _require_non_empty_str(item["sha256"], f"{art_path}.sha256")
        if "bytes" in item and item["bytes"] is not None:
            raw_bytes = item["bytes"]
            if isinstance(raw_bytes, bool) or not isinstance(raw_bytes, int) or raw_bytes < 0:
                raise ValueError(f"{art_path}.bytes must be a non-negative integer")
            entry["bytes"] = raw_bytes
        if "description" in item and item["description"] is not None:
            if not isinstance(item["description"], str):
                raise ValueError(f"{art_path}.description must be a string")
            entry["description"] = item["description"]
        cleaned.append(entry)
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


def make_metric_spec(
    *,
    direction: str,
    unit: str | None = None,
    warn_pct: float | None = None,
    fail_pct: float | None = None,
    kind: str | None = None,
) -> dict[str, Any]:
    """Create a validated metric_specs entry."""
    spec: dict[str, Any] = {"direction": direction}
    if unit is not None:
        spec["unit"] = unit
    if warn_pct is not None:
        spec["warn_pct"] = warn_pct
    if fail_pct is not None:
        spec["fail_pct"] = fail_pct
    if kind is not None:
        spec["kind"] = kind
    return _validate_metric_specs({"metric": spec})["metric"]


def make_artifact(
    *,
    kind: str,
    path: str,
    sha256: str | None = None,
    size_bytes: int | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Create a validated artifacts entry."""
    item: dict[str, Any] = {"kind": kind, "path": path}
    if sha256 is not None:
        item["sha256"] = sha256
    if size_bytes is not None:
        item["bytes"] = size_bytes
    if description is not None:
        item["description"] = description
    return _validate_artifacts([item])[0]


def make_run_info(
    *,
    run_id: str | None = None,
    git_branch: str | None = None,
    git_dirty: bool | None = None,
    command: str | None = None,
    tags: Sequence[str] | None = None,
    duration_s: float | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Create a validated run provenance block."""
    raw: dict[str, Any] = {}
    if run_id is not None:
        raw["run_id"] = run_id
    if git_branch is not None:
        raw["git_branch"] = git_branch
    if git_dirty is not None:
        raw["git_dirty"] = git_dirty
    if command is not None:
        raw["command"] = command
    if tags is not None:
        raw["tags"] = list(tags)
    if duration_s is not None:
        raw["duration_s"] = duration_s
    if status is not None:
        raw["status"] = status
    return _validate_run(raw)


def _raise_invalid_row(index: int) -> dict[str, Any]:
    raise ValueError(f"section.rows[{index}] must be a mapping with 'label' and 'metrics'")


def validate_report(payload: Mapping[str, Any]) -> None:
    """Validate a mapping against the bench-report-v1 (1.0/1.1) JSON contract."""
    if not isinstance(payload, Mapping):
        raise ValueError("report payload must be a JSON object")

    unknown = sorted(set(payload.keys()) - ALLOWED_TOP_LEVEL_KEYS)
    if unknown:
        raise ValueError(f"unknown top-level keys: {', '.join(unknown)}")

    if payload.get("schema_version") not in SUPPORTED_SCHEMA_VERSIONS:
        raise ValueError(f"schema_version must be one of {sorted(SUPPORTED_SCHEMA_VERSIONS)}")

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
    if "run" in payload:
        _validate_run(payload["run"])
    if "metric_specs" in payload:
        _validate_metric_specs(payload["metric_specs"])
    if "artifacts" in payload:
        _validate_artifacts(payload["artifacts"])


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
    run: Mapping[str, Any] | None = None,
    metric_specs: Mapping[str, Mapping[str, Any]] | None = None,
    artifacts: Sequence[Mapping[str, Any]] | None = None,
    schema_version: str = SCHEMA_VERSION,
) -> dict[str, Any]:
    """Construct and strictly validate a bench-report-v1 JSON envelope."""
    payload: dict[str, Any] = {
        "schema_version": schema_version,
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
    if run is not None:
        payload["run"] = _validate_run(run)
    if metric_specs is not None:
        payload["metric_specs"] = _validate_metric_specs(metric_specs)
    if artifacts is not None:
        payload["artifacts"] = _validate_artifacts(list(artifacts))
    validate_report(payload)
    return payload


def write_report(path: Path, payload: Mapping[str, Any]) -> Path:
    """Validate and atomically write a bench-report-v1 JSON report to disk."""
    validate_report(payload)
    return write_json_atomic(path, payload, allow_nan=False)
