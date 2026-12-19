---
id: state_mvcc_ssi_19step
suite: deep-state-ladder
modality: text
title: MVCC SI + Savepoint + Write-Skew rw-antidependency cycle detection (19 steps)
grader: json_rules
max_tokens: 4096
tags: [state-machine, mvcc, ssi, write-skew, rung-2]
---

## Prompt
Execute the following 19-step schedule under **MVCC Snapshot Isolation (SI)** with **First-Committer-Wins (FCW)**, and compute all **rw-antidependency edges** among **committed** transactions.

Definitions:
- Same SI + Savepoint + FCW rules: `ROLLBACK_TO(T, sp)` reverts `T`'s write buffer to `sp` (note: keys read before `ROLLBACK_TO` remain in `T`'s read set).
- For two distinct **committed** transactions `Ti` and `Tj`, there is an rw-antidependency edge `"Ti->Tj"` iff `Ti` read some key `k` from its snapshot (not purely its own write), `Tj` wrote `k` in its final committed write set, AND `Tj.commit_ts > Ti.start_ts`.
- `has_write_skew_cycle` is `true` iff the directed graph of `rw_edges` among committed transactions contains a directed cycle.

Initial committed state at `ts=0`: `X=100, Y=80, Z=10`.

Schedule:
1. `BEGIN(T1)`
2. `BEGIN(T2)`
3. `READ(T1, X)`
4. `READ(T1, Y)`
5. `SAVEPOINT(T1, S1)`
6. `WRITE(T1, Z, 999)`
7. `WRITE_FROM_READ(T1, X, Y, -30)`
8. `ROLLBACK_TO(T1, S1)`
9. `WRITE_FROM_READ(T1, X, Y, -20)`
10. `READ(T2, X)`
11. `WRITE_FROM_READ(T2, Y, X, -15)`
12. `BEGIN(T3)`
13. `ADD(T3, Z, +40)`
14. `COMMIT(T1)`
15. `COMMIT(T2)`
16. `BEGIN(T4)`
17. `ADD(T4, Z, +5)`
18. `COMMIT(T4)`
19. `COMMIT(T3)`

Return JSON only:
`{"X": <int>, "Y": <int>, "Z": <int>, "committed_txns": [...], "aborted_txns": [...], "rw_edges": ["Ti->Tj", ...], "has_write_skew_cycle": <bool>}`

## Oracle
```json
{
  "rules": [
    {
      "field": "X",
      "op": "eq",
      "value": 60
    },
    {
      "field": "Y",
      "op": "eq",
      "value": 85
    },
    {
      "field": "Z",
      "op": "eq",
      "value": 15
    },
    {
      "field": "committed_txns",
      "op": "sorted_eq",
      "value": [
        "T1",
        "T2",
        "T4"
      ]
    },
    {
      "field": "aborted_txns",
      "op": "sorted_eq",
      "value": [
        "T3"
      ]
    },
    {
      "field": "rw_edges",
      "op": "sorted_eq",
      "value": [
        "T1->T2",
        "T2->T1"
      ]
    },
    {
      "field": "has_write_skew_cycle",
      "op": "eq",
      "value": true
    }
  ]
}
```
