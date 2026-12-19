---
id: json_empty_blockers_pass
suite: structured-json
title: Handle empty array + exact count when all CI gates pass
grader: json_rules
max_tokens: 1024
tags: [json-schema, ci-gate, empty-array]
---

## Prompt

根据以下 CI 报告输出发布门禁 JSON：
- unit-tests: PASS
- ruff-lint: PASS
- security-scan: PASS
全部通过则 approved=true 且 blocking_checks 为空数组。

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "release_gate",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "approved": {
          "type": "boolean"
        },
        "blocking_checks": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "passed_count": {
          "type": "integer"
        }
      },
      "required": [
        "approved",
        "blocking_checks",
        "passed_count"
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
      "field": "approved",
      "op": "eq",
      "value": true
    },
    {
      "field": "blocking_checks",
      "op": "eq",
      "value": []
    },
    {
      "field": "passed_count",
      "op": "eq",
      "value": 3
    }
  ]
}
```
