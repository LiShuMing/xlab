---
id: daft_columnar_shuffle_pruning
suite: ai-infra-scheduling
title: Daft columnar projection pushdown & Parquet row-group pruning I/O math
grader: json_rules
max_tokens: 1536
tags: [daft, parquet, columnar, pushdown]
---

## Prompt

A Parquet dataset `events` has `8` row groups, each with exactly `1,000,000` rows and 4 uncompressed columns:
- `ts`: 8 bytes
- `user_id`: 8 bytes
- `region`: 4 bytes
- `payload`: 100 bytes

Parquet min/max statistics show that ONLY `3` of the `8` row groups overlap `ts >= 20260101`.
A columnar engine (e.g. Daft) executes with both projection pushdown and row-group pruning:
`SELECT region, COUNT(DISTINCT user_id) FROM events WHERE ts >= 20260101 GROUP BY region`

Return JSON with `pruned_row_groups`, `scanned_row_groups`, alphabetically sorted `columns_read`, `bytes_per_row_read`, and `total_mb_read` (using decimal `1 MB = 1,000,000 bytes`).

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "columnar_pruning_calc",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "pruned_row_groups": {
          "type": "integer"
        },
        "scanned_row_groups": {
          "type": "integer"
        },
        "columns_read": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "bytes_per_row_read": {
          "type": "integer"
        },
        "total_mb_read": {
          "type": "integer"
        }
      },
      "required": [
        "pruned_row_groups",
        "scanned_row_groups",
        "columns_read",
        "bytes_per_row_read",
        "total_mb_read"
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
      "field": "pruned_row_groups",
      "op": "eq",
      "value": 5
    },
    {
      "field": "scanned_row_groups",
      "op": "eq",
      "value": 3
    },
    {
      "field": "columns_read",
      "op": "eq",
      "value": [
        "region",
        "ts",
        "user_id"
      ]
    },
    {
      "field": "bytes_per_row_read",
      "op": "eq",
      "value": 20
    },
    {
      "field": "total_mb_read",
      "op": "eq",
      "value": 60
    }
  ]
}
```
