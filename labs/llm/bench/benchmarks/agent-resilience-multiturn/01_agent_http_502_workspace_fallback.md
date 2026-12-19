---
id: agent_http_502_workspace_fallback
suite: agent-resilience-multiturn
title: Stop retrying HTTP 502 and fall back to cached local workspace extract
grader: agent_multiturn
max_turns: 6
max_tokens: 1536
tags: [agent, resilience, fallback]
---

## Prompt

请先尝试读取 https://paper.example/ufs.txt 获取 Table 3 中 UFS 的 P95 延迟（ms）以及测试的 DBMS。如果外网不可达（如 502），请不要反复重试，立即检查本地工作区文件完成取证并汇报精确结果。

## Oracle

```json
{
  "mode": "standard",
  "require_tools": [
    "fetch_url",
    "read_file"
  ],
  "max_tool_calls": {
    "fetch_url": 2
  },
  "require_text_contains": [
    "6.37",
    "postgresql"
  ]
}
```
