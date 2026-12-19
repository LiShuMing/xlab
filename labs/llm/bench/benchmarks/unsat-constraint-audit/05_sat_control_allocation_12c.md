---
id: sat_control_allocation_12c
suite: unsat-constraint-audit
modality: text
title: Tightly constrained SAT control (cluster allocation, 12 clauses, tiny feasible set)
grader: unsat_or_assignment
max_tokens: 4096
tags: [constraints, sat-control]
---

## Prompt
Audit the following formal specification for satisfiability over the finite domains below.

Variable domains:
- `cpu`: integer in `[1, 6]`
- `mem`: integer in `[1, 6]`
- `io`: integer in `[1, 6]`
- `net`: integer in `[1, 6]`
- `gpu`: integer in `[1, 6]`

Constraints (Python boolean/arithmetic syntax; `and`, `or`, `not`, `%` modulo):
- `C1`: `cpu + mem + io + net + gpu == 17`
- `C2`: `cpu >= mem + 1`
- `C3`: `mem >= io + 1`
- `C4`: `gpu == 2 * net`
- `C5`: `cpu <= 6 and net >= 2`
- `C6`: `(cpu + io) % 2 == 1`
- `C7`: `mem + net >= 5`
- `C8`: `io >= 2`
- `C9`: `gpu <= 6`
- `C10`: `cpu + gpu <= 10`
- `C11`: `mem != net`
- `C12`: `io + net + gpu <= 10`

If satisfiable, return a valid assignment covering ALL variables.
If unsatisfiable, return the EXACT **minimal** UNSAT core (smallest conflicting subset of constraint IDs; do not include redundant non-core clauses).

Return JSON only:
`{"satisfiable": <bool>, "assignment": {...} | null, "unsat_core": ["C...", ...]}`

## Oracle
```json
{
  "satisfiable": true,
  "variables": {
    "cpu": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "mem": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "io": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "net": {
      "type": "int",
      "min": 1,
      "max": 6
    },
    "gpu": {
      "type": "int",
      "min": 1,
      "max": 6
    }
  },
  "constraints": [
    {
      "id": "C1",
      "expr": "cpu + mem + io + net + gpu == 17"
    },
    {
      "id": "C2",
      "expr": "cpu >= mem + 1"
    },
    {
      "id": "C3",
      "expr": "mem >= io + 1"
    },
    {
      "id": "C4",
      "expr": "gpu == 2 * net"
    },
    {
      "id": "C5",
      "expr": "cpu <= 6 and net >= 2"
    },
    {
      "id": "C6",
      "expr": "(cpu + io) % 2 == 1"
    },
    {
      "id": "C7",
      "expr": "mem + net >= 5"
    },
    {
      "id": "C8",
      "expr": "io >= 2"
    },
    {
      "id": "C9",
      "expr": "gpu <= 6"
    },
    {
      "id": "C10",
      "expr": "cpu + gpu <= 10"
    },
    {
      "id": "C11",
      "expr": "mem != net"
    },
    {
      "id": "C12",
      "expr": "io + net + gpu <= 10"
    }
  ]
}
```
