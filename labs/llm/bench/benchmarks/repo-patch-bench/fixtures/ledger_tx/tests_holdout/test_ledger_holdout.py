import sqlite3

import pytest
from ledger_tx.aggregator import summarize_by_model
from ledger_tx.ledger import UsageEvent, record_batch
from ledger_tx.schema import get_schema_version, init_v1_schema, migrate


def test_negative_tokens_rolls_back_entire_batch() -> None:
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    record_batch(conn, [UsageEvent("ns", "m1", 10, 5, 12.0, idempotency_key="seed")])

    with pytest.raises(ValueError):
        record_batch(
            conn,
            [
                UsageEvent("ns", "m1", 20, 5, 15.0, idempotency_key="good-1"),
                UsageEvent("ns", "m1", -5, 5, 15.0, idempotency_key="bad-neg"),
            ],
            on_duplicate="skip",
        )
    assert conn.execute("SELECT COUNT(*) FROM usage_events").fetchone()[0] == 1


def test_null_idempotency_keys_allowed_multiple_times() -> None:
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    ins, sk = record_batch(
        conn,
        [
            UsageEvent("ns", "m1", 10, 5, 10.0, idempotency_key=None),
            UsageEvent("ns", "m1", 10, 5, 12.0, idempotency_key=None),
        ],
        on_duplicate="error",
    )
    assert (ins, sk) == (2, 0)


def test_v1_upgrade_preserves_legacy_rows_and_idempotency() -> None:
    conn = sqlite3.connect(":memory:")
    init_v1_schema(conn)
    conn.execute(
        "INSERT INTO usage_events(namespace, model, input_tokens, output_tokens, latency_ms, status) "
        "VALUES ('legacy', 'm0', 100, 10, 55.0, 'ok')"
    )
    conn.commit()
    assert migrate(conn) == 2
    assert get_schema_version(conn) == 2
    # Idempotent second migrate call
    assert migrate(conn) == 2
    ins, sk = record_batch(
        conn,
        [
            UsageEvent(
                "legacy", "m0", 200, 20, 60.0, cached_input_tokens=150, idempotency_key="u1"
            ),
            UsageEvent(
                "legacy", "m0", 200, 20, 60.0, cached_input_tokens=150, idempotency_key="u1"
            ),
        ],
        on_duplicate="skip",
    )
    assert (ins, sk) == (1, 1)
    assert conn.execute("SELECT COUNT(*) FROM usage_events").fetchone()[0] == 2


def test_aggregator_zero_input_and_error_latency_exclusion() -> None:
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    record_batch(
        conn,
        [
            UsageEvent("ns1", "m-err-only", 0, 0, 9999.0, status="error"),
            UsageEvent("ns1", "m-mix", 100, 20, 100.0, cached_input_tokens=80, status="ok"),
            UsageEvent("ns1", "m-mix", 100, 20, 120.0, cached_input_tokens=20, status="ok"),
            UsageEvent("ns1", "m-mix", 0, 0, 9500.0, status="error"),
            UsageEvent("ns2", "m-mix", 500, 50, 900.0, status="ok"),
        ],
    )
    summary = summarize_by_model(conn, namespace="ns1")
    assert set(summary.keys()) == {"m-err-only", "m-mix"}
    assert summary["m-err-only"]["cache_hit_ratio"] == 0.0
    assert summary["m-err-only"]["p95_latency_ms"] == 0.0
    assert summary["m-err-only"]["error_count"] == 1

    assert summary["m-mix"]["total_requests"] == 3
    assert summary["m-mix"]["error_count"] == 1
    assert summary["m-mix"]["cache_hit_ratio"] == 0.5
    assert summary["m-mix"]["p95_latency_ms"] == 120.0
