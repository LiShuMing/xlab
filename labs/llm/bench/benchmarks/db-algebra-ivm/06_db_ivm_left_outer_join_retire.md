---
id: db_ivm_left_outer_join_retire
suite: db-algebra-ivm
title: IVM LEFT OUTER JOIN delta when last matching right row is deleted
grader: zset_delta
max_tokens: 1536
tags: [ivm, outer-join, zset, null-padding]
---

## Prompt

Compute the exact signed incremental delta `ΔV = V_new - V_old` for `V = R LEFT OUTER JOIN S ON R.k = S.k`:
- Initial R(k, r_val): (1, 'alice'): +1, (2, 'bob'): +1
- Initial S(k, s_val): (1, 'ord1'): +1, (1, 'ord2'): +1, (2, 'ord3'): +1
- Update ΔR: empty
- Update ΔS: (1, 'ord1'): -1, (2, 'ord3'): -1

Return ONLY non-zero weight tuples `(k, r_val, s_val, weight)` in JSON `{"delta": [...]}` (use `null` for SQL NULL in `s_val`).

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
      "r_val": "alice",
      "s_val": "ord1",
      "weight": -1
    },
    {
      "k": 2,
      "r_val": "bob",
      "s_val": "ord3",
      "weight": -1
    },
    {
      "k": 2,
      "r_val": "bob",
      "s_val": null,
      "weight": 1
    }
  ]
}
```
