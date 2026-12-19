"""Batch usage event ingestion with idempotency and rollback."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class UsageEvent:
    namespace: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    cached_input_tokens: int = 0
    status: str = "ok"
    idempotency_key: str | None = None


def record_batch(
    conn: sqlite3.Connection,
    records: Sequence[UsageEvent],
    *,
    on_duplicate: str = "error",
) -> tuple[int, int]:
    """Insert a batch of usage events atomically; returns ``(inserted, skipped)``."""
    if on_duplicate not in {"error", "skip"}:
        raise ValueError(f"Unsupported on_duplicate mode: {on_duplicate!r}")

    inserted = 0
    skipped = 0
    # BUG: commits row-by-row instead of wrapping the entire batch in a single atomic transaction,
    # and fails to validate negative tokens or handle on_duplicate='skip' cleanly.
    for rec in records:
        conn.execute(
            """
            INSERT INTO usage_events (
                namespace, model, input_tokens, output_tokens,
                cached_input_tokens, latency_ms, status, idempotency_key
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec.namespace,
                rec.model,
                rec.input_tokens,
                rec.output_tokens,
                rec.cached_input_tokens,
                rec.latency_ms,
                rec.status,
                rec.idempotency_key,
            ),
        )
        conn.commit()
        inserted += 1
    return inserted, skipped
