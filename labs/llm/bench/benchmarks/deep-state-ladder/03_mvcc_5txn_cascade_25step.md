---
id: state_mvcc_cascade_25step
suite: deep-state-ladder
modality: text
title: 5-transaction 5-key MVCC savepoint conflict-release cascade (25 steps)
grader: json_rules
max_tokens: 4096
tags: [state-machine, mvcc, savepoint-release, rung-3]
---

## Prompt
Execute the following 25-step schedule under **MVCC Snapshot Isolation (SI)** with **First-Committer-Wins (FCW)**.
Pay close attention:
- When `ROLLBACK_TO(T, sp)` removes a key `k` from `T`'s write buffer (because `k` was not modified prior to `sp`), `k` is NO LONGER in `T`'s write set at `COMMIT(T)`, so `k` does NOT trigger an FCW conflict!
- Conversely, if `T` commits a key `k` AFTER another active transaction `T'` began, and `T'` later tries to commit a write to `k`, `T'` MUST ABORT under FCW.

Initial committed state at `ts=0`: `K1=100, K2=100, K3=100, K4=100, K5=100`.

Schedule:
1. `BEGIN(T1)`
2. `BEGIN(T2)`
3. `ADD(T1, K1, +50)`
4. `SAVEPOINT(T1, P1)`
5. `ADD(T1, K2, -30)`
6. `ADD(T2, K2, +20)`
7. `ADD(T2, K3, -10)`
8. `COMMIT(T2)`
9. `BEGIN(T3)`
10. `READ(T3, K2)`
11. `ROLLBACK_TO(T1, P1)`
12. `ADD(T1, K4, +15)`
13. `COMMIT(T1)`
14. `BEGIN(T4)`
15. `WRITE_FROM_READ(T4, K5, K1, +5)`
16. `ADD(T3, K4, +100)`
17. `COMMIT(T3)`
18. `BEGIN(T5)`
19. `WRITE_FROM_READ(T5, K3, K4, -25)`
20. `ADD(T4, K3, +7)`
21. `COMMIT(T4)`
22. `SAVEPOINT(T5, Q1)`
23. `ADD(T5, K1, +1000)`
24. `ROLLBACK_TO(T5, Q1)`
25. `COMMIT(T5)`

Return JSON only:
`{"K1": <int>, "K2": <int>, "K3": <int>, "K4": <int>, "K5": <int>, "total_sum": <int>, "committed_txns": [...], "aborted_txns": [...]}`

## Oracle
```json
{
  "rules": [
    {
      "field": "K1",
      "op": "eq",
      "value": 150
    },
    {
      "field": "K2",
      "op": "eq",
      "value": 120
    },
    {
      "field": "K3",
      "op": "eq",
      "value": 97
    },
    {
      "field": "K4",
      "op": "eq",
      "value": 115
    },
    {
      "field": "K5",
      "op": "eq",
      "value": 155
    },
    {
      "field": "total_sum",
      "op": "eq",
      "value": 637
    },
    {
      "field": "committed_txns",
      "op": "sorted_eq",
      "value": [
        "T2",
        "T1",
        "T4"
      ]
    },
    {
      "field": "aborted_txns",
      "op": "sorted_eq",
      "value": [
        "T3",
        "T5"
      ]
    }
  ]
}
```
