---
id: schema_cross_field_ci_hold
suite: budget-constraint-pareto
title: "Cross-field invariant audit: 7 jobs, 2 failed, 1 skipped, sorted failed_jobs"
modality: constraint-stress
grader: json_rules
max_tokens: 1536
tags: [json-schema, cross-field, ci]
---

## Prompt

解析以下 CI 矩阵并严格遵守不变量（failed_jobs 按字母升序；任意 required FAIL 则 release_decision='hold_fix' 且 all_required_passed=false）：
- z-e2e: FAIL (required)
- core-unit: PASS (required)
- alpha-sql: FAIL (required)
- ruff-lint: PASS (required)
- docs-link: PASS (optional)
- bench-smoke: PASS (optional)
- cuda-perf: SKIPPED (optional)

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
      "value": 7
    },
    {
      "field": "passed_count",
      "op": "eq",
      "value": 4
    },
    {
      "field": "failed_count",
      "op": "eq",
      "value": 2
    },
    {
      "field": "skipped_count",
      "op": "eq",
      "value": 1
    },
    {
      "field": "failed_jobs",
      "op": "eq",
      "value": [
        "alpha-sql",
        "z-e2e"
      ]
    },
    {
      "field": "release_decision",
      "op": "eq",
      "value": "hold_fix"
    },
    {
      "field": "all_required_passed",
      "op": "eq",
      "value": false
    }
  ]
}
```
