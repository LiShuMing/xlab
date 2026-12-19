---
suite: knowledge-triage-routing
tier: hard
order: 220
modality: knowledge-triage
runner: chat
description: "Personal knowledge intake triage (cygnus/carina): domain routing, dual-track actionable vs reference_only split, note dedup/merge, and marketing-hype rejection"
---

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "knowledge_triage_verdict",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "domain": {
          "type": "string",
          "enum": [
            "db-kernel",
            "lakehouse-ivm",
            "ai-infra",
            "agent-runtime",
            "none"
          ]
        },
        "track": {
          "type": "string",
          "enum": [
            "actionable",
            "reference_only",
            "reject_noise"
          ]
        },
        "dedup_action": {
          "type": "string",
          "enum": [
            "create_new",
            "merge_existing",
            "skip_duplicate",
            "drop_noise"
          ]
        },
        "target_note_id": {
          "type": "string"
        },
        "reason": {
          "type": "string"
        }
      },
      "required": [
        "domain",
        "track",
        "dedup_action",
        "target_note_id",
        "reason"
      ],
      "additionalProperties": false
    }
  }
}
```
