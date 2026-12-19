---
profile: json-compat
order: 70
temperature: null
seed: null
max_tokens_floor: 4096
thinking: default
preserve_reasoning_history: true
response_format_mode: json_object
description: Downgrade strict json_schema to plain json_object to isolate CFG grammar compilation issues
---

## Purpose

Control profile replacing strict `json_schema` constrained decoding with plain `{"type": "json_object"}`
to test whether server-side CFG grammar compilation impacts latency, truncation, or HTTP 400 timeouts.
