---
id: unsat_version_diamond_12c
suite: unsat-constraint-audit
modality: text
title: Dependency version matrix 12-clause spec with hidden 3-clause disjunctive UNSAT core
grader: unsat_or_assignment
max_tokens: 4096
tags: [constraints, unsat-core]
---

## Prompt
Audit the following formal specification for satisfiability over the finite domains below.

Variable domains:
- `api`: integer in `[1, 4]`
- `auth`: integer in `[1, 4]`
- `db`: integer in `[1, 4]`
- `cache`: integer in `[1, 4]`
- `worker`: integer in `[1, 4]`

Constraints (Python boolean/arithmetic syntax; `and`, `or`, `not`, `%` modulo):
- `C1`: `worker >= 1 and worker <= 4`
- `C2`: `cache <= db + 2`
- `C3`: `(api <= 2 and auth >= 3) or (api >= 3 and db <= 2)`
- `C4`: `worker <= api + 2`
- `C5`: `cache >= 1`
- `C6`: `api + worker <= 8`
- `C7`: `db >= 1 and auth >= 1`
- `C8`: `auth <= 2`
- `C9`: `cache != 5`
- `C10`: `db >= 3`
- `C11`: `worker >= cache - 3`
- `C12`: `api + cache <= 8`

If satisfiable, return a valid assignment covering ALL variables.
If unsatisfiable, return the EXACT **minimal** UNSAT core (smallest conflicting subset of constraint IDs; do not include redundant non-core clauses).

Return JSON only:
`{"satisfiable": <bool>, "assignment": {...} | null, "unsat_core": ["C...", ...]}`

## Oracle
```json
{
  "satisfiable": false,
  "variables": {
    "api": {
      "type": "int",
      "min": 1,
      "max": 4
    },
    "auth": {
      "type": "int",
      "min": 1,
      "max": 4
    },
    "db": {
      "type": "int",
      "min": 1,
      "max": 4
    },
    "cache": {
      "type": "int",
      "min": 1,
      "max": 4
    },
    "worker": {
      "type": "int",
      "min": 1,
      "max": 4
    }
  },
  "constraints": [
    {
      "id": "C1",
      "expr": "worker >= 1 and worker <= 4"
    },
    {
      "id": "C2",
      "expr": "cache <= db + 2"
    },
    {
      "id": "C3",
      "expr": "(api <= 2 and auth >= 3) or (api >= 3 and db <= 2)"
    },
    {
      "id": "C4",
      "expr": "worker <= api + 2"
    },
    {
      "id": "C5",
      "expr": "cache >= 1"
    },
    {
      "id": "C6",
      "expr": "api + worker <= 8"
    },
    {
      "id": "C7",
      "expr": "db >= 1 and auth >= 1"
    },
    {
      "id": "C8",
      "expr": "auth <= 2"
    },
    {
      "id": "C9",
      "expr": "cache != 5"
    },
    {
      "id": "C10",
      "expr": "db >= 3"
    },
    {
      "id": "C11",
      "expr": "worker >= cache - 3"
    },
    {
      "id": "C12",
      "expr": "api + cache <= 8"
    }
  ],
  "minimal_unsat_core": [
    "C3",
    "C8",
    "C10"
  ]
}
```
