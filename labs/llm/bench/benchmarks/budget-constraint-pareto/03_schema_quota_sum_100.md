---
id: schema_quota_sum_100
suite: budget-constraint-pareto
title: Compute normalized integer budget percentages summing strictly to 100
modality: constraint-stress
grader: json_rules
max_tokens: 1536
tags: [json-schema, cross-field, quota]
---

## Prompt

有三个团队的算力配额权重为：search=90, storage=60, infra=50。
请换算为精确整数百分比（sum_pct 必须严格等于 100），tier 规则：pct>=40 为 'gold'，25<=pct<40 为 'silver'，其余为 'bronze'；allocations 按 team 字母升序排列，并给出 highest_team。

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "quota_plan",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "allocations": {
          "type": "array",
          "items": {
            "type": "object",
            "properties": {
              "team": {
                "type": "string"
              },
              "pct": {
                "type": "integer"
              },
              "tier": {
                "type": "string",
                "enum": [
                  "gold",
                  "silver",
                  "bronze"
                ]
              }
            },
            "required": [
              "team",
              "pct",
              "tier"
            ],
            "additionalProperties": false
          }
        },
        "sum_pct": {
          "type": "integer"
        },
        "highest_team": {
          "type": "string"
        }
      },
      "required": [
        "allocations",
        "sum_pct",
        "highest_team"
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
      "field": "sum_pct",
      "op": "eq",
      "value": 100
    },
    {
      "field": "highest_team",
      "op": "eq",
      "value": "search"
    },
    {
      "field": "allocations",
      "op": "eq",
      "value": [
        {
          "team": "infra",
          "pct": 25,
          "tier": "silver"
        },
        {
          "team": "search",
          "pct": 45,
          "tier": "gold"
        },
        {
          "team": "storage",
          "pct": 30,
          "tier": "silver"
        }
      ]
    }
  ]
}
```
