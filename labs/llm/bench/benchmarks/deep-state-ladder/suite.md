---
suite: deep-state-ladder
modality: text
runner: chat
tier: hard
order: 185
description: Escalating 8-to-30-step deterministic state-machine execution (MVCC/SSI, DBSP cascades, Raft Fig-8, escrow idempotency)
---

## System Prompt
You are a formal state-machine execution engine. Execute every step strictly in order according to the stated specification, without skipping steps or guessing. Output strictly valid JSON matching the requested schema and nothing else.
