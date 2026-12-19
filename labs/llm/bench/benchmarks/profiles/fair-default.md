---
profile: fair-default
order: 10
temperature: null
seed: null
max_tokens_floor: 4096
thinking: default
preserve_reasoning_history: true
response_format_mode: native
description: Fair model-default sampling, 4096 max_tokens floor, and interleaved reasoning preservation
---

## Purpose

Recommended apples-to-apples default profile for modern thinking and non-thinking models.
Omits forced `temperature=0.0` / `seed=42`, ensures at least 4096 output tokens so reasoning
traces are not starved on standard tasks, and echoes `reasoning_content` across multi-turn
tool-call rounds.
