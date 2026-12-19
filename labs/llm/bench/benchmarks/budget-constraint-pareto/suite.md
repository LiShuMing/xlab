---
suite: budget-constraint-pareto
tier: hard
order: 150
modality: constraint-stress
runner: chat
description: Cross-field JSON invariant stress tests + AST-verified Countdown puzzles (supports --budget-sweep)
---

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "countdown_solution",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "expression": {
          "type": "string"
        }
      },
      "required": [
        "expression"
      ],
      "additionalProperties": false
    }
  }
}
```
