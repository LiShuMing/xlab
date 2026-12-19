---
suite: storage-invariants-audit
tier: hard
order: 170
modality: storage-audit
runner: chat
description: "Durable lake & RAG storage invariants: raw hash drift, CAS fencing, vector tombstone leaks, clean control, and async event-trace simulation"
---

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "storage_audit_verdict",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "has_defect": {
          "type": "boolean"
        },
        "category": {
          "type": "string",
          "enum": [
            "none",
            "hash_drift",
            "missing_fence",
            "tombstone_leak"
          ]
        },
        "line": {
          "type": "integer"
        },
        "evidence": {
          "type": "string"
        },
        "why": {
          "type": "string"
        }
      },
      "required": [
        "has_defect",
        "category",
        "line",
        "evidence",
        "why"
      ],
      "additionalProperties": false
    }
  }
}
```
