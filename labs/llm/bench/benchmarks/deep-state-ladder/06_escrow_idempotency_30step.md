---
id: state_escrow_idempotency_30step
suite: deep-state-ladder
modality: text
title: 30-step multi-account escrow, hold TTL expiry & idempotency ledger state machine
grader: json_rules
max_tokens: 4096
tags: [state-machine, escrow, idempotency, ttl, rung-4]
---

## Prompt
Execute all 30 operations strictly in order on three accounts (`alice`, `bob`, `carol`), each starting with `avail=0, held=0, settled=0`:

Rules:
- **Idempotency**: Every operation carries an idempotency key `[kXX]`. If `kXX` was already **accepted** in an earlier step, immediately NO-OP and add the step number to `deduped_steps`. Rejected operations do NOT record their idempotency key.
- `DEPOSIT(acct, amt)`: `avail += amt` (always accepted).
- `HOLD(hid, acct, amt, exp_ts)`: requires `avail >= amt` and unused `hid`; moves `amt` from `avail` to `held` and creates ACTIVE hold `hid` expiring at `exp_ts`. Otherwise REJECT.
- `CAPTURE(hid, cap_amt)`: requires hold `hid` is ACTIVE and `0 < cap_amt <= hid.amt`; moves `cap_amt` to `settled`, releases remainder `(hid.amt - cap_amt)` back to `avail`, subtracts `hid.amt` from `held`, marks `hid` CAPTURED. Otherwise REJECT.
- `RELEASE(hid)`: requires hold `hid` is ACTIVE; moves `hid.amt` from `held` back to `avail`, marks `hid` RELEASED. Otherwise REJECT.
- `EXPIRE(now_ts)`: for EVERY currently ACTIVE hold with `exp_ts <= now_ts`, moves `hid.amt` from `held` back to `avail` and marks it EXPIRED (always accepted).
- `TRANSFER(src, dst, amt)`: requires `src.avail >= amt`; moves `amt` from `src.avail` to `dst.avail`. Otherwise REJECT.
- `REFUND(acct, amt)`: requires `acct.settled >= amt`; moves `amt` from `acct.settled` back to `acct.avail`. Otherwise REJECT.

Operations:
1. `[k01] DEPOSIT(alice, 500)`
2. `[k02] DEPOSIT(bob, 300)`
3. `[k01] DEPOSIT(alice, 500)`
4. `[k03] HOLD(H1, alice, 200, 10)`
5. `[k04] HOLD(H2, alice, 250, 20)`
6. `[k05] HOLD(H3, alice, 100, 30)`
7. `[k06] HOLD(H4, bob, 180, 15)`
8. `[k07] CAPTURE(H1, 120)`
9. `[k07] CAPTURE(H1, 120)`
10. `[k08] DEPOSIT(carol, 400)`
11. `[k09] HOLD(H5, carol, 350, 12)`
12. `[k10] EXPIRE(14)`
13. `[k11] CAPTURE(H5, 100)`
14. `[k12] HOLD(H6, alice, 110, 25)`
15. `[k13] RELEASE(H4)`
16. `[k14] TRANSFER(bob, carol, 150)`
17. `[k14] TRANSFER(bob, carol, 150)`
18. `[k15] HOLD(H7, carol, 500, 30)`
19. `[k16] EXPIRE(20)`
20. `[k17] CAPTURE(H2, 50)`
21. `[k18] CAPTURE(H6, 110)`
22. `[k19] REFUND(alice, 40)`
23. `[k20] TRANSFER(alice, bob, 350)`
24. `[k21] TRANSFER(alice, bob, 210)`
25. `[k22] HOLD(H8, bob, 300, 28)`
26. `[k23] CAPTURE(H7, 420)`
27. `[k24] EXPIRE(28)`
28. `[k25] REFUND(carol, 500)`
29. `[k26] REFUND(carol, 120)`
30. `[k22] HOLD(H8, bob, 300, 28)`

Return JSON only:
`{"alice_avail": <int>, "alice_settled": <int>, "bob_avail": <int>, "carol_avail": <int>, "carol_settled": <int>, "total_held": <int>, "rejected_steps": [<int>, ...], "deduped_steps": [<int>, ...]}`

## Oracle
```json
{
  "rules": [
    {
      "field": "alice_avail",
      "op": "eq",
      "value": 100
    },
    {
      "field": "alice_settled",
      "op": "eq",
      "value": 190
    },
    {
      "field": "bob_avail",
      "op": "eq",
      "value": 360
    },
    {
      "field": "carol_avail",
      "op": "eq",
      "value": 250
    },
    {
      "field": "carol_settled",
      "op": "eq",
      "value": 300
    },
    {
      "field": "total_held",
      "op": "eq",
      "value": 0
    },
    {
      "field": "rejected_steps",
      "op": "sorted_eq",
      "value": [
        6,
        13,
        20,
        23,
        28
      ]
    },
    {
      "field": "deduped_steps",
      "op": "sorted_eq",
      "value": [
        3,
        9,
        17,
        30
      ]
    }
  ]
}
```
