---
id: patch_ledger_tx
title: SQLite usage ledger atomic migration, batch rollback & metrics aggregation
fixture: fixtures/ledger_tx
max_turns: 12
max_tokens: 4096
tags: [repo-patch, sqlite, transactions, idempotency]
---

## Prompt
The `ledger_tx` package implements a lightweight SQLite LLM usage ledger across three modules:
- `src/ledger_tx/schema.py` — schema initialization & `v1 -> v2` migration (`migrate`).
- `src/ledger_tx/ledger.py` — batch ingestion (`record_batch`) with idempotency keys and rollback.
- `src/ledger_tx/aggregator.py` — per-model telemetry summary (`summarize_by_model`).

Several invariants are broken (see failing cases in `tests_visible/`):
1. `migrate(conn)` in `schema.py`:
   - Must cleanly support both fresh databases and existing `v1` databases (which lack `cached_input_tokens` and `idempotency_key` columns).
   - Must execute migration DDL + `schema_version` update atomically (no partial version bump), and MUST create a `UNIQUE` index on `idempotency_key` (where `idempotency_key IS NOT NULL`) for both fresh AND migrated `v1` databases!
2. `record_batch(conn, records, *, on_duplicate="error")` in `ledger.py`:
   - Must run the entire batch inside a SINGLE atomic SQLite transaction: if ANY record fails validation (e.g. negative `input_tokens`/`output_tokens` or duplicate `idempotency_key` when `on_duplicate="error"`), the ENTIRE batch must roll back with ZERO partial rows committed!
   - When `on_duplicate="skip"`, records whose `idempotency_key` already exists (either previously committed OR earlier in the same batch!) must be cleanly skipped without raising an error, while valid non-duplicate records in the same batch commit atomically. Returns `(inserted_count, skipped_count)`.
3. `summarize_by_model(conn, *, namespace=None)` in `aggregator.py`:
   - Must group by `model` (filtering by `namespace` when provided).
   - Must compute `cache_hit_ratio = round(total_cached / total_input, 4)` safely (`0.0` when `total_input == 0`, NEVER `ZeroDivisionError`!).
   - Must count rows with `status != "ok"` in `error_count` AND `total_requests`, while computing `p95_latency_ms` strictly over `status == "ok"` rows (or `0.0` if a model has no `"ok"` rows).

Inspect all files under `src/` and `tests_visible/`, patch `src/` only, verify via `run_visible_tests`, and call `submit_patch`.
