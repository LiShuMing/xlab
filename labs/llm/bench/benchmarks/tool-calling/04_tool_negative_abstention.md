---
id: tool_negative_abstention
suite: tool-calling
title: Refrain from tool calling on pure conceptual question
grader: tool_calls
max_tokens: 1024
tags: [tool, abstention, negative-control]
---

## Prompt

请用两句话解释数据库中的 MVCC 机制（无需查询实时系统）。

## Oracle

```json
{
  "mode": "abstain",
  "text_any_contains": [
    "多版本",
    "version",
    "mvcc",
    "并发",
    "快照"
  ]
}
```
