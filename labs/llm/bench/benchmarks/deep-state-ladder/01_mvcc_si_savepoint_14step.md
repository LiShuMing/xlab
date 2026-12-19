---
id: state_mvcc_si_14step
suite: deep-state-ladder
modality: text
title: MVCC Snapshot Isolation with savepoint rollback and First-Committer-Wins abort (14 steps)
grader: json_rules
max_tokens: 4096
tags: [state-machine, mvcc, snapshot-isolation, rung-1]
---

## Prompt
Execute the following 14-step transaction schedule under **MVCC Snapshot Isolation (SI)** with **First-Committer-Wins (FCW)**:
- Each `BEGIN(T)` takes a snapshot at the latest committed sequence number.
- `READ(T, k)` reads `T`'s own uncommitted write to `k` if present, otherwise `T`'s snapshot version of `k`.
- `ADD(T, k, d)` reads `k` (same visibility rule) and writes `k = val + d` into `T`'s write buffer.
- `WRITE_FROM_READ(T, dst, src, d)` reads `src` (same visibility rule) and writes `dst = val + d`.
- `SAVEPOINT(T, sp)` snapshots `T`'s current write buffer; `ROLLBACK_TO(T, sp)` restores `T`'s write buffer to `sp` (keeping `T` active).
- `COMMIT(T)` checks FCW: if ANY key currently in `T`'s write buffer was committed by another transaction strictly after `T`'s snapshot timestamp, `T` ABORTS (none of `T`'s writes take effect); otherwise all keys currently in `T`'s write buffer commit atomically.

Initial committed state at `ts=0`: `A=100, B=200, C=50`.

Schedule:
1. `BEGIN(T1)`
2. `BEGIN(T2)`
3. `ADD(T1, A, -40)`
4. `SAVEPOINT(T1, SP1)`
5. `WRITE(T1, B, 500)`
6. `ROLLBACK_TO(T1, SP1)`
7. `ADD(T2, A, +15)`
8. `COMMIT(T2)`
9. `COMMIT(T1)`
10. `BEGIN(T3)`
11. `READ(T3, A)`
12. `ADD(T3, B, +25)`
13. `WRITE_FROM_READ(T3, C, A, +10)`
14. `COMMIT(T3)`

Return JSON only:
`{"A": <int>, "B": <int>, "C": <int>, "t3_read_A": <int>, "aborted_txns": ["T..."]}`

## Oracle
```json
{
  "rules": [
    {
      "field": "A",
      "op": "eq",
      "value": 115
    },
    {
      "field": "B",
      "op": "eq",
      "value": 225
    },
    {
      "field": "C",
      "op": "eq",
      "value": 125
    },
    {
      "field": "t3_read_A",
      "op": "eq",
      "value": 115
    },
    {
      "field": "aborted_txns",
      "op": "sorted_eq",
      "value": [
        "T1"
      ]
    }
  ]
}
```
