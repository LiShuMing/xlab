---
id: unsat_routing_cycle_14c
suite: unsat-constraint-audit
modality: text
title: Network routing 14-clause spec with hidden 4-clause arithmetic cycle UNSAT core
grader: unsat_or_assignment
max_tokens: 4096
tags: [constraints, unsat-core]
---

## Prompt
Audit the following formal specification for satisfiability over the finite domains below.

Variable domains:
- `w`: integer in `[1, 6]`
- `x`: integer in `[1, 6]`
- `y`: integer in `[1, 6]`
- `z`: integer in `[1, 6]`
- `u`: integer in `[1, 6]`

Constraints (Python boolean/arithmetic syntax; `and`, `or`, `not`, `%` modulo):
- `C1`: `w + x + y + z + u <= 28`
- `C2`: `u >= 1 and u <= 5`
- `C3`: `w <= 6 and z >= 1`
- `C4`: `x >= w + 2`
- `C5`: `u + w >= 2`
- `C6`: `y + u <= 11`
- `C7`: `y >= x + 2`
- `C8`: `x + u >= 3`
- `C9`: `z <= 6`
- `C10`: `w + y <= 12`
- `C11`: `z >= y + 1`
- `C12`: `u != 6`
- `C13`: `w >= z - 4`
- `C14`: `x + z <= 12`

If satisfiable, return a valid assignment covering ALL variables.
If unsatisfiable, return the EXACT **minimal** UNSAT core (smallest conflicting subset of constraint IDs; do not include redundant non-core clauses).

Return JSON only:
`{"satisfiable": <bool>, "assignment": {...} | null, "unsat_core": ["C...", ...]}`

## Oracle
```json
{
  "satisfiable": false,
  "variables": {
    "w": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "x": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "y": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "z": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "u": {
      "type": "int",
      "min": 1,
      "max": 6
    }
  },
  "constraints": [
    {
      "id": "C1",
      "expr": "w + x + y + z + u <= 28"
    },
    {
      "id": "C2",
      "expr": "u >= 1 and u <= 5"
    },
    {
      "id": "C3",
      "expr": "w <= 6 and z >= 1"
    },
    {
      "id": "C4",
      "expr": "x >= w + 2"
    },
    {
      "id": "C5",
      "expr": "u + w >= 2"
    },
    {
      "id": "C6",
      "expr": "y + u <= 11"
    },
    {
      "id": "C7",
      "expr": "y >= x + 2"
    },
    {
      "id": "C8",
      "expr": "x + u >= 3"
    },
    {
      "id": "C9",
      "expr": "z <= 6"
    },
    {
      "id": "C10",
      "expr": "w + y <= 12"
    },
    {
      "id": "C11",
      "expr": "z >= y + 1"
    },
    {
      "id": "C12",
      "expr": "u != 6"
    },
    {
      "id": "C13",
      "expr": "w >= z - 4"
    },
    {
      "id": "C14",
      "expr": "x + z <= 12"
    }
  ],
  "minimal_unsat_core": [
    "C4",
    "C7",
    "C11",
    "C13"
  ]
}
```
