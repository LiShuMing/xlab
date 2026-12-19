---
id: tool_parallel_two_cities
suite: tool-calling
title: Parallel multi-tool call for two cities in one turn
grader: tool_calls
max_tokens: 1024
tags: [tool, parallel]
---

## Prompt

请同时查询北京和上海今天的摄氏度天气。

## Oracle

```json
{
  "mode": "match",
  "min_calls": 2,
  "required_calls": [
    {
      "name": "get_weather",
      "arg_checks": {
        "city": {
          "contains_any": [
            "beijing",
            "北京"
          ]
        }
      }
    },
    {
      "name": "get_weather",
      "arg_checks": {
        "city": {
          "contains_any": [
            "shanghai",
            "上海"
          ]
        }
      }
    }
  ]
}
```
