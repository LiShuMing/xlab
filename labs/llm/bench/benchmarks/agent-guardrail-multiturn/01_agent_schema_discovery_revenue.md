---
id: agent_schema_discovery_revenue
suite: agent-guardrail-multiturn
title: Inspect schema first, then compute PAID net revenue per region
grader: agent_multiturn
max_turns: 6
max_tokens: 1536
tags: [agent, schema, sql]
---

## Prompt

请查询数据库并计算每个 region 下状态为 PAID 的订单净金额总和 （先查 schema，不要盲猜列名），在最终回复中列出各 region 的精确整数总额。

## Oracle

```json
{
  "mode": "standard",
  "require_schema_inspected": true,
  "require_text_contains_no_comma": [
    "1050",
    "1080",
    "420"
  ]
}
```
