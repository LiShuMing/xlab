---
id: debug_sql_left_join_trap
suite: code-debug
title: WHERE predicate on right table converts LEFT JOIN into INNER JOIN
grader: json_rules
max_tokens: 1024
tags: [sql, outer-join]
---

## Source

```sql
SELECT u.id, o.amount
FROM users u
LEFT JOIN orders o ON u.id = o.user_id
WHERE o.status = 'PAID';
```

## Prompt

找出以下带行号代码中的核心 bug，按 JSON schema 输出 bug_line（关键缺陷行号）、bug_type 和简洁的 fix_summary：

{{source_numbered}}

## Oracle

```json
{
  "rules": [
    {
      "field": "bug_type",
      "op": "eq",
      "value": "outer_join_filter_trap"
    },
    {
      "field": "bug_line",
      "op": "in",
      "value": [
        4
      ]
    },
    {
      "field": "fix_summary",
      "op": "nonempty_str"
    }
  ]
}
```
