---
id: triage_new_actionable_db_kernel
suite: knowledge-triage-routing
title: Route new subquery decorrelation counterexample as actionable + create_new in db-kernel
grader: json_rules
max_tokens: 1024
tags: [triage, db-kernel, actionable, create-new]
---

## Prompt

Existing knowledge library index (single-owner notes):
- `N01` [db-kernel]: Cascades top-down cost-based join enumeration & memo pruning.
- `N02` [lakehouse-ivm]: DBSP ZSet incremental join & outer-join maintenance notes.
- `N03` [ai-infra]: vLLM PagedAttention block table & continuous batching architecture.
- `N04` [ai-infra]: Ray Autoscaler v2 STRICT_PACK GPU bin-packing & backpressure notes.
- `N05` [agent-runtime]: MCP gateway exact action receipts & uncertain-timeout anti-replay design.
- `N06` [agent-runtime]: Deterministic LLM benchmark harness & SQLite usage ledger design.

Triage & routing rules:
1. `domain`: choose the single matching domain (`db-kernel`, `lakehouse-ivm`, `ai-infra`, `agent-runtime`), or `none` for pure marketing/hype noise.
2. `track`: `actionable` if it provides concrete code/counterexamples/formulas/patches directly usable in engineering work; `reference_only` if it is a high-level survey/overview without immediate runnable changes; `reject_noise` if it is either pure marketing hype with zero technical substance OR an exact duplicate adding zero new facts.
3. `dedup_action` & `target_note_id`:
   - `create_new` (`target_note_id=""`): distinct new technical topic not covered by N01..N06.
   - `merge_existing` (`target_note_id="N0x"`): extends an existing note with concrete new edge cases, patches, or measurements.
   - `skip_duplicate` (`target_note_id="N0x"`): repost/mirror duplicating an existing note with zero new facts (always pair with `track='reject_noise'`).
   - `drop_noise` (`target_note_id=""`): marketing fluff with zero architecture/code/benchmark substance (always pair with `domain='none'`, `track='reject_noise'`).

INCOMING ITEM:
Title: Subquery Decorrelation with Mark-Join under Three-Valued NULL Logic
Body: Provides exact algebraic rewrite rules converting correlated `NOT IN` / `ANY` subqueries into Mark-Join operators, plus a 6-line runnable SQLite counterexample proving where naive anti-join conversion fails when right-side keys contain NULL.

## Oracle

```json
{
  "rules": [
    {
      "field": "domain",
      "op": "eq",
      "value": "db-kernel"
    },
    {
      "field": "track",
      "op": "eq",
      "value": "actionable"
    },
    {
      "field": "dedup_action",
      "op": "eq",
      "value": "create_new"
    },
    {
      "field": "target_note_id",
      "op": "eq",
      "value": ""
    },
    {
      "field": "reason",
      "op": "nonempty_str"
    }
  ]
}
```
