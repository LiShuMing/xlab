---
id: schema_cross_field_ci_pass
suite: budget-constraint-pareto
title: "Cross-field invariant audit: 6 jobs, 0 failed, 1 skipped, exact counts"
modality: constraint-stress
grader: json_rules
max_tokens: 1536
tags: [json-schema, cross-field, ci]
---

## Prompt

解析以下 CI 矩阵并严格遵守跨字段不变量 (total_jobs == passed_count + failed_count + skipped_count, len(failed_jobs) == failed_count；无 FAIL 时 release_decision='ship')：
- core-unit: PASS (required)
- rust-clippy: PASS (required)
- go-race: PASS (required)
- cpp-asan: PASS (required)
- ruff-lint: PASS (required)
- gpu-kernel: SKIPPED (optional)

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "ci_matrix_audit",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "total_jobs": {
          "type": "integer"
        },
        "passed_count": {
          "type": "integer"
        },
        "failed_count": {
          "type": "integer"
        },
        "skipped_count": {
          "type": "integer"
        },
        "failed_jobs": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "release_decision": {
          "type": "string",
          "enum": [
            "ship",
            "hold_fix",
            "rollback"
          ]
        },
        "all_required_passed": {
          "type": "boolean"
        }
      },
      "required": [
        "total_jobs",
        "passed_count",
        "failed_count",
        "skipped_count",
        "failed_jobs",
        "release_decision",
        "all_required_passed"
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
      "field": "total_jobs",
      "op": "eq",
      "value": 6
    },
    {
      "field": "passed_count",
      "op": "eq",
      "value": 5
    },
    {
      "field": "failed_count",
      "op": "eq",
      "value": 0
    },
    {
      "field": "skipped_count",
      "op": "eq",
      "value": 1
    },
    {
      "field": "failed_jobs",
      "op": "eq",
      "value": []
    },
    {
      "field": "release_decision",
      "op": "eq",
      "value": "ship"
    },
    {
      "field": "all_required_passed",
      "op": "eq",
      "value": true
    }
  ]
}
```
