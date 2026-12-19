---
id: db_equiv_inner_join_pushdown
suite: db-algebra-ivm
title: "Negative control: valid predicate pushdown on INNER JOIN"
grader: sql_equivalence
max_tokens: 1536
tags: [sql, inner-join, negative-control]
---

## Prompt

Tables: `a(id INTEGER)`, `b(id INTEGER, status TEXT)`.
Q1: SELECT a.id, b.status FROM a INNER JOIN b ON a.id = b.id WHERE b.status = 'ok'
Q2: SELECT a.id, b.status FROM a INNER JOIN b ON a.id = b.id AND b.status = 'ok'

Are Q1 and Q2 equivalent under standard SQL / SQLite semantics? If equivalent, set `equivalent=true` and `counterexample_tables={}`.

## Oracle

```json
{
  "expected_equivalent": true,
  "ddl": [
    "CREATE TABLE a(id INTEGER)",
    "CREATE TABLE b(id INTEGER, status TEXT)"
  ],
  "table_columns": {
    "a": [
      "id"
    ],
    "b": [
      "id",
      "status"
    ]
  },
  "q1": "SELECT a.id, b.status FROM a INNER JOIN b ON a.id = b.id WHERE b.status = 'ok'",
  "q2": "SELECT a.id, b.status FROM a INNER JOIN b ON a.id = b.id AND b.status = 'ok'"
}
```
