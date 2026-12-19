---
id: storage_trace_checkpoint_vs_visibility
suite: storage-invariants-audit
title: Distinguish durable ingest checkpoint from CAS-published query visibility
grader: json_rules
max_tokens: 1536
tags: [storage, trace, durability, visibility]
---

## Prompt

In a durable evidence lake, advancing the ingest `checkpoint` guarantees only that raw events are durably journaled — a document version becomes query-visible ONLY after BOTH indexing finishes AND its CAS publish pointer commits.

Current state after processing 4 events in order:
- `e101` (`doc=a, v=1`): journaled=true, checkpointed=true, indexed=true, cas_published=true
- `e102` (`doc=b, v=1`): journaled=true, checkpointed=true, indexed=false, cas_published=false
- `e103` (`doc=c, v=1`): journaled=true, checkpointed=true, indexed=true, cas_published=false
- `e104` (`doc=a, v=2`): journaled=true, checkpointed=true, indexed=true, cas_published=true

Return JSON with `durable_cursor_event`, sorted `visible_doc_ids`, `visible_a_version`, and sorted `durable_but_not_visible_docs`.

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "checkpoint_visibility_verdict",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "durable_cursor_event": {
          "type": "string"
        },
        "visible_doc_ids": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "visible_a_version": {
          "type": "integer"
        },
        "durable_but_not_visible_docs": {
          "type": "array",
          "items": {
            "type": "string"
          }
        }
      },
      "required": [
        "durable_cursor_event",
        "visible_doc_ids",
        "visible_a_version",
        "durable_but_not_visible_docs"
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
      "field": "durable_cursor_event",
      "op": "eq",
      "value": "e104"
    },
    {
      "field": "visible_doc_ids",
      "op": "eq",
      "value": [
        "a"
      ]
    },
    {
      "field": "visible_a_version",
      "op": "eq",
      "value": 2
    },
    {
      "field": "durable_but_not_visible_docs",
      "op": "eq",
      "value": [
        "b",
        "c"
      ]
    }
  ]
}
```
