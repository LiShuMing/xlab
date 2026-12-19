---
id: db_not_in_null_counterexample
suite: db-algebra-ivm
title: NOT IN vs LEFT JOIN IS NULL under SQL three-valued NULL logic
grader: sql_equivalence
max_tokens: 1536
tags: [sql, null-logic, counterexample]
---

## Prompt

Tables: `a(id INTEGER)`, `b(id INTEGER)` (nullable).
Q1: SELECT id FROM a WHERE id NOT IN (SELECT id FROM b)
Q2: SELECT a.id FROM a LEFT JOIN b ON a.id = b.id WHERE b.id IS NULL

Are Q1 and Q2 equivalent under standard SQL / SQLite semantics? If NOT equivalent, provide minimal `counterexample_tables` with keys `a` and `b` (arrays of `{"id": ...}`, using JSON `null` for SQL NULL) so that running Q1 and Q2 on those exact rows produces different results.

## Oracle

```json
{
  "expected_equivalent": false,
  "ddl": [
    "CREATE TABLE a(id INTEGER)",
    "CREATE TABLE b(id INTEGER)"
  ],
  "table_columns": {
    "a": [
      "id"
    ],
    "b": [
      "id"
    ]
  },
  "q1": "SELECT id FROM a WHERE id NOT IN (SELECT id FROM b)",
  "q2": "SELECT a.id FROM a LEFT JOIN b ON a.id = b.id WHERE b.id IS NULL"
}
```
