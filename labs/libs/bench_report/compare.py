"""Regression diff engine for bench-report-v1 (1.0 / 1.1) envelopes."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .envelope import validate_report

_LOWER_IS_BETTER_TOKENS: tuple[str, ...] = (
    "_ns",
    "_us",
    "_ms",
    "_sec",
    "_s",
    "ns_per_op",
    "latency",
    "time",
    "duration",
    "bytes",
    "rss",
    "pss",
    "mem",
    "error",
    "err",
    "miss",
    "drop",
    "probe",
    "rehash",
    "alloc",
    "cost",
    "spread_pct",
    "cv_pct",
    "iqr",
    "frag",
)
_HIGHER_IS_BETTER_TOKENS: tuple[str, ...] = (
    "ops_per_sec",
    "mops",
    "qps",
    "rps",
    "tps",
    "tok_s",
    "tokens_per_second",
    "throughput",
    "hit_rate",
    "hit_ratio",
    "gb_s",
    "gflops",
    "tflops",
    "speedup",
    "goodput",
    "accuracy",
    "pass_rate",
    "recall",
    "fairness",
)


@dataclass(frozen=True)
class MetricDelta:
    """Comparison result for a single `(section, label, metric)` numeric entry."""

    section: str
    label: str
    metric: str
    baseline: float
    candidate: float
    delta: float
    delta_pct: float | None
    direction: str
    status: str  # improved | unchanged | warn | regressed | info
    warn_pct: float
    fail_pct: float


@dataclass(frozen=True)
class ReportDiff:
    """Structured regression comparison between two bench-report-v1 reports."""

    lab: str
    baseline_git_sha: str
    candidate_git_sha: str
    baseline_host_fingerprint: str
    candidate_host_fingerprint: str
    host_mismatch: bool
    status: str  # OK | WARN | REGRESS
    deltas: tuple[MetricDelta, ...]
    counts: Mapping[str, int]
    notes: tuple[str, ...]


def infer_direction(metric_key: str, metric_specs: Mapping[str, Mapping[str, Any]] | None) -> str:
    """Resolve metric optimization direction from metric_specs or canonical key tokens."""
    if metric_specs and metric_key in metric_specs:
        direction = metric_specs[metric_key].get("direction")
        if isinstance(direction, str):
            return direction
    low = metric_key.lower()
    if any(tok in low for tok in _HIGHER_IS_BETTER_TOKENS):
        return "higher_is_better"
    if any(tok in low for tok in _LOWER_IS_BETTER_TOKENS):
        return "lower_is_better"
    return "info"


def _host_key(report: Mapping[str, Any]) -> str:
    env = report.get("env")
    if isinstance(env, Mapping):
        fp = env.get("host_fingerprint")
        if isinstance(fp, str) and fp.strip():
            return fp.strip()
        return f"{env.get('os', 'unknown')}|{env.get('cpu', 'unknown')}"
    return "unknown"


def _index_rows(
    report: Mapping[str, Any],
) -> dict[tuple[str, str], Mapping[str, Any]]:
    indexed: dict[tuple[str, str], Mapping[str, Any]] = {}
    for section in report.get("sections", ()):
        heading = str(section["heading"])
        for row in section.get("rows", ()):
            indexed[(heading, str(row["label"]))] = row["metrics"]
    return indexed


def _is_numeric(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def diff_reports(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    default_warn_pct: float = 5.0,
    default_fail_pct: float = 15.0,
    ignore_host_mismatch: bool = False,
) -> ReportDiff:
    """Compare two validated bench-report-v1 payloads and classify regressions."""
    validate_report(baseline)
    validate_report(candidate)

    base_host = _host_key(baseline)
    cand_host = _host_key(candidate)
    host_mismatch = base_host != cand_host

    notes: list[str] = []
    if baseline["lab"] != candidate["lab"]:
        notes.append(f"lab mismatch: baseline={baseline['lab']} vs candidate={candidate['lab']}")
    if host_mismatch:
        notes.append(
            f"host_fingerprint mismatch ({base_host} vs {cand_host}); "
            "cross-machine deltas are advisory unless ignore_host_mismatch=True"
        )

    merged_specs: dict[str, Mapping[str, Any]] = {}
    for src in (baseline.get("metric_specs"), candidate.get("metric_specs")):
        if isinstance(src, Mapping):
            merged_specs.update(src)

    base_rows = _index_rows(baseline)
    cand_rows = _index_rows(candidate)
    deltas: list[MetricDelta] = []
    counts: dict[str, int] = {
        "improved": 0,
        "unchanged": 0,
        "warn": 0,
        "regressed": 0,
        "info": 0,
    }

    for key, cand_metrics in cand_rows.items():
        base_metrics = base_rows.get(key)
        if base_metrics is None:
            continue
        section, label = key
        for metric_name, cand_val in cand_metrics.items():
            base_val = base_metrics.get(metric_name)
            if not (_is_numeric(base_val) and _is_numeric(cand_val)):
                continue
            b = float(base_val)
            c = float(cand_val)
            delta = c - b
            delta_pct: float | None = None if abs(b) < 1e-12 else (delta / abs(b)) * 100.0
            direction = infer_direction(metric_name, merged_specs)
            spec = merged_specs.get(metric_name, {})
            warn_pct = float(spec.get("warn_pct", default_warn_pct))
            fail_pct = float(spec.get("fail_pct", default_fail_pct))

            if direction == "info":
                status = "info"
            elif delta_pct is None:
                if abs(delta) < 1e-12:
                    status = "unchanged"
                elif (direction == "lower_is_better" and delta > 0) or (
                    direction == "higher_is_better" and delta < 0
                ):
                    status = "regressed"
                else:
                    status = "improved"
            else:
                # Positive bad_pct means movement in the worse direction.
                bad_pct = delta_pct if direction == "lower_is_better" else -delta_pct
                if bad_pct >= fail_pct:
                    status = "regressed"
                elif bad_pct >= warn_pct:
                    status = "warn"
                elif bad_pct <= -warn_pct:
                    status = "improved"
                else:
                    status = "unchanged"

            counts[status] += 1
            deltas.append(
                MetricDelta(
                    section=section,
                    label=label,
                    metric=metric_name,
                    baseline=b,
                    candidate=c,
                    delta=delta,
                    delta_pct=delta_pct,
                    direction=direction,
                    status=status,
                    warn_pct=warn_pct,
                    fail_pct=fail_pct,
                )
            )

    if host_mismatch and not ignore_host_mismatch:
        overall = "WARN" if counts["regressed"] == 0 else "WARN"
    elif counts["regressed"] > 0:
        overall = "REGRESS"
    elif counts["warn"] > 0:
        overall = "WARN"
    else:
        overall = "OK"

    return ReportDiff(
        lab=str(candidate["lab"]),
        baseline_git_sha=str(baseline["env"]["git_sha"]),
        candidate_git_sha=str(candidate["env"]["git_sha"]),
        baseline_host_fingerprint=base_host,
        candidate_host_fingerprint=cand_host,
        host_mismatch=host_mismatch,
        status=overall,
        deltas=tuple(deltas),
        counts=counts,
        notes=tuple(notes),
    )


def render_diff_markdown(diff: ReportDiff) -> str:
    """Format a ReportDiff into a concise Markdown regression summary."""
    lines = [
        f"# Benchmark Regression Diff — `{diff.lab}` (`{diff.status}`)",
        "",
        f"- Baseline: `git_sha={diff.baseline_git_sha}` · `host={diff.baseline_host_fingerprint}`",
        f"- Candidate: `git_sha={diff.candidate_git_sha}` · `host={diff.candidate_host_fingerprint}`",
        f"- Counts: improved={diff.counts['improved']}, unchanged={diff.counts['unchanged']}, "
        f"warn={diff.counts['warn']}, regressed={diff.counts['regressed']}, "
        f"info={diff.counts['info']}",
    ]
    for note in diff.notes:
        lines.append(f"- Note: {note}")
    lines.extend(
        [
            "",
            "| Section | Case | Metric | Baseline | Candidate | Delta % | Status |",
            "| --- | --- | --- | ---: | ---: | ---: | --- |",
        ]
    )
    for item in diff.deltas:
        pct_str = "n/a" if item.delta_pct is None else f"{item.delta_pct:+.2f}%"
        lines.append(
            f"| {item.section} | {item.label} | {item.metric} | "
            f"{item.baseline:.4g} | {item.candidate:.4g} | {pct_str} | {item.status} |"
        )
    return "\n".join(lines) + "\n"
