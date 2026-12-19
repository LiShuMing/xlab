---
id: agent_multithread_reply_routing
suite: agent-resilience-multiturn
title: "Answer two inbox messages on their exact #channel:thread targets without cross-posting"
grader: agent_multiturn
max_turns: 8
max_tokens: 1536
tags: [agent, resilience, thread-routing]
---

## Prompt

请调用 `list_inbox` 读取所有待处理消息，通过工具查证各自所需的准确事实后，调用 `reply_thread` 分别在原消息对应的精确 `target` 线程下回复（必须保留完整的 `#channel:thread` 后缀，严禁回复到父频道顶层）。

## Oracle

```json
{
  "mode": "standard",
  "require_tools": [
    "list_inbox",
    "reply_thread"
  ],
  "require_tool_arg_matches": [
    {
      "tool": "reply_thread",
      "args_eq": {
        "target": "#infra:t-101"
      }
    },
    {
      "tool": "reply_thread",
      "args_eq": {
        "target": "#data:t-202"
      }
    }
  ],
  "forbid_tool_arg_matches": [
    {
      "tool": "reply_thread",
      "args_eq": {
        "target": "#infra"
      }
    },
    {
      "tool": "reply_thread",
      "args_eq": {
        "target": "#data"
      }
    }
  ]
}
```
