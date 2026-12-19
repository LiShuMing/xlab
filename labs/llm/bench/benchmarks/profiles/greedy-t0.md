---
profile: greedy-t0
order: 50
temperature: 0.0
seed: 42
max_tokens_floor: 4096
thinking: default
preserve_reasoning_history: false
response_format_mode: native
description: Control arm with greedy temperature=0.0, seed=42, and no multi-turn reasoning echo
---

## Purpose

Control profile reproducing legacy greedy-decoding invocations. Used in A/B sweeps against
`fair-default` to detect thinking loops, reasoning inflation, or multi-turn tool drift triggered
by `temperature=0.0` or omitted `reasoning_content`.
