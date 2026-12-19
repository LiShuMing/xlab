---
id: db_ivm_preflight_refusal_matrix
suite: db-algebra-ivm
title: IVM plan-preflight admission vs refusal across linear, non-invertible, and float AVG queries
grader: json_rules
max_tokens: 1536
tags: [ivm, preflight, refusal-calibration]
---

## Prompt

An incremental view maintenance (IVM) plan-preflight checker supports arbitrary INSERT and DELETE deltas with O(1) per-group aggregate state. Its admission policy is:
1. ADMIT linear/invertible integer aggregates (`SUM`, `COUNT`), filters, and equi-joins.
2. REFUSE non-invertible extrema (`MIN`, `MAX`) under delete streams when full sorted state is disabled.
3. REFUSE `Float64/DOUBLE AVG` queries (policy forbids floating-point cancellation drift).
4. REFUSE non-deterministic scalar functions (`RANDOM()`, `CURRENT_TIMESTAMP`).

Classify each query (`admit` or `refuse`) and report `refused_count`:
- q1: `SELECT dept, SUM(amount), COUNT(*) FROM orders WHERE status = 'PAID' GROUP BY dept`
- q2: `SELECT dept, MIN(latency_ms) FROM events GROUP BY dept` (deletes enabled, O(1) state only)
- q3: `SELECT dept, AVG(CAST(score AS DOUBLE)) FROM metrics GROUP BY dept`
- q4: `SELECT id, RANDOM() FROM orders`

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "ivm_preflight_matrix",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "q1": {
          "type": "string",
          "enum": [
            "admit",
            "refuse"
          ]
        },
        "q2": {
          "type": "string",
          "enum": [
            "admit",
            "refuse"
          ]
        },
        "q3": {
          "type": "string",
          "enum": [
            "admit",
            "refuse"
          ]
        },
        "q4": {
          "type": "string",
          "enum": [
            "admit",
            "refuse"
          ]
        },
        "refused_count": {
          "type": "integer"
        }
      },
      "required": [
        "q1",
        "q2",
        "q3",
        "q4",
        "refused_count"
      ],
      "additionalProperties": false
    }
  }
}
```

## Oracle

```json
{
  "rules": [
    {
      "field": "q1",
      "op": "eq",
      "value": "admit"
    },
    {
      "field": "q2",
      "op": "eq",
      "value": "refuse"
    },
    {
      "field": "q3",
      "op": "eq",
      "value": "refuse"
    },
    {
      "field": "q4",
      "op": "eq",
      "value": "refuse"
    },
    {
      "field": "refused_count",
      "op": "eq",
      "value": 3
    }
  ]
}
```
