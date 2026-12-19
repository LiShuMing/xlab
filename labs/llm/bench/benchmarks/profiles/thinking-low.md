---
profile: thinking-low
order: 30
temperature: null
seed: null
max_tokens_floor: 4096
thinking: low
preserve_reasoning_history: true
response_format_mode: native
description: Low reasoning effort (reasoning_effort=low) for fast latency-sensitive workflows
---

## Purpose

Evaluates accuracy vs latency when constraining reasoning depth via `reasoning_effort="low"`.
Especially effective for thinking-only models like `glm-5.4` where `enable_thinking=False` is
rejected with HTTP 400.
