---
suite: systems-defect-audit
tier: hard
order: 110
modality: code-audit
runner: chat
description: Precision x Recall x FPR systems/concurrency audit (5 C++20/Go/eBPF/Python defects + 3 clean negative controls)
---

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "systems_audit_verdict",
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
            "bounds",
            "lifetime",
            "race",
            "deadlock"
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
