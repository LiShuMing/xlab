---
id: db_left_join_pushdown_counterexample
suite: db-algebra-ivm
title: Predicate pushdown from WHERE into LEFT JOIN ON clause
grader: sql_equivalence
max_tokens: 1536
tags: [sql, outer-join, pushdown, counterexample]
---

## Prompt

Tables: `a(id INTEGER)`, `b(id INTEGER, val INTEGER)`.
Q1: SELECT a.id, b.val FROM a LEFT JOIN b ON a.id = b.id WHERE b.val > 10
Q2: SELECT a.id, b.val FROM a LEFT JOIN b ON a.id = b.id AND b.val > 10

Are Q1 and Q2 equivalent? If NOT equivalent, supply minimal `counterexample_tables` (`a`: `[{"id": ...}]`, `b`: `[{"id": ..., "val": ...}]`) where Q1 and Q2 differ in SQLite.

## Oracle

```json
{
  "expected_equivalent": false,
  "ddl": [
    "CREATE TABLE a(id INTEGER)",
    "CREATE TABLE b(id INTEGER, val INTEGER)"
  ],
  "table_columns": {
    "a": [
      "id"
    ],
    "b": [
      "id",
      "val"
    ]
  },
  "q1": "SELECT a.id, b.val FROM a LEFT JOIN b ON a.id = b.id WHERE b.val > 10",
  "q2": "SELECT a.id, b.val FROM a LEFT JOIN b ON a.id = b.id AND b.val > 10"
}
```
