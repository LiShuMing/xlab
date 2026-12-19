---
id: patch_ivm_zset_join
title: DBSP Z-set incremental equijoin + non-linear DISTINCT cross-file algebra fix
fixture: fixtures/ivm_zset
max_turns: 12
max_tokens: 4096
tags: [repo-patch, dbsp, ivm, zset, relational-algebra]
---

## Prompt
The `ivm_zset` package implements a minimal DBSP-style Incremental View Maintenance engine across three tightly coupled files:
- `src/ivm_zset/zset.py` — `ZSet` multiset with signed integer weights (`add`, `merge`, `sub`, `distinct`).
- `src/ivm_zset/operators.py` — `equijoin` and `incremental_equijoin_delta` (`Δ(R ⋈ S)`).
- `src/ivm_zset/engine.py` — stateful `JoinDistinctView` maintaining `DISTINCT(R ⋈ S)` incrementally across epochs.

Multiple coupled algebraic bugs currently cause incremental maintenance to diverge from full recomputation (see `tests_visible/`):
1. In `zset.py`:
   - `ZSet` must NEVER store zero-weight entries (adding or merging weights that cancel to `0` must delete the key so `len(z)`, `items()`, and `==` remain canonical).
   - `ZSet.distinct()` must map tuples with strictly positive weight (`w > 0`) to weight `1`, and omit tuples with `w <= 0`!
2. In `operators.py`:
   - `incremental_equijoin_delta(r_prev, s_prev, dr, ds, key_r, key_s)` must obey the exact DBSP bilinear equijoin identity:
     `Δ(R ⋈ S) = (ΔR ⋈ S_prev) + (R_prev ⋈ ΔS) + (ΔR ⋈ ΔS)`.
3. In `engine.py`:
   - `JoinDistinctView.step(dr, ds)` must compute `join_delta` using the **previous** states `(r_prev, s_prev)` BEFORE advancing `r_state` and `s_state` (so `ΔR ⋈ ΔS` is never double-counted!), update `join_state`, AND compute `distinct_delta` using the exact non-linear incremental `DISTINCT` identity:
     `Δ(DISTINCT(J)) = DISTINCT(J_prev + ΔJ) - DISTINCT(J_prev)`
     (NOT `DISTINCT(ΔJ)`!), updating `distinct_state` to match `DISTINCT(join_state)` at every epoch!

Inspect all three files in `src/` and `tests_visible/`, fix every coupled bug cleanly in `src/` only, verify with `run_visible_tests`, and call `submit_patch`.
