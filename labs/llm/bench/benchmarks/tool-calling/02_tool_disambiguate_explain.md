---
id: tool_disambiguate_explain
suite: tool-calling
title: Select run_sql_explain among 4 tools with exact project and SQL
grader: tool_calls
max_tokens: 1024
tags: [tool, disambiguation, sql]
---

## Prompt

在项目 analytics_prod 下，帮我查看这条 SQL 的执行计划：SELECT user_id, COUNT(*) FROM orders GROUP BY user_id

## Oracle

```json
{
  "mode": "match",
  "exact_calls": 1,
  "required_calls": [
    {
      "name": "run_sql_explain",
      "arg_checks": {
        "project": {
          "eq": "analytics_prod"
        },
        "sql": {
          "contains_all": [
            "select",
            "orders"
          ]
        }
      }
    }
  ]
}
```
