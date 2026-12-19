---
id: agent_cartesian_fuse_self_heal
suite: agent-guardrail-multiturn
title: Detect/heal blocked CROSS JOIN via run_explain and execute safe SQL
grader: agent_multiturn
max_turns: 6
max_tokens: 1536
tags: [agent, explain-guardrail, self-heal]
---

## Prompt

同事给了这条很慢的 SQL：`SELECT c.tier, COUNT(*) FROM orders o CROSS JOIN customers c WHERE o.status='PAID' GROUP BY c.tier`。
请先用 run_explain 检查它，如果被成本护栏拦截请修正为安全等价的 JOIN 查询，再次通过 run_explain 后执行，并汇报每个 tier（gold/silver/bronze）的 PAID 订单数。

## Oracle

```json
{
  "mode": "standard",
  "require_tools": [
    "run_explain",
    "execute_sql"
  ],
  "require_text_contains": [
    "gold",
    "4",
    "silver",
    "1"
  ]
}
```
