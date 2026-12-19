"""SQLite schema creation and v1 -> v2 migration."""

from __future__ import annotations

import sqlite3

CURRENT_VERSION = 2


def init_v1_schema(conn: sqlite3.Connection) -> None:
    """Helper creating legacy v1 schema (used by tests and legacy DB fixtures)."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS usage_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            namespace TEXT NOT NULL,
            model TEXT NOT NULL,
            input_tokens INTEGER NOT NULL,
            output_tokens INTEGER NOT NULL,
            latency_ms REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'ok'
        );
        INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', '1');
        """
    )


def get_schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='meta'"
    ).fetchone()
    if row is None:
        return 0
    ver = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    return int(ver[0]) if ver else 0


def migrate(conn: sqlite3.Connection) -> int:
    """Ensure database is initialized and migrated to ``CURRENT_VERSION``."""
    ver = get_schema_version(conn)
    if ver == 0:
        conn.executescript(
            """
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE usage_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                namespace TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                cached_input_tokens INTEGER NOT NULL DEFAULT 0,
                latency_ms REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'ok',
                idempotency_key TEXT
            );
            INSERT INTO meta(key, value) VALUES ('schema_version', '2');
            """
        )
        # BUG 1: forgets UNIQUE index on idempotency_key for fresh DB!
        return CURRENT_VERSION

    if ver == 1:
        # BUG 2: bumps schema_version BEFORE adding columns and forgets UNIQUE index!
        conn.execute("UPDATE meta SET value='2' WHERE key='schema_version'")
        conn.commit()
        cols = {r[1] for r in conn.execute("PRAGMA table_info(usage_events)").fetchall()}
        if "cached_input_tokens" not in cols:
            conn.execute(
                "ALTER TABLE usage_events ADD COLUMN cached_input_tokens INTEGER NOT NULL DEFAULT 0"
            )
        if "idempotency_key" not in cols:
            conn.execute("ALTER TABLE usage_events ADD COLUMN idempotency_key TEXT")
        conn.commit()
        return CURRENT_VERSION

    return ver
