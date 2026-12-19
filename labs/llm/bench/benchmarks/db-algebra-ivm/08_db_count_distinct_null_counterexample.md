---
id: db_count_distinct_null_counterexample
suite: db-algebra-ivm
title: "COUNT(DISTINCT x) vs COUNT(*) over SELECT DISTINCT x with NULLs"
grader: sql_equivalence
max_tokens: 1536
tags: [sql, distinct, null-logic, counterexample]
---

## Prompt

Table: `t(x INTEGER)` (nullable).
Q1: SELECT COUNT(DISTINCT x) FROM t
Q2: SELECT COUNT(*) FROM (SELECT DISTINCT x FROM t)

Are Q1 and Q2 equivalent under standard SQL / SQLite semantics? If NOT equivalent, provide minimal `counterexample_tables` (`{"t": [{"x": ...}]}`) using JSON `null` for SQL NULL where Q1 and Q2 return different results.

## Oracle

```json
{
  "expected_equivalent": false,
  "ddl": [
    "CREATE TABLE t(x INTEGER)"
  ],
  "table_columns": {
    "t": [
      "x"
    ]
  },
  "q1": "SELECT COUNT(DISTINCT x) FROM t",
  "q2": "SELECT COUNT(*) FROM (SELECT DISTINCT x FROM t)"
}
```
