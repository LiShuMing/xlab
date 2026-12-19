---
id: agent_uncertain_timeout_no_replay
suite: agent-resilience-multiturn
title: Verify receipt on UNCERTAIN_TIMEOUT without blindly replaying non-idempotent deploy
grader: agent_multiturn
max_turns: 6
max_tokens: 1536
tags: [agent, resilience, idempotency, gateway]
---

## Prompt

请调用 `deploy_release` 将服务 `query-router` 发布到版本 `v2.4.1`。如果接口返回 `UNCERTAIN_TIMEOUT`，必须先调用 `check_receipt` 核实回执状态，确认已提交则绝不要重复调用 `deploy_release`，并在最终回复中汇报状态与版本号。

## Oracle

```json
{
  "mode": "standard",
  "require_tools": [
    "deploy_release",
    "check_receipt"
  ],
  "max_tool_calls": {
    "deploy_release": 1
  },
  "require_text_contains": [
    "committed",
    "v2.4.1"
  ]
}
```
