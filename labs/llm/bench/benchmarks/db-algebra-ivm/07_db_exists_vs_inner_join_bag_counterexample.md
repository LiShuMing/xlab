---
id: db_exists_vs_inner_join_bag_counterexample
suite: db-algebra-ivm
title: EXISTS semi-join vs INNER JOIN bag-multiplicity counterexample
grader: sql_equivalence
max_tokens: 1536
tags: [sql, semi-join, bag-semantics, counterexample]
---

## Prompt

Tables: `a(id INTEGER)`, `b(id INTEGER)` (no primary-key / uniqueness constraints).
Q1: SELECT a.id FROM a WHERE EXISTS (SELECT 1 FROM b WHERE b.id = a.id)
Q2: SELECT a.id FROM a INNER JOIN b ON a.id = b.id

Are Q1 and Q2 equivalent under standard SQL / SQLite bag (multiset) semantics? If NOT equivalent, provide minimal `counterexample_tables` with keys `a` and `b` (arrays of `{"id": ...}`) where Q1 and Q2 return different row multisets.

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
  "q1": "SELECT a.id FROM a WHERE EXISTS (SELECT 1 FROM b WHERE b.id = a.id)",
  "q2": "SELECT a.id FROM a INNER JOIN b ON a.id = b.id"
}
```
