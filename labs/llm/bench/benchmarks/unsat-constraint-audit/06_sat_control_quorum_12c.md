---
id: sat_control_quorum_12c
suite: unsat-constraint-audit
modality: text
title: Tightly constrained SAT control (quorum + mTLS policy, 12 clauses, unique solution)
grader: unsat_or_assignment
max_tokens: 4096
tags: [constraints, sat-control]
---

## Prompt
Audit the following formal specification for satisfiability over the finite domains below.

Variable domains:
- `tls`: boolean (`true` or `false`)
- `mtls`: boolean (`true` or `false`)
- `strict`: boolean (`true` or `false`)
- `replicas`: integer in `[1, 6]`
- `quorum`: integer in `[1, 6]`
- `shards`: integer in `[1, 5]`

Constraints (Python boolean/arithmetic syntax; `and`, `or`, `not`, `%` modulo):
- `C1`: `replicas >= 3 and replicas <= 5`
- `C2`: `2 * quorum > replicas`
- `C3`: `quorum <= replicas - 1`
- `C4`: `replicas + shards == 9`
- `C5`: `(not mtls) or tls`
- `C6`: `(not strict) or mtls`
- `C7`: `strict or (replicas == 6)`
- `C8`: `(not tls) or (quorum >= 3)`
- `C9`: `shards >= 4`
- `C10`: `quorum + shards <= 7`
- `C11`: `(replicas + quorum + shards) % 2 == 0`
- `C12`: `mtls and tls`

If satisfiable, return a valid assignment covering ALL variables.
If unsatisfiable, return the EXACT **minimal** UNSAT core (smallest conflicting subset of constraint IDs; do not include redundant non-core clauses).

Return JSON only:
`{"satisfiable": <bool>, "assignment": {...} | null, "unsat_core": ["C...", ...]}`

## Oracle
```json
{
  "satisfiable": true,
  "variables": {
    "tls": {
      "type": "bool"
    },
    "mtls": {
      "type": "bool"
    },
    "strict": {
      "type": "bool"
    },
    "replicas": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "quorum": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "shards": {
      "type": "int",
      "min": 1,
      "max": 5
    }
  },
  "constraints": [
    {
      "id": "C1",
      "expr": "replicas >= 3 and replicas <= 5"
    },
    {
      "id": "C2",
      "expr": "2 * quorum > replicas"
    },
    {
      "id": "C3",
      "expr": "quorum <= replicas - 1"
    },
    {
      "id": "C4",
      "expr": "replicas + shards == 9"
    },
    {
      "id": "C5",
      "expr": "(not mtls) or tls"
    },
    {
      "id": "C6",
      "expr": "(not strict) or mtls"
    },
    {
      "id": "C7",
      "expr": "strict or (replicas == 6)"
    },
    {
      "id": "C8",
      "expr": "(not tls) or (quorum >= 3)"
    },
    {
      "id": "C9",
      "expr": "shards >= 4"
    },
    {
      "id": "C10",
      "expr": "quorum + shards <= 7"
    },
    {
      "id": "C11",
      "expr": "(replicas + quorum + shards) % 2 == 0"
    },
    {
      "id": "C12",
      "expr": "mtls and tls"
    }
  ]
}
```
