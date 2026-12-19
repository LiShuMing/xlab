---
suite: code-debug
tier: default
order: 40
modality: code
runner: chat
description: Grounded Python/SQL/concurrency bug localization & typed verdict
---

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "bug_verdict",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "bug_line": {
          "type": "integer"
        },
        "bug_type": {
          "type": "string",
          "enum": [
            "off_by_one",
            "mutable_default",
            "outer_join_filter_trap",
            "deadlock_lock_order"
          ]
        },
        "fix_summary": {
          "type": "string"
        }
      },
      "required": [
        "bug_line",
        "bug_type",
        "fix_summary"
      ],
      "additionalProperties": false
    }
  }
}
```
