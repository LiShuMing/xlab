---
id: json_incident_extract
suite: structured-json
title: Extract typed fields from noisy bilingual incident log
grader: json_rules
max_tokens: 1024
tags: [json-schema, incident, bilingual]
---

## Prompt

从以下故障简报提取 JSON（严格匹配 schema）：
[2026-12-18 09:12] 告警升级为 P1：服务 `query-planner` 在 3 个计算节点发生 OOMKilled，网关相继返回 502 和 504 错误码。请提取 service、severity、oom_killed、affected_nodes 和升序排列的 error_codes。

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "incident_extract",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "service": {
          "type": "string"
        },
        "severity": {
          "type": "string",
          "enum": [
            "P0",
            "P1",
            "P2",
            "P3"
          ]
        },
        "oom_killed": {
          "type": "boolean"
        },
        "affected_nodes": {
          "type": "integer"
        },
        "error_codes": {
          "type": "array",
          "items": {
            "type": "integer"
          }
        }
      },
      "required": [
        "service",
        "severity",
        "oom_killed",
        "affected_nodes",
        "error_codes"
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
      "field": "service",
      "op": "eq",
      "value": "query-planner"
    },
    {
      "field": "severity",
      "op": "eq",
      "value": "P1"
    },
    {
      "field": "oom_killed",
      "op": "eq",
      "value": true
    },
    {
      "field": "affected_nodes",
      "op": "eq",
      "value": 3
    },
    {
      "field": "error_codes",
      "op": "sorted_eq",
      "value": [
        502,
        504
      ]
    }
  ]
}
```
