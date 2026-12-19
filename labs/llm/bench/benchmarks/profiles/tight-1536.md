---
profile: tight-1536
order: 60
temperature: null
seed: null
max_tokens_override: 1536
thinking: default
preserve_reasoning_history: true
response_format_mode: native
description: Strict 1536 max_tokens cap to stress-test reasoning budget discipline
---

## Purpose

Hard-caps every case at 1536 total completion tokens (including reasoning) to quantify how well
each model adapts thinking length under tight output budgets.
