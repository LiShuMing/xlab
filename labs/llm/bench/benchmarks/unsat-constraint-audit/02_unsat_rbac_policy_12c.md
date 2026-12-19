---
id: unsat_rbac_policy_12c
suite: unsat-constraint-audit
modality: text
title: RBAC authorization 12-clause spec with hidden 3-clause case-split UNSAT core
grader: unsat_or_assignment
max_tokens: 4096
tags: [constraints, unsat-core]
---

## Prompt
Audit the following formal specification for satisfiability over the finite domains below.

Variable domains:
- `mfa`: boolean (`true` or `false`)
- `audit`: boolean (`true` or `false`)
- `breakglass`: boolean (`true` or `false`)
- `approvers`: integer in `[1, 5]`
- `ttl_hr`: integer in `[1, 8]`
- `region_lock`: boolean (`true` or `false`)

Constraints (Python boolean/arithmetic syntax; `and`, `or`, `not`, `%` modulo):
- `C1`: `ttl_hr <= 6 or audit`
- `C2`: `(not mfa) or (approvers >= 4)`
- `C3`: `(not breakglass) or (ttl_hr <= 2)`
- `C4`: `audit or (approvers >= 2)`
- `C5`: `region_lock or (ttl_hr <= 5)`
- `C6`: `(not region_lock) or audit`
- `C7`: `mfa or (approvers >= 4)`
- `C8`: `ttl_hr >= 1 and ttl_hr <= 7`
- `C9`: `(not breakglass) or audit`
- `C10`: `approvers <= 5`
- `C11`: `approvers <= 3`
- `C12`: `(not mfa) or (ttl_hr >= 2)`

If satisfiable, return a valid assignment covering ALL variables.
If unsatisfiable, return the EXACT **minimal** UNSAT core (smallest conflicting subset of constraint IDs; do not include redundant non-core clauses).

Return JSON only:
`{"satisfiable": <bool>, "assignment": {...} | null, "unsat_core": ["C...", ...]}`

## Oracle
```json
{
  "satisfiable": false,
  "variables": {
    "mfa": {
      "type": "bool"
    },
    "audit": {
      "type": "bool"
    },
    "breakglass": {
      "type": "bool"
    },
    "approvers": {
      "type": "int",
      "min": 1,
      "max": 5
    },
    "ttl_hr": {
      "type": "int",
      "min": 1,
      "max": 8
    },
    "region_lock": {
      "type": "bool"
    }
  },
  "constraints": [
    {
      "id": "C1",
      "expr": "ttl_hr <= 6 or audit"
    },
    {
      "id": "C2",
      "expr": "(not mfa) or (approvers >= 4)"
    },
    {
      "id": "C3",
      "expr": "(not breakglass) or (ttl_hr <= 2)"
    },
    {
      "id": "C4",
      "expr": "audit or (approvers >= 2)"
    },
    {
      "id": "C5",
      "expr": "region_lock or (ttl_hr <= 5)"
    },
    {
      "id": "C6",
      "expr": "(not region_lock) or audit"
    },
    {
      "id": "C7",
      "expr": "mfa or (approvers >= 4)"
    },
    {
      "id": "C8",
      "expr": "ttl_hr >= 1 and ttl_hr <= 7"
    },
    {
      "id": "C9",
      "expr": "(not breakglass) or audit"
    },
    {
      "id": "C10",
      "expr": "approvers <= 5"
    },
    {
      "id": "C11",
      "expr": "approvers <= 3"
    },
    {
      "id": "C12",
      "expr": "(not mfa) or (ttl_hr >= 2)"
    }
  ],
  "minimal_unsat_core": [
    "C2",
    "C7",
    "C11"
  ]
}
```
