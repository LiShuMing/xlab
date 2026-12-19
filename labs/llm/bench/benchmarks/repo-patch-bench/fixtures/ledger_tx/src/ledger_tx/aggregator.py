"""Per-model usage and latency aggregation."""

from __future__ import annotations

import math
import sqlite3
from typing import Any


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(ordered[idx], 1)


def summarize_by_model(
    conn: sqlite3.Connection,
    *,
    namespace: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Aggregate usage totals, cache hit ratio, errors, and ok-only P95 latency per model."""
    if namespace is None:
        rows = conn.execute(
            "SELECT model, input_tokens, output_tokens, cached_input_tokens, latency_ms, status "
            "FROM usage_events"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT model, input_tokens, output_tokens, cached_input_tokens, latency_ms, status "
            "FROM usage_events WHERE namespace = ?",
            (namespace,),
        ).fetchall()

    grouped: dict[str, list[tuple[Any, ...]]] = {}
    for row in rows:
        grouped.setdefault(str(row[0]), []).append(row)

    result: dict[str, dict[str, Any]] = {}
    for model, items in sorted(grouped.items()):
        total_in = sum(int(r[1]) for r in items)
        total_out = sum(int(r[2]) for r in items)
        total_cached = sum(int(r[3]) for r in items)
        # BUG 1: includes error rows in p95_latency_ms instead of ok-only!
        lats = [float(r[4]) for r in items]
        errors = sum(1 for r in items if str(r[5]) != "ok")
        # BUG 2: ZeroDivisionError when total_in == 0!
        cache_ratio = round(total_cached / total_in, 4)
        result[model] = {
            "total_requests": len(items),
            "error_count": errors,
            "total_input_tokens": total_in,
            "total_output_tokens": total_out,
            "total_cached_tokens": total_cached,
            "cache_hit_ratio": cache_ratio,
            "p95_latency_ms": _p95(lats),
        }
    return result
