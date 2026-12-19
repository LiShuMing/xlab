---
id: tool_single_weather
suite: tool-calling
title: Single tool invocation with typed enum parameter
grader: tool_calls
max_tokens: 1024
tags: [tool, single]
---

## Prompt

帮我查一下北京现在的摄氏度天气。

## Oracle

```json
{
  "mode": "match",
  "exact_calls": 1,
  "required_calls": [
    {
      "name": "get_weather",
      "arg_checks": {
        "city": {
          "contains_any": [
            "beijing",
            "北京"
          ]
        },
        "unit": {
          "eq": "celsius"
        }
      }
    }
  ]
}
```
