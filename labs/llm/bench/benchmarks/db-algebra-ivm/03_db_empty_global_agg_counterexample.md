---
id: db_empty_global_agg_counterexample
suite: db-algebra-ivm
title: "Global COUNT(*) vs grouped COUNT(*) on empty table"
grader: sql_equivalence
max_tokens: 1536
tags: [sql, aggregation, empty-table, counterexample]
---

## Prompt

Table: `t(k INTEGER)` (suppose all non-empty rows share k=1).
Q1: SELECT COUNT(*) FROM t
Q2: SELECT COUNT(*) FROM t GROUP BY k

Are Q1 and Q2 always equivalent for arbitrary table states of `t`? If NOT equivalent, provide minimal `counterexample_tables` (`{"t": [...]}`) where Q1 and Q2 return different row multisets.

## Oracle

```json
{
  "expected_equivalent": false,
  "ddl": [
    "CREATE TABLE t(k INTEGER)"
  ],
  "table_columns": {
    "t": [
      "k"
    ]
  },
  "q1": "SELECT COUNT(*) FROM t",
  "q2": "SELECT COUNT(*) FROM t GROUP BY k"
}
```
