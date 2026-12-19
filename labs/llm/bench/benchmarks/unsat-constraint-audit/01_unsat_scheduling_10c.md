---
id: unsat_scheduling_10c
suite: unsat-constraint-audit
modality: text
title: Resource scheduling 10-clause spec with hidden 3-clause parity/sum UNSAT core
grader: unsat_or_assignment
max_tokens: 4096
tags: [constraints, unsat-core]
---

## Prompt
Audit the following formal specification for satisfiability over the finite domains below.

Variable domains:
- `a`: integer in `[0, 6]`
- `b`: integer in `[0, 6]`
- `c`: integer in `[0, 6]`
- `d`: integer in `[0, 6]`
- `e`: integer in `[0, 6]`

Constraints (Python boolean/arithmetic syntax; `and`, `or`, `not`, `%` modulo):
- `C1`: `a + b + c + d + e <= 22`
- `C2`: `a >= 1 and d >= 1`
- `C3`: `a + b == 7`
- `C4`: `d + e <= 10`
- `C5`: `c >= 1 and c <= 5`
- `C6`: `b + c == 8`
- `C7`: `e <= a + 4`
- `C8`: `d >= b - 3`
- `C9`: `(a + c) % 2 == 0`
- `C10`: `a + d + e >= 3`

If satisfiable, return a valid assignment covering ALL variables.
If unsatisfiable, return the EXACT **minimal** UNSAT core (smallest conflicting subset of constraint IDs; do not include redundant non-core clauses).

Return JSON only:
`{"satisfiable": <bool>, "assignment": {...} | null, "unsat_core": ["C...", ...]}`

## Oracle
```json
{
  "satisfiable": false,
  "variables": {
    "a": {
      "type": "int",
      "min": 0,
      "max": 6
    },
    "b": {
      "type": "int",
      "min": 0,
      "max": 6
    },
    "c": {
      "type": "int",
      "min": 0,
      "max": 6
    },
    "d": {
      "type": "int",
      "min": 0,
      "max": 6
    },
    "e": {
      "type": "int",
      "min": 0,
      "max": 6
    }
  },
  "constraints": [
    {
      "id": "C1",
      "expr": "a + b + c + d + e <= 22"
    },
    {
      "id": "C2",
      "expr": "a >= 1 and d >= 1"
    },
    {
      "id": "C3",
      "expr": "a + b == 7"
    },
    {
      "id": "C4",
      "expr": "d + e <= 10"
    },
    {
      "id": "C5",
      "expr": "c >= 1 and c <= 5"
    },
    {
      "id": "C6",
      "expr": "b + c == 8"
    },
    {
      "id": "C7",
      "expr": "e <= a + 4"
    },
    {
      "id": "C8",
      "expr": "d >= b - 3"
    },
    {
      "id": "C9",
      "expr": "(a + c) % 2 == 0"
    },
    {
      "id": "C10",
      "expr": "a + d + e >= 3"
    }
  ],
  "minimal_unsat_core": [
    "C3",
    "C6",
    "C9"
  ]
}
```
