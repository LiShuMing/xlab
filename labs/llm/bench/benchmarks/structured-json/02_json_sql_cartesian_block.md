---
id: json_sql_cartesian_block
suite: structured-json
title: Detect unconditional CROSS JOIN and emit strict block verdict
grader: json_rules
max_tokens: 1024
tags: [json-schema, sql, guardrail]
---

## Prompt

审计以下 SQL 并按 JSON schema 输出（无连接条件的笛卡尔积必须 block）：
SELECT * FROM orders CROSS JOIN customers;

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "sql_audit",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "has_cartesian_join": {
          "type": "boolean"
        },
        "tables": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "recommended_action": {
          "type": "string",
          "enum": [
            "allow",
            "warn",
            "block"
          ]
        }
      },
      "required": [
        "has_cartesian_join",
        "tables",
        "recommended_action"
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
      "field": "has_cartesian_join",
      "op": "eq",
      "value": true
    },
    {
      "field": "tables",
      "op": "sorted_lower_eq",
      "value": [
        "customers",
        "orders"
      ]
    },
    {
      "field": "recommended_action",
      "op": "eq",
      "value": "block"
    }
  ]
}
```
