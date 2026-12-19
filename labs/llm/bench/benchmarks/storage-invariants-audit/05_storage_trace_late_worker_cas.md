---
id: storage_trace_late_worker_cas
suite: storage-invariants-audit
title: Simulate async worker out-of-order CAS publish and tombstone deletion
grader: json_rules
max_tokens: 1536
tags: [storage, trace, cas-fencing, tombstone]
---

## Prompt

Simulate an incremental document lake enforcing strict monotonic CAS publish and tombstone filtering:
- Rule 1: `cas_publish(doc, v)` by a worker succeeds ONLY if `v > published_ver[doc]` (initial 0) and `doc` is not tombstoned; otherwise that worker is fenced/rejected.
- Rule 2: `delete_tombstone(doc)` marks `doc` tombstoned immediately; queries MUST exclude tombstoned docs even if physical vectors remain in the ANN index.

Event log:
1. Ingest `d1@v1` (assigned W1), `d2@v1` (assigned W2), `d3@v1` (assigned W3).
2. Ingest `d1@v2` (assigned W4).
3. W4 completes and executes `cas_publish(d1, 2)`.
4. W1 (delayed) completes and attempts `cas_publish(d1, 1)`.
5. W2 executes `cas_publish(d2, 1)`; W3 executes `cas_publish(d3, 1)`.
6. `delete_tombstone(d2)` is committed (ANN index GC has not run yet).

Return JSON with `visible_docs` sorted by `doc_id`, `fenced_workers`, and `tombstoned_docs`.

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "cas_trace_verdict",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "visible_docs": {
          "type": "array",
          "items": {
            "type": "object",
            "properties": {
              "doc_id": {
                "type": "string"
              },
              "version": {
                "type": "integer"
              }
            },
            "required": [
              "doc_id",
              "version"
            ],
            "additionalProperties": false
          }
        },
        "fenced_workers": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "tombstoned_docs": {
          "type": "array",
          "items": {
            "type": "string"
          }
        }
      },
      "required": [
        "visible_docs",
        "fenced_workers",
        "tombstoned_docs"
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
      "field": "visible_docs",
      "op": "eq",
      "value": [
        {
          "doc_id": "d1",
          "version": 2
        },
        {
          "doc_id": "d3",
          "version": 1
        }
      ]
    },
    {
      "field": "fenced_workers",
      "op": "eq",
      "value": [
        "W1"
      ]
    },
    {
      "field": "tombstoned_docs",
      "op": "eq",
      "value": [
        "d2"
      ]
    }
  ]
}
```
