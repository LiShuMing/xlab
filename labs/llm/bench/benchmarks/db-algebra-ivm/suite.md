---
suite: db-algebra-ivm
tier: hard
order: 120
modality: db-oracle
runner: chat
description: Executable SQLite counterexample proofs + signed DBSP/ZSet IVM deltas
---

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "sql_equivalence_verdict",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "equivalent": {
          "type": "boolean"
        },
        "counterexample_tables": {
          "type": "object",
          "additionalProperties": {
            "type": "array",
            "items": {
              "type": "object"
            }
          }
        },
        "explanation": {
          "type": "string"
        }
      },
      "required": [
        "equivalent",
        "counterexample_tables",
        "explanation"
      ],
      "additionalProperties": false
    }
  }
}
```
