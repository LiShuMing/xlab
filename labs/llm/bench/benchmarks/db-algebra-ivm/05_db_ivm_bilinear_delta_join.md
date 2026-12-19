---
id: db_ivm_bilinear_delta_join
suite: db-algebra-ivm
title: DBSP ZSet bilinear inner join delta with double-delete cancellation
grader: zset_delta
max_tokens: 1536
tags: [ivm, dbsp, zset, join]
---

## Prompt

Compute the exact signed DBSP/ZSet incremental delta `ΔV = (R + ΔR) ⋈ (S + ΔS) - (R ⋈ S)` for INNER JOIN on `k`:
- Initial R(k, r_val): (1, 'a'): +1, (2, 'b'): +1
- Initial S(k, s_val): (1, 10): +1, (2, 20): +1
- Update ΔR: (1, 'a'): -1, (2, 'c'): +1
- Update ΔS: (1, 10): -1, (2, 30): +1

Return ONLY non-zero weight tuples `(k, r_val, s_val, weight)` in JSON `{"delta": [...]}`.

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "zset_delta",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "delta": {
          "type": "array",
          "items": {
            "type": "object",
            "properties": {
              "k": {
                "type": "integer"
              },
              "r_val": {
                "type": "string"
              },
              "s_val": {
                "type": [
                  "integer",
                  "string",
                  "null"
                ]
              },
              "weight": {
                "type": "integer"
              }
            },
            "required": [
              "k",
              "r_val",
              "s_val",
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
    "k",
    "r_val",
    "s_val"
  ],
  "expected_delta": [
    {
      "k": 1,
      "r_val": "a",
      "s_val": 10,
      "weight": -1
    },
    {
      "k": 2,
      "r_val": "b",
      "s_val": 30,
      "weight": 1
    },
    {
      "k": 2,
      "r_val": "c",
      "s_val": 20,
      "weight": 1
    },
    {
      "k": 2,
      "r_val": "c",
      "s_val": 30,
      "weight": 1
    }
  ]
}
```
