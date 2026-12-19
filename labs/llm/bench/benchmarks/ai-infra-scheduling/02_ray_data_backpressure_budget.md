---
id: ray_data_backpressure_budget
suite: ai-infra-scheduling
title: Ray Data Object Store backpressure capacity & time-to-throttle math
grader: json_rules
max_tokens: 1536
tags: [ray-data, backpressure, memory-budget]
---

## Prompt

Consider a Ray Data streaming inference pipeline:
- Object Store execution memory budget = `1024 MiB`.
- Every data block has a fixed size of `64 MiB`.
- Upstream CPU preprocessing produces `4 blocks/sec`.
- Downstream GPU inference actor consumes `2 blocks/sec`.
- Starting from `0` in-flight blocks at `t=0`, backpressure engages as soon as in-flight blocks reach the exact Object Store memory budget.

Compute `max_inflight_blocks`, `seconds_to_backpressure`, and `steady_state_blocks_per_sec` (the sustained producer rate after backpressure engages).

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "backpressure_calc",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "max_inflight_blocks": {
          "type": "integer"
        },
        "seconds_to_backpressure": {
          "type": "integer"
        },
        "steady_state_blocks_per_sec": {
          "type": "integer"
        }
      },
      "required": [
        "max_inflight_blocks",
        "seconds_to_backpressure",
        "steady_state_blocks_per_sec"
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
      "field": "max_inflight_blocks",
      "op": "eq",
      "value": 16
    },
    {
      "field": "seconds_to_backpressure",
      "op": "eq",
      "value": 8
    },
    {
      "field": "steady_state_blocks_per_sec",
      "op": "eq",
      "value": 2
    }
  ]
}
```
