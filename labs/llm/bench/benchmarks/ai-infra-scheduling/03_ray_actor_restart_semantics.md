---
id: ray_actor_restart_semantics
suite: ai-infra-scheduling
title: Ray Actor max_restarts vs max_task_retries state-reset and lifecycle trace
grader: json_rules
max_tokens: 1536
tags: [ray, fault-tolerance, actor]
---

## Prompt

A stateful Ray Actor `Counter` starts with `self.val = 0` in `__init__` (no external checkpoint). It is created with `max_restarts=1` and `max_task_retries=0`.
Trace these sequential events:
1. Call 1: `inc(10)` succeeds (`val` becomes 10).
2. Call 2: `inc(5)` updates in-memory `val` to 15, then the actor worker receives `SIGKILL` BEFORE returning.
3. Ray restarts the actor (re-running `__init__`, consuming 1 restart). Call 2 is NOT retried.
4. Call 3: `inc(7)` executes on the restarted actor and succeeds.
5. Call 4: the actor worker receives `SIGKILL` a second time.

Return JSON with `call2_retried`, `value_after_call3`, `actor_state_after_call4` (`ALIVE` or `DEAD`), and `delivery_semantics` (`at_most_once`, `at_least_once`, or `exactly_once`).

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "actor_fault_trace",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "call2_retried": {
          "type": "boolean"
        },
        "value_after_call3": {
          "type": "integer"
        },
        "actor_state_after_call4": {
          "type": "string",
          "enum": [
            "ALIVE",
            "DEAD"
          ]
        },
        "delivery_semantics": {
          "type": "string",
          "enum": [
            "at_most_once",
            "at_least_once",
            "exactly_once"
          ]
        }
      },
      "required": [
        "call2_retried",
        "value_after_call3",
        "actor_state_after_call4",
        "delivery_semantics"
      ],
      "additionalProperties": false
    }
  }
}
```

## Oracle

```json
{
  "rules": [
    {
      "field": "call2_retried",
      "op": "eq",
      "value": false
    },
    {
      "field": "value_after_call3",
      "op": "eq",
      "value": 7
    },
    {
      "field": "actor_state_after_call4",
      "op": "eq",
      "value": "DEAD"
    },
    {
      "field": "delivery_semantics",
      "op": "eq",
      "value": "at_most_once"
    }
  ]
}
```
