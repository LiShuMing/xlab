import sqlite3

import pytest
from ledger_tx.ledger import UsageEvent, record_batch
from ledger_tx.schema import init_v1_schema, migrate


def test_batch_rolls_back_atomically_on_duplicate_error() -> None:
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    record_batch(conn, [UsageEvent("ns", "m1", 100, 20, 50.0, idempotency_key="k1")])

    with pytest.raises(sqlite3.IntegrityError):
        record_batch(
            conn,
            [
                UsageEvent("ns", "m1", 200, 30, 60.0, idempotency_key="k2"),
                UsageEvent("ns", "m1", 100, 20, 50.0, idempotency_key="k1"),
            ],
            on_duplicate="error",
        )
    # k2 must NOT have leaked into the table!
    cnt = conn.execute("SELECT COUNT(*) FROM usage_events").fetchone()[0]
    assert cnt == 1


def test_v1_migration_enforces_unique_idempotency_key() -> None:
    conn = sqlite3.connect(":memory:")
    init_v1_schema(conn)
    assert migrate(conn) == 2
    record_batch(conn, [UsageEvent("ns", "m1", 50, 10, 40.0, idempotency_key="dup-1")])
    with pytest.raises(sqlite3.IntegrityError):
        record_batch(conn, [UsageEvent("ns", "m1", 50, 10, 40.0, idempotency_key="dup-1")])


def test_on_duplicate_skip_mode() -> None:
    conn = sqlite3.connect(":memory:")
    migrate(conn)
    ins, sk = record_batch(
        conn,
        [
            UsageEvent("ns", "m1", 100, 10, 20.0, idempotency_key="k1"),
            UsageEvent("ns", "m1", 100, 10, 20.0, idempotency_key="k1"),
            UsageEvent("ns", "m1", 120, 15, 30.0, idempotency_key="k2"),
        ],
        on_duplicate="skip",
    )
    assert (ins, sk) == (2, 1)
