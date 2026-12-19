---
id: db_ivm_rollup_empty_transition
suite: db-algebra-ivm
title: IVM GROUP BY ROLLUP grand-total transition when table becomes empty
grader: zset_delta
max_tokens: 1536
tags: [ivm, rollup, grouping-sets, zset]
---

## Prompt

Compute the exact signed incremental ZSet delta `ΔV = V_new - V_old` for:
`V = SELECT region, SUM(amt) AS total_amt FROM sales GROUP BY ROLLUP(region)`
Semantics: `ROLLUP(region)` emits one row `(region, SUM(amt))` per non-empty region group, PLUS always one grand-total row `(null, SUM(amt))` across the whole table (when `sales` is empty, standard SQL `SUM` over 0 rows produces `(null, null)` for the grand-total row).

- Initial `sales(id, region, amt)`: (1, 'east', 40): +1, (2, 'east', 60): +1
- Update `Δsales`: (1, 'east', 40): -1, (2, 'east', 60): -1

Return ONLY non-zero weight tuples `(region, total_amt, weight)` in JSON `{"delta": [...]}`.

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "rollup_zset_delta",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "delta": {
          "type": "array",
          "items": {
            "type": "object",
            "properties": {
              "region": {
                "type": [
                  "string",
                  "null"
                ]
              },
              "total_amt": {
                "type": [
                  "integer",
                  "null"
                ]
              },
              "weight": {
                "type": "integer"
              }
            },
            "required": [
              "region",
              "total_amt",
              "weight"
            ],
            "additionalProperties": false
          }
        }
      },
      "required": [
        "delta"
      ],
      "additionalProperties": false
    }
  }
}
```

## Oracle

```json
{
  "key_fields": [
    "region",
    "total_amt"
  ],
  "expected_delta": [
    {
      "region": "east",
      "total_amt": 100,
      "weight": -1
    },
    {
      "region": null,
      "total_amt": 100,
      "weight": -1
    },
    {
      "region": null,
      "total_amt": null,
      "weight": 1
    }
  ]
}
```
