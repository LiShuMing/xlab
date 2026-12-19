---
profile: thinking-off
order: 40
temperature: null
seed: null
max_tokens_floor: 2048
thinking: off
preserve_reasoning_history: true
response_format_mode: native
description: Disable thinking (enable_thinking=False, auto-falling back to reasoning_effort=low on GLM-5.4)
---

## Purpose

Tests zero-thinking fast-path capability on high-frequency triage, git policy, and routine audits.
Automatically adapts to `reasoning_effort="low"` on thinking-only gateways (`glm-5.4`).
