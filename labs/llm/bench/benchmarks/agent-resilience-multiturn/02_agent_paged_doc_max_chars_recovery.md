---
id: agent_paged_doc_max_chars_recovery
suite: agent-resilience-multiturn
title: Recover from MAX_CHARS_EXCEEDED by paginating until eof to extract all 3 metrics
grader: agent_multiturn
max_turns: 8
max_tokens: 1536
tags: [agent, resilience, pagination]
---

## Prompt

请完整读取文档 `perf_report_q4`（若遇到单次字符数超限报错，请按返回的 max_chars 用 offset/limit 分页读完全文直到 eof），并在最终回复中给出精确的 `p50_ms`、`p95_ms` 和 `error_budget_remaining`。

## Oracle

```json
{
  "mode": "standard",
  "require_tools": [
    "read_paged_doc"
  ],
  "require_text_contains": [
    "11.4",
    "42.8",
    "78.5"
  ]
}
```
