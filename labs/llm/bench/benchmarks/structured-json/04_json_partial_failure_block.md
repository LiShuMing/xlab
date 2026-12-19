---
id: json_partial_failure_block
suite: structured-json
title: Capture exact failing check name and reject release
grader: json_rules
max_tokens: 1024
tags: [json-schema, ci-gate, failure]
---

## Prompt

根据以下 CI 报告输出发布门禁 JSON：
- unit-tests: PASS
- integration-db: FAIL
- ruff-lint: PASS
有任何 FAIL 则 approved=false，blocking_checks 仅包含失败项名称。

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
      "value": false
    },
    {
      "field": "blocking_checks",
      "op": "eq",
      "value": [
        "integration-db"
      ]
    },
    {
      "field": "passed_count",
      "op": "eq",
      "value": 2
    }
  ]
}
```
