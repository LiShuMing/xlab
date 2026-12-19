---
id: state_dbsp_cascade_22delta
suite: deep-state-ladder
modality: text
title: 4-epoch cascading DBSP ZSet JOIN + GROUP BY HAVING + DISTINCT (22 deltas)
grader: json_rules
max_tokens: 4096
tags: [state-machine, dbsp, ivm, zset, rung-3]
---

## Prompt
Track two Z-sets (multisets with signed integer weights, initially empty at `t=0`):
- `R(id, dept, score)` with multiplicity `w_R`
- `S(id, factor)` with multiplicity `w_S`

At each epoch `t = 1..4`, apply the delta batches `ΔR` and `ΔS` (weights add; zero-weight tuples disappear).
The materialized view at the end of epoch `t` computes:
1. Z-set equijoin `J = R ⋈_(R.id = S.id) S`, where each matching pair contributes `score * factor * w_R * w_S` to `dept`.
2. `dept_sum[dept]` = total sum across all join pairs for `dept` (0 if no matching join pairs).
3. `active_depts` = sorted list of distinct `dept` values with `dept_sum[dept] >= 30`.

Deltas:
- **Epoch t=1**:
  - `ΔR`: `(1, "eng", 10): +1`, `(2, "eng", 8): +1`, `(3, "ops", 15): +1`, `(4, "sec", 12): +1`
  - `ΔS`: `(1, 2): +1`, `(2, 1): +1`, `(3, 2): +1`
- **Epoch t=2**:
  - `ΔR`: `(2, "eng", 8): +1`, `(4, "sec", 12): +1`, `(5, "ops", 7): +1`
  - `ΔS`: `(4, 2): +1`, `(3, 2): -1`, `(3, 1): +1`
- **Epoch t=3**:
  - `ΔR`: `(1, "eng", 10): -1`, `(5, "ops", 7): +1`
  - `ΔS`: `(2, 1): +1`, `(5, 3): +1`, `(4, 2): -1`
- **Epoch t=4**:
  - `ΔR`: `(3, "ops", 15): -1`, `(4, "sec", 12): +1`
  - `ΔS`: `(4, 1): +1`, `(1, 2): +1`, `(2, 1): -1`

Return JSON only:
`{"t2_active_depts": [...], "t3_active_depts": [...], "t4_eng_sum": <int>, "t4_ops_sum": <int>, "t4_sec_sum": <int>, "t4_active_depts": [...]}`

## Oracle
```json
{
  "rules": [
    {
      "field": "t2_active_depts",
      "op": "sorted_eq",
      "value": [
        "eng",
        "sec"
      ]
    },
    {
      "field": "t3_active_depts",
      "op": "sorted_eq",
      "value": [
        "eng",
        "ops"
      ]
    },
    {
      "field": "t4_eng_sum",
      "op": "eq",
      "value": 16
    },
    {
      "field": "t4_ops_sum",
      "op": "eq",
      "value": 42
    },
    {
      "field": "t4_sec_sum",
      "op": "eq",
      "value": 36
    },
    {
      "field": "t4_active_depts",
      "op": "sorted_eq",
      "value": [
        "ops",
        "sec"
      ]
    }
  ]
}
```
