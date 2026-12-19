---
suite: evidence-grounding-audit
tier: hard
order: 160
modality: evidence-audit
runner: chat
description: "Primary-source claim grounding: detect conflated metrics, overstated scope, unimplemented plans, unsupported claims vs verified supported controls"
---

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "evidence_claim_verdict",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "verdict": {
          "type": "string",
          "enum": [
            "supported",
            "conflated_metric",
            "overstated_scope",
            "unimplemented_plan",
            "unsupported"
          ]
        },
        "evidence_line": {
          "type": "integer"
        },
        "verbatim_quote": {
          "type": "string"
        },
        "reason": {
          "type": "string"
        }
      },
      "required": [
        "verdict",
        "evidence_line",
        "verbatim_quote",
        "reason"
      ],
      "additionalProperties": false
    }
  }
}
```
