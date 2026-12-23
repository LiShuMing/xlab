# Confirmed bugs — labs/llm-system/engine

Specular confirmed 22 bugs (4 Critical, 8 High, 10 Medium) in this revision.

| Bug | What happens | Reproduction | Severity | Why it matters |
|---|---|---|---|---|
| [Bug 1](#bug-1-stale-needed_blocks-snapshot-after-shared-tail-sibling-preemption-causes-spurious-memoryerror-and-liveness-failure) | Shared-prefill groups with unaligned prompts abort tight-pool batches with out-of-memory errors | Public API (`repro/test_bugMC-1_stale_needed_blocks_oom.py`) | Critical | Valid shared-prefill groups with non-aligned prompts in tight KV pools trigger uncaught MemoryError in ContinuousBatchingEngine.step and run_until_complete across all policies and preemption modes, permanently aborting the entire serving batch with zero completions. Total batch availability loss on valid requests warrants Critical. |
| [Bug 2](#bug-2-double-counted-tail-block-cow-reservation-across-shared-prefill-siblings-triggers-unnecessary-preemptions) | Shared-prefill groups with unaligned prompts suffer unnecessary preemptions and cache evictions in tight pools | Public API (`repro/test_bugMC-2_cow_over_preempt.py`) | Medium | Shared-prefill groups with non-aligned prompts in tight pools trigger avoidable preemptions, redundant prompt recomputation, swap I/O, blocked admissions, and prefix-cache evictions via ContinuousBatchingEngine.step. Because generated outputs remain correct and all requests still complete, the bounded efficiency degradation warrants Medium. |
| [Bug 3](#bug-3-non-deduplicating-radixprefixcache-insertion-traps-unpinned-ancestor-behind-live-child-causing-eviction-deadlock-and-spurious-memoryerror) | Concurrent requests sharing an uncached prefix deadlock prefix-cache eviction and crash serving batches | Public API (`repro/test_bugMC-3_radix_ancestor_eviction_deadlock.py`) | Critical | Concurrent uncached requests sharing a prefix via ContinuousBatchingEngine with RadixPrefixCache trap an unpinned ancestor block behind a live child, deadlocking cache eviction and raising uncaught MemoryError. Retrying step fails permanently without recovery, wedging the serving engine and warranting Critical. |
| [Bug 4](#bug-4-duplicate-block_id-insertion-under-distinct-radixprefixcache-paths-causes-permanent-eviction-deadlock-unrecoverable-even-by-clear) | Caching the same memory block under two prefix paths permanently leaks it past cache clears | Public API (`repro/test_bugMC-4_radix_dup_block_deadlock.py`) | High | Inserting the same physical block under distinct RadixPrefixCache paths—via direct insert_sequence_blocks calls or colliding active sequence IDs in ContinuousBatchingEngine—permanently leaks blocks that survive evict and clear, causing future MemoryError. Permanent capacity loss bounded to duplicate block insertion warrants High. |
| [Bug 5](#bug-5-phase-5-shared-prefill-group-fork-unconditionally-exceeds-max_running_seqs) | Forking shared-prefill groups permanently exceeds the configured concurrent-sequence limit across decode steps | Public API (`repro/test_bugMC-5_group_exceeds_max_running.py`) | Medium | Forking shared-prefill children in ContinuousBatchingEngine.add_group_request unconditionally pushes running sequences above max_running_seqs for all remaining decode steps, executing oversized model batches, triggering avoidable preemptions, and blocking swap-in. Because requests still finish with intact outputs, the scheduling-bound breach warrants Medium. |
| [Bug 6](#bug-6-phase-3-admits-waiting-requests-while-swapped-queue-is-non-empty-violating-swap-in-priority) | New waiting requests bypass and indefinitely starve swapped-out sequences under swap preemption | Public API (`repro/test_bugMC-6_swap_priority_starvation.py`) | High | Under swap preemption in ContinuousBatchingEngine.step, smaller waiting requests bypass swapped-out sequences, causing severe inter-token latency spikes, extra preemptions, and indefinite starvation while steady arrivals continue. Unbounded starvation of preempted requests under continuous load, while other requests proceed, warrants High. |
| [Bug 7](#bug-7-sequencerequestremaining_tokens-cancels-lenprompt_ids-causing-sjf-scheduling-inversions) | Shortest-job-first scheduling ignores uncomputed prompt and replay tokens, starving shorter requests | Public API (`repro/test_bugMC-7_sjf_remaining_tokens.py`) | Medium | Under sjf scheduling in ContinuousBatchingEngine and PagedRolloutEngine, ignoring uncomputed prompt and recompute-replay tokens in remaining_tokens causes head-of-line blocking, inverted completion order, running-queue starvation, and inverted preemptions. Because outputs and block conservation remain intact, the policy and latency degradation warrants Medium. |
| [Bug 8](#bug-8-recompute-preempted-sequence-is-immediately-re-admitted-in-phase-3-of-the-same-step) | Preempted requests immediately re-enter the same step under recompute preemption, causing sustained thrashing | Public API (`repro/test_bugMC-8_same_step_preempt_readmit.py`) | Medium | Under default recompute preemption in ContinuousBatchingEngine.step with chunked prefill and tight KV pools, a preempted request is re-admitted in the same step, causing sustained recompute thrashing, degraded co-running latency, and inflated telemetry. Because requests eventually finish with correct outputs, this warrants Medium. |
| [Bug 9](#bug-9-non-atomic-blockmanagerallocate_slots_with_cow-leaves-uncopied-uninitialized-cow-block-and-stale-seq_lens-after-mid-loop-memoryerror) | Mid-allocation out-of-memory errors leave forked sequences reading uncopied memory blocks and wrong outputs | Public API (`repro/test_bugMC-9_cow_midloop_oom.py`) | High | A mid-loop MemoryError in direct PagedKVCache.allocate_slots_with_cow calls leaves a forked sequence pointing to an uncopied block with uninitialized or stale KV tensors, silently corrupting logits and outputs while check_invariants passes. Silent data corruption bounded to direct KV callers warrants High. |
| [Bug 10](#bug-10-pagedkvcacheswap_in_sequence-permanently-leaks-physical-blocks-on-layer-copy-failure-or-active-seq_id-overwrite) | Swap-in copy failures or active identifier overwrites permanently leak memory blocks and stall future requests | Public API (`repro/test_bugMC-10_swap_in_leak.py`) | Critical | A layer copy failure or active sequence-ID overwrite in PagedKVCache.swap_in_sequence (directly or during ContinuousBatchingEngine swap preemption) permanently leaks physical blocks undetected by check_invariants, drops the swapped sequence on copy failure, and stalls future full-pool engine requests until restart, warranting Critical. |
| [Bug 11](#bug-11-speculative_generate-overflows-model-max_seq_len-rope-tables-at-p--max_new_tokens--max_seq_len--1) | Speculative decoding crashes with positional-embedding shape errors at the maximum context length boundary | Public API (`repro/test_bugMC-11_spec_rope_overflow.py`) | High | Calling speculative_generate at the valid maximum context boundary where prompt plus max_new_tokens equals max_seq_len plus one crashes with an unhandled RoPE RuntimeError whenever two or more draft tokens are proposed, aborting generation with zero output. Bounded per-call availability failure warrants High. |
| [Bug 12](#bug-12-speculative_generate-dynamic_gammatrue-stops-drafting-below-min_gamma-when-gamma--min_gamma) | Dynamic speculative decoding stops drafting below the minimum draft limit when base draft length is smaller | Public API (`repro/test_bugMC-12_dynamic_gamma_bounds.py`) | Medium | Calling speculative_generate with dynamic_gamma enabled and gamma below min_gamma (including default gamma with larger min_gamma) halts drafting below min_gamma every round, increasing target forward passes and distorting metrics. Because token outputs remain lossless, this bounded performance regression warrants Medium. |
| [Bug 13](#bug-13-missing-seq_id-uniqueness-check-in-add_request--add_group_request-causes-active-kv-collision-and-block-leaks) | Submitting duplicate active sequence identifiers corrupts outputs, leaks memory blocks, and crashes batch steps | Public API (`repro/test_bugCR-D-10_seq_id_collision.py`) | Critical | Submitting a duplicate active sequence ID or overlapping group base ID to ContinuousBatchingEngine.add_request or add_group_request silently corrupts outputs across colliding requests, permanently leaks physical blocks, orphans forked children, and wedges or crashes step. Severe cross-request corruption and availability loss warrant Critical. |
| [Bug 14](#bug-14-negative-num_new_tokens-silently-shrinks-blockmanagerseq_lens-without-freeing-blocks) | Passing negative token counts to direct block allocation shrinks sequence lengths and corrupts reads | Public API (`repro/test_bugCR-D-11_negative_num_new_tokens.py`) | Medium | Passing a negative token count to direct PagedKVCache or BlockManager slot-allocation APIs silently shrinks seq_lens without freeing blocks, risking KV overwrites, wrong logits, and IndexError while check_invariants passes. Impact is bounded to invalid arguments on direct lower-level APIs, warranting Medium. |
| [Bug 15](#bug-15-failed-phase-3-admission-repeatedly-mutates-radixprefixcache-hit-counters-and-distorts-lfu-eviction) | Repeatedly failed admission attempts inflate prefix-cache counters and evict hot prefixes | Public API (`repro/test_bugCR-D-14_failed_admit_lfu_eviction.py`) | Medium | Repeatedly failing to admit a stalled waiting request in ContinuousBatchingEngine.step inflates RadixPrefixCache hit counts, refreshes recency, and skews hit_rate, causing eviction of hot prefixes and avoidable prompt recomputation. Because output correctness is preserved, this cache-efficiency and telemetry defect warrants Medium. |
| [Bug 16](#bug-16-blockmanager-safety-guards-use-assert-stripped-under-python--o-and-check_invariants-misses-orphaned-blocks-and-seq_lens-desync) | Running without assertions disables memory-manager safety guards while invariant checks miss leaks and length mismatches | Public API (`repro/test_bugCR-D-16_block_manager_asserts_and_invariants.py`) | High | Running ContinuousBatchingEngine or BlockManager under python -O strips assert-based memory guards, turning duplicate sequence IDs or refcount errors into silent KV aliasing, wrong tokens, and permanent block leaks; check_invariants also silently passes on orphaned blocks and seq_lens desync under normal execution, warranting High. |
| [Bug 17](#bug-17-speculative_generate-allocates-draft_kv-with-target_model-dtype-crashing-on-mixed-dtype-targetdraft-pairs) | Speculative decoding crashes during draft prefill when target and draft models use different data types | Public API (`repro/test_bugCR-D-17_mixed_dtype_draft_kv.py`) | High | Calling speculative_generate with a mixed-dtype target and draft model pair immediately crashes with an unhandled RuntimeError in scaled dot-product attention during draft prefill, returning zero tokens in both greedy and sampling modes. Complete failure for mixed-precision model pairs warrants High. |
| [Bug 18](#bug-18-stochastic-speculative-rejection-sampling-and-_token_entropy-have-zero-support-clamp-bias-nan-overflow-and-low-temperature-flaws) | Stochastic speculative decoding accepts zero-probability or overflow tokens and collapses dynamic drafting below temperature one | Public API (`repro/test_bugCR-D-18_speculative_sampling.py`) | High | Calling speculative_generate with positive temperature can permanently emit impossible zero-probability tokens or accept arbitrary wrong draft tokens on NaN overflow, crashes at tiny temperatures, and collapses dynamic_gamma for all temperatures below one. Core sampling-correctness breakage bounded per call warrants High. |
| [Bug 19](#bug-19-moeffn-routing_modeuniform-uses-batch-local-token-offsets-breaking-greedy-speculative-parity) | Uniform expert routing in sparse mixture-of-experts models breaks speculative parity and batch invariance | Public API (`repro/test_bugCR-D-19_moe_uniform_routing_parity.py`) | High | Enabling uniform routing via MiniLLM.set_moe_routing_mode breaks batch-invariant expert assignment, permanently producing wrong greedy tokens and cross-request output interference in speculative_generate, ContinuousBatchingEngine, and cached decoding. Severe silent output corruption bounded to this non-default routing mode warrants High. |
| [Bug 20](#bug-20-_compute_step_outputs-advances-seeded-per-sequence-prng-on-non-emitting-chunks-breaking-chunked-prefill-and-group-seed-parity) | Seeded stochastic sampling advances random generators on non-emitting chunks, breaking reproducible outputs | Public API (`repro/test_bugCR-D-20_prng_advance_non_emitting_chunks.py`) | Medium | Seeded stochastic requests in ContinuousBatchingEngine advance their per-sequence PRNG on non-emitting chunks, permanently breaking deterministic reproducibility across chunked prefill, recompute replay, and same-seed groups. Because outputs remain valid stochastic samples and greedy decoding is unaffected, this reproducibility defect warrants Medium. |
| [Bug 21](#bug-21-_validate_request-fails-to-reject-temperaturefloatnan-silently-sampling-at-t10) | Not-a-number sampling temperatures bypass batch request validation and silently sample at temperature one | Public API (`repro/test_bugCR-D-21_nan_temperature.py`) | Medium | Submitting a NaN temperature to ContinuousBatchingEngine.add_request or add_group_request bypasses validation and silently completes using T=1.0 stochastic sampling instead of raising ValueError. Because the defect requires invalid NaN input and does not corrupt engine state or other requests, this warrants Medium. |
| [Bug 22](#bug-22-speculative_generate-lacks-input-validation-for-negative-temperature-and-mismatched-vocab_size) | Speculative decoding accepts negative or non-finite temperatures and mismatched vocabularies, causing silent fallbacks or late crashes | Public API (`repro/test_bugCR-D-22_speculative_input_validation.py`) | Medium | Calling speculative_generate with negative, infinite, or NaN temperature or mismatched target and draft vocabulary sizes bypasses upfront validation, silently running greedy, uniform, or cross-vocabulary decoding or crashing late after prefill. Impact is limited to invalid caller inputs without persistent corruption, warranting Medium. |

## Bug 1: Stale `needed_blocks` Snapshot After Shared-Tail Sibling Preemption Causes Spurious `MemoryError` and Liveness Failure

**Location**: `src/infer_engine/scheduler.py:456-477`

### Impact

Callers of `ContinuousBatchingEngine.step()` and `ContinuousBatchingEngine.run_until_complete()` (`src/infer_engine/scheduler.py:672-677`) suffer a fatal, spurious `MemoryError("Single sequence seq_id=... exceeds entire KV block pool!")` whenever a shared-prefill rollout group (`add_group_request`) with a non-block-aligned prompt runs in a tight KV block pool (`num_free_blocks == 0`) where each individual sequence fits in the pool. Neither sibling completes (`len(engine.finished) == 0`); `run_until_complete()` does not catch `MemoryError`, so the entire serving batch aborts permanently in both `"recompute"` and `"swap"` preemption modes, across all scheduling policies (`"fifo"`, `"sjf"`, `"decode_priority"`), and with or without `RadixPrefixCache`.

Conditionally, when additional unrelated sequences are also running alongside the shared-tail siblings, the stale `needed_blocks` snapshot can also trigger unnecessary preemptions of unrelated sequences before either freeing an unneeded block or hitting the fatal `MemoryError`.

### Trigger scenario

Required configuration:
- `PagedKVCache` with a tight block pool where a single sequence fits, e.g. `num_blocks = 2`, `block_size = 2` (total capacity 4 tokens; also reproduced with `num_blocks = 2, block_size = 8`).
- `ContinuousBatchingEngine` with `max_num_batched_tokens = 4`, `max_running_seqs = 2`, `preemption_mode = "recompute"` or `"swap"`, `scheduling_policy = "fifo"` (or `"sjf"` / `"decode_priority"`), with or without `RadixPrefixCache`.

Shortest sequence:
1. Submit a shared-prefill group whose prompt length is not a multiple of `block_size` and whose single-sequence footprint fits within the KV pool: `engine.add_group_request(prompt_ids=[1, 2, 1], n=2, max_new_tokens=2, temperature=0.0)`. Both `seq_id=0` (leader) and `seq_id=1` (child) pass `_validate_request()` (`3 + 2 - 1 = 4 <= 2 * 2`).
2. Call `engine.step()` (Step 1): `seq_id=0` prefills 3 prompt tokens into physical blocks `[0, 1]` (`num_free_blocks == 0`, `refcounts == [1, 1]`). In Phase 5, prefill completion forks `seq_id=1` via `paged_kv.fork_sequence(0, 1)`, so both siblings share the full block `0` and the partially filled tail block `1` (`refcounts == [2, 2]`, `seq_lens == {0: 3, 1: 3}`). Both emit their first generated token and remain in `engine.running` (`[seq_1, seq_0]`).
3. Call `engine.run_until_complete()` (entering Step 2): Phase 1 inspects the first running sibling (`seq_id=1`, `chunk_len = 1`). `blocks_needed_for_append(1, 1)` returns `1` because tail block `1` is partially filled and shared (`refcounts[1] == 2`). Since `num_free_blocks == 0`, Phase 1 pops and preempts the other sibling (`seq_id=0`). Preemption decrements `refcounts` from `[2, 2]` to `[1, 1]`, returning `0` blocks to `free_blocks` while dropping `seq_id=1`'s true block demand from `1` to `0`. Phase 1 does not recompute `needed_blocks`, re-checks stale `needed_blocks == 1` against `num_free_blocks == 0`, hits `len(self.running) <= 1`, and raises `MemoryError`.

### Root cause

In `src/infer_engine/scheduler.py` (`src/infer_engine/scheduler.py:456-477` in uninstrumented `HEAD` `f050d38`; lines `531-601` with trace hooks), `ContinuousBatchingEngine.step()` Phase 1 snapshots `needed_blocks` once before entering the preemption `while` loop:

```python
needed_blocks = self.manager.blocks_needed_for_append(req.seq_id, chunk_len)
while not self._ensure_free_blocks(reserved_blocks + needed_blocks):
    if len(self.running) <= 1:
        raise MemoryError(
            f"Single sequence seq_id={req.seq_id} exceeds entire KV block pool!"
        )
    victim = self.running.pop()
    ...
    self._preempt_one(victim)
    if i >= len(self.running):
        break
```

In `src/infer_engine/paged_kv.py` (`src/infer_engine/paged_kv.py:90-106` in `HEAD`; lines `94-110` in the worktree), `BlockManager.blocks_needed_for_append()` adds `+1` when `cur_len % self.block_size != 0 and cur_blocks > 0 and self.refcounts[table[-1]] > 1` to budget a tail-block copy-on-write (COW). When `_preempt_one(victim)` frees a sibling sharing that partial tail block (via `manager.free_sequence` in `"recompute"` mode or `paged_kv.swap_out_sequence` in `"swap"` mode), `dec_ref()` lowers the tail block's refcount from `2` to `1` without freeing any block (`num_free_blocks` stays `0`). Because `req` now exclusively owns its partial tail block, its true `blocks_needed_for_append(req.seq_id, chunk_len)` becomes `0`, and no COW block is required. However, because `needed_blocks` is never refreshed after `_preempt_one(victim)`, the loop continues evaluating `_ensure_free_blocks(reserved_blocks + 1)` against `0` free blocks, exhausts `self.running` down to `len(self.running) == 1`, and wrongly concludes that the surviving single sequence exceeds the entire KV pool.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 18/18 |

- **Test path**: `repro/test_bugMC-1_stale_needed_blocks_oom.py`
- **Method**: Level 0 (`Public API`) — no timing hooks, no state injection, no source modifications.
- **Exact command**:
```bash
set -o pipefail; timeout -k 10s 5m env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONPATH=confirmation/shared-worktree/src labs/llm-system/engine/.venv/bin/python repro/test_bugMC-1_stale_needed_blocks_oom.py < /dev/null 2>&1 | tee repro/MC-1.log
```
- **Decisive verbatim output** (full log in Bug 1.log (`repro/MC-1.log`)):
```text
Ran 4 tests in 0.220s

OK
[TRIGGERED] recompute_fifo_trial_1: raised MemoryError('Single sequence seq_id=1 exceeds entire KV block pool!') | survivor=seq_id=1 pre_demand=1 post_demand=0 refcounts=[1, 1] free=0 preemptions=1 finished=0
[BATCH] Public API (recompute, MC exact params): 5/5
[TRIGGERED] swap_fifo_trial_1: raised MemoryError('Single sequence seq_id=1 exceeds entire KV block pool!') | survivor=seq_id=1 pre_demand=1 post_demand=0 refcounts=[1, 1] free=0 preemptions=1 finished=0
[BATCH] Public API (swap, MC exact params): 5/5
[TRIGGERED] recompute_sjf: raised MemoryError('Single sequence seq_id=0 exceeds entire KV block pool!') | survivor=seq_id=0 pre_demand=1 post_demand=0 refcounts=[1, 1] free=0 preemptions=1 finished=0
[TRIGGERED] recompute_decode_priority: raised MemoryError('Single sequence seq_id=0 exceeds entire KV block pool!') | survivor=seq_id=0 pre_demand=1 post_demand=0 refcounts=[1, 1] free=0 preemptions=1 finished=0
[TRIGGERED] swap_sjf: raised MemoryError('Single sequence seq_id=0 exceeds entire KV block pool!') | survivor=seq_id=0 pre_demand=1 post_demand=0 refcounts=[1, 1] free=0 preemptions=1 finished=0
[TRIGGERED] recompute_with_prefix_cache_lru: raised MemoryError('Single sequence seq_id=1 exceeds entire KV block pool!') | survivor=seq_id=1 pre_demand=1 post_demand=0 refcounts=[2, 1] free=0 preemptions=1 finished=0
[TRIGGERED] swap_with_prefix_cache_lfu: raised MemoryError('Single sequence seq_id=1 exceeds entire KV block pool!') | survivor=seq_id=1 pre_demand=1 post_demand=0 refcounts=[2, 1] free=0 preemptions=1 finished=0
[TRIGGERED] recompute_n3_siblings: raised MemoryError('Single sequence seq_id=1 exceeds entire KV block pool!') | survivor=seq_id=1 pre_demand=1 post_demand=0 refcounts=[1, 1] free=0 preemptions=2 finished=0
[TRIGGERED] recompute_block_size_8_prompt_11_maxnew_5: raised MemoryError('Single sequence seq_id=1 exceeds entire KV block pool!') | survivor=seq_id=1 pre_demand=1 post_demand=0 refcounts=[1, 1] free=0 preemptions=1 finished=0
[TRIGGERED] swap_block_size_8_prompt_11_maxnew_5: raised MemoryError('Single sequence seq_id=1 exceeds entire KV block pool!') | survivor=seq_id=1 pre_demand=1 post_demand=0 refcounts=[1, 1] free=0 preemptions=1 finished=0
[BATCH] Public API (extended matrix): 8/8
```
- **Observed vs. expected**: Observed: after preempting the sibling (`preemptions=1`, `refcounts=[1, 1]`), the surviving request's actual demand is `post_demand=0`, yet `run_until_complete()` raises `MemoryError('Single sequence seq_id=1 exceeds entire KV block pool!')` with `finished=0`. Expected: after preempting one sibling, Phase 1 sees `needed_blocks == 0`, schedules the survivor to finish in-place using its remaining tail-block slot, frees its blocks, and subsequently recomputes or swaps in the preempted sibling so all group requests finish with exact greedy parity.
- **Negative controls**: In `test_04_controls_valid_workloads_complete_cleanly`, (a) a single sequence (`n=1`) in the identical `2x2` pool, (b) two independent `add_request` calls in the identical `2x2` pool, (c) `n=2` in a `3x2` pool (`preemptions=1`), and (d) `n=2` in a `4x2` pool (`cow_copies=1`) all completed cleanly with exact greedy parity `ref=[107, 212]` and zero leaked blocks:
```text
[CONTROL] single-seq (n=1, 2x2), two-independent-reqs (2x2), n=2 (3x2, preemptions=1), and n=2 (4x2, cow_copies=1) all completed with exact greedy parity ref=[107, 212]
```

### Suggested fix

In `ContinuousBatchingEngine.step()` Phase 1 (`src/infer_engine/scheduler.py:456-477` in `HEAD`), recompute `needed_blocks` (and `reserved_blocks` for already-scheduled sequences in `scheduled`, in case an earlier scheduled sibling also shared the victim's tail block) immediately after `self._preempt_one(victim)` whenever `i < len(self.running)`:

```python
self._preempt_one(victim)
if i >= len(self.running):
    break
reserved_blocks = sum(
    self.manager.blocks_needed_for_append(s_req.seq_id, len(s_toks))
    for s_req, s_toks, _ in scheduled
)
needed_blocks = self.manager.blocks_needed_for_append(req.seq_id, chunk_len)
```

Note: This suggested fix was **not** tested in-tree because `shared-worktree` is a read-only checkout.

## Bug 2: Double-Counted Tail-Block COW Reservation Across Shared-Prefill Siblings Triggers Unnecessary Preemptions

**Conditions** · Output tokens remain correct, but extra recomputation, swap transfers, and cache misses persist

**Location**: `src/infer_engine/scheduler.py:456,463-484`; `src/infer_engine/paged_kv.py:90-106` (instrumented worktree: `scheduler.py:531,573-608`; `paged_kv.py:94-110`)

### Impact

Callers of `ContinuousBatchingEngine.step()` and `ContinuousBatchingEngine.run_until_complete()` running shared-prefill groups (`add_group_request`) with non-block-aligned prompts under tight KV pools suffer permanent scheduling, compute, I/O, and cache-efficiency regressions even when physical free blocks exactly cover actual Phase-4 Copy-on-Write (COW) demand:

- **Default `preemption_mode="recompute"`**: Unnecessarily preempts a sibling (`total_preemptions == 1`, `leader.preempt_count == 1`), discards its cached prompt KV, forces a full prompt recomputation (`total_prefill_tokens == 2 * len(prompt)` instead of `len(prompt)`, violating the documented single-prefill shared-group guarantee), leaves the available free block unused during that step (`total_cow_copies == 0`), and adds an extra forward iteration (`step_count == 3` vs `2`).
- **`preemption_mode="swap"`**: Unnecessarily swaps out a sibling to CPU and swaps it back in on a later step (`total_preemptions == 1`, `total_swap_out_ms > 0`, `total_swap_in_ms > 0`, `step_count == 3` vs `2`), even though swapping out a shared sibling frees zero GPU blocks.
- **With `RadixPrefixCache`**: Causes `_ensure_free_blocks()` to unnecessarily evict an unpinned cached prefix block (`total_evictions == 1`), producing a permanent downstream cache miss (`prefix_hit_tokens == 0` instead of `block_size`).
- **Stale `reserved_blocks` after preemption**: Once preemption drops a shared tail block's refcount to `1`, the remaining already-scheduled sibling's true COW need drops from `1` to `0`, yet `reserved_blocks` is not decremented. This blocks admission of a waiting request in Phase 3 (or swap-in in Phase 2) during the same step while a free block sits idle, and causes cascading over-preemption when `n >= 3` siblings share a tail block (preempting 2 of 3 siblings when 1 free block suffices for 2 siblings to run concurrently).

Generated token parity is unaffected because recompute/swap replays the preempted sequence later, but the extra preemptions, redundant prefill compute, swap I/O, extra steps, blocked admissions, and prefix-cache evictions are permanent and unrecovered.

### Trigger scenario

Required configuration: `PagedKVCache` with `num_blocks = 3, block_size = 2`; `ContinuousBatchingEngine` with `max_num_batched_tokens = 4, max_running_seqs = 4, preemption_mode = "recompute"` (or `"swap"`).

1. Submit a shared-prefill group of `n = 2` rollouts with a non-block-aligned prompt of length `3` and `max_new_tokens = 2` via `engine.add_group_request(prompt_ids=[1, 2, 1], n=2, max_new_tokens=2, temperature=0.0)`.
2. Run **Step 1** (`engine.step()`):
   - Leader `seq 0` prefills 3 tokens into 2 physical blocks (`b0`, `b1`); 1 free block (`b2`) remains.
   - Phase 5 forks `seq 1` from `seq 0` (`page_tables[0] == page_tables[1] == [b0, b1]`, `refcounts = [2, 2, 0]`). Both emit token 1, leaving `running = [seq 1, seq 0]` with `seq_lens = {0: 3, 1: 3}` and `num_free_blocks = 1`.
3. Run **Step 2** (`engine.step()`):
   - Actual Phase-4 demand to append 1 token to both siblings is **1** physical block: `seq 1` triggers COW on partial tail block `b1` (allocates `b2`, drops `refcounts[b1]` from `2` to `1`), and `seq 0` then observes `refcounts[b1] == 1` and reuses `b1` in place.
   - Instead, Phase 1 reserves `+1` for `seq 1` (`reserved_blocks = 1`), then queries `blocks_needed_for_append(0, 1)` against unchanged `refcounts[b1] == 2`, gets `+1`, checks `_ensure_free_blocks(2)` against `num_free_blocks == 1`, fails, and preempts `seq 0`.
   - Preempting `seq 0` frees 0 blocks (`seq 1` still holds `b0, b1`) and drops `refcounts[b1]` to `1`, making `seq 1`'s true Phase-4 demand `0`, yet `reserved_blocks` remains stale at `1` through Phases 2–3 while `b2` goes unused in Phase 4.

The same trigger scales directly to larger groups (e.g., `n = 8, prompt_len = 23, block_size = 16, num_blocks = 9`), `RadixPrefixCache` pools (`num_blocks = 4` with 1 unpinned cached block), `n = 3` cascading over-preemption (`num_blocks = 3`), and same-step waiting admission under `scheduling_policy = "sjf"`.

### Root cause

In `src/infer_engine/scheduler.py#L446-L486` (worktree `src/infer_engine/scheduler.py:507-625`), Phase 1 computes each running sequence's block requirement independently against static pre-Phase-4 reference counts and sums them into `reserved_blocks`:

1. **Per-sequence independent COW summation (`scheduler.py:456, 484`; `paged_kv.py:90-106`)**: `BlockManager.blocks_needed_for_append(seq_id, num_new_tokens)` returns `new_blocks + 1` whenever `cur_len % block_size != 0` and `refcounts[table[-1]] > 1`. Because `RadixPrefixCache.insert_sequence_blocks()` (`prefix_cache.py:90`) only indexes full blocks, a partial tail block's refcount equals the exact number of active sequences sharing it. During Phase 4, `BlockManager.allocate_slots_with_cow()` (paged_kv.py:156-163 (`src/infer_engine/paged_kv.py#L156-L163`)) immediately calls `self.dec_ref(old_bid)` after each sibling COWs, so for `k >= 2` scheduled siblings sharing a tail block with `refcount == k`, only `k - 1` COW copies occur and the final sibling reuses `old_bid` in place. Phase 1 neither tracks a virtual post-COW refcount per shared tail block nor accounts for the last sharer's in-place reuse, over-reserving by 1 block per shared tail block whose scheduled sharers cover its refcount.
2. **Stale `reserved_blocks` after preemption (`scheduler.py:463-475`)**: When `_preempt_one(victim)` calls `free_sequence(victim.seq_id)` (or `swap_out_sequence`), it decrements `refcounts[tail_bid]` for any tail block shared with already-scheduled siblings. Phase 1 only subtracts `victim`'s own contribution if `victim` was in `scheduled`; it never reduces `reserved_blocks` for already-scheduled siblings whose tail block dropped from `refcount == 2` to `refcount == 1`. The stale `reserved_blocks` then carries into subsequent Phase-1 iterations as well as Phase 2 (swap-in) and Phase 3 (waiting admission).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugMC-2_cow_over_preempt.py`
- **Source modifications**: None (pure Level 0 public API).
- **Exact command**:
```bash
timeout -k 10s 5m env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 labs/llm-system/engine/.venv/bin/python -u repro/test_bugMC-2_cow_over_preempt.py < /dev/null 2>&1 | tee confirmation/MC-2/repro.log
```
- **Decisive verbatim output** (from `confirmation/MC-2/repro.log`):
```text
[CONTROL recompute num_blocks=4] peak_used_blocks=3 cow_copies=1 preemptions=0 prefill_tokens=3 recomputed=0 steps=2
[BUG recompute num_blocks=3] after_step1={'running': [1, 0], 'free_blocks': 1, 'refcounts': [2, 2, 0], 'per_seq_blocks_needed': {1: 1, 0: 1}}
[BUG recompute num_blocks=3] after_step2={'running': [], 'waiting': [0], 'swapped': [], 'finished': [1], 'free_blocks': 3, 'cow_copies': 0, 'preemptions': 1, 'recomputed_tokens': 3, 'peak_used_blocks': 2}
[BUG recompute num_blocks=3] final: peak_used_blocks=2 cow_copies=0 preemptions=1 leader_preempts=1 prefill_tokens=6 recomputed=3 steps=3
[SUMMARY exact_mc_recompute] reproduced=5/5
...
[CONTROL swap num_blocks=4] peak_used=3 preemptions=0 cow_copies=1 steps=2
[BUG swap num_blocks=3] after_step2={'running': [], 'waiting': [], 'swapped': [0], 'finished': [1], 'free_blocks': 3, 'cow_copies': 0, 'preemptions': 1, 'recomputed_tokens': 0, 'peak_used_blocks': 2} final_preemptions=1 cow_copies=0 swap_out_ms=0.1623 swap_in_ms=0.1993 steps=3
...
[PREFIX_CACHE control_5blk] {'peak_used_blocks': 4, 'evictions': 0, 'probe_prefix_hit_tokens': 2, 'cow_copies': 1}
[PREFIX_CACHE bug_4blk] {'peak_used_blocks': 3, 'evictions': 1, 'probe_prefix_hit_tokens': 0, 'cow_copies': 1}
...
[STALE_RESERVED_BLOCKS step2] running=[0] waiting=[1, 2] finished=[] free_blocks=1 cow_copies=0 peak_used=2
[CASCADING_N3 step2] running=[] waiting=[2, 0] finished=[1] preemptions=2 cow_copies=0 free_blocks=3
...
[CONTROL GRPO n=8 num_blocks=10] peak_used=9 cow_copies=7 preemptions=0 prefill_tokens=23 steps=2
[BUG GRPO n=8 num_blocks=9] peak_used=8 cow_copies=6 preemptions=1 prefill_tokens=46 recomputed=23 steps=3
```
- **Observed vs expected**:
  - In the `num_blocks=3` recompute case, **expected** behavior (demonstrated by the `num_blocks=4` negative control whose `peak_used_blocks` is strictly `3`) is `preemptions=0`, `cow_copies=1`, `prefill_tokens=3`, `recomputed=0`, `steps=2`. **Observed** behavior is `preemptions=1`, `cow_copies=0`, `prefill_tokens=6`, `recomputed=3`, `steps=3` (`5/5` trials).
  - In the `num_blocks=3` swap case, **expected** is `preemptions=0`, `cow_copies=1`, `steps=2`; **observed** is `preemptions=1`, `swapped=[0]`, `swap_out_ms=0.1623`, `swap_in_ms=0.1993`, `steps=3`.
  - In the `num_blocks=4` prefix-cache case, **expected** (proven by the `num_blocks=5` control with `peak_used_blocks=4`) is `evictions=0`, `probe_prefix_hit_tokens=2`; **observed** is `evictions=1`, `probe_prefix_hit_tokens=0`.
  - In the stale `reserved_blocks` case, `seq 2` (1 block) is blocked from Phase-3 admission while `free_blocks=1` and `cow_copies=0`; in the `n=3` case with 1 free block, `2` siblings are preempted instead of `1` and `cow_copies=0`.
- **Clean-source cross-check**: Also executed with `PYTHONPATH=src` (un-instrumented `HEAD` `f050d38`), confirming identical `5/5` reproduction across all five tests (`Ran 5 tests in 0.306s OK`).

### Suggested fix

Track simulated Phase-4 tail-block COW decrements inside Phase 1 of `ContinuousBatchingEngine.step()` (`src/infer_engine/scheduler.py:446-486`):

1. Maintain a per-step `planned_cow_dec: dict[int, int]` (mapping physical `tail_bid` -> number of already-scheduled Phase-1 sequences that will COW off `tail_bid` in Phase 4).
2. Add a small helper (either in `scheduler.py` or an optional `effective_refcount` parameter on `BlockManager.blocks_needed_for_append`) that checks `effective_rc = self.manager.refcounts[tail_bid] - planned_cow_dec.get(tail_bid, 0) > 1` instead of raw `self.manager.refcounts[tail_bid] > 1`.
   - When a sequence schedules with tail COW on `tail_bid`, increment `planned_cow_dec[tail_bid] += 1`. The final sharer then sees `effective_rc == 1` and adds `0` COW blocks (while if fewer than `refcount` sharers fit in `token_budget`, `effective_rc` stays `> 1` and every scheduled sharer still reserves `+1`, avoiding OOM).
3. Inside the preemption loop (`scheduler.py:457-477`), after `_preempt_one(victim)` updates `self.manager.refcounts`, recompute `reserved_blocks` and `planned_cow_dec` from the remaining `scheduled` entries and recompute `needed_blocks` for the current `req` before re-evaluating `_ensure_free_blocks(reserved_blocks + needed_blocks)`.

*Status of fix*: Not tested (the shared worktree is read-only).

## Bug 3: Non-Deduplicating `RadixPrefixCache` Insertion Traps Unpinned Ancestor Behind Live Child, Causing Eviction Deadlock and Spurious `MemoryError`

**Conditions** · Occurs only when prefix caching is enabled and the surviving request needs another memory block

**Location**: `src/infer_engine/prefix_cache.py` (`92-125`), `src/infer_engine/scheduler.py` (`457-462`, `613-622`)

### Impact

When `ContinuousBatchingEngine` runs with `RadixPrefixCache` enabled (under either `lru` or `lfu` eviction policy, and either `recompute` or `swap` preemption mode), a valid request that passed `_validate_request` and fits within the KV block pool permanently crashes `step()` and `run_until_complete()` with an unhandled `MemoryError: Single sequence seq_id=<id> exceeds entire KV block pool!`.

- **Observed harm**:
  1. `RadixPrefixCache.evict()` returns `0` even though cached ancestor block(s) have `refcount == 1` (referenced by zero active sequences).
  2. When the surviving request requires an additional block in `step()` Phase 1 while running alone (`len(self.running) <= 1`), `step()` raises `MemoryError` and leaves the request stuck in `self.running`; retrying `step()` fails identically with `MemoryError` permanently without recovery.
  3. While the surviving request runs, the shared prefix simultaneously consumes two physical blocks (the unpinned cached block and the sequence's own duplicate block), reducing effective KV pool capacity by one block per duplicated shared prefix block.
- **Conditional consequence**: When other lower-priority requests are concurrently running, the unreclaimable ancestor block forces premature preemptions before ultimately crashing the surviving sequence once it becomes the sole running request.

### Trigger scenario

**Required configuration**: `ContinuousBatchingEngine` with `prefix_cache=RadixPrefixCache(kv.manager, eviction_policy="lru" | "lfu")`, `max_running_seqs >= 2`, `max_num_batched_tokens` large enough to admit two requests before either completes prefill, and a KV pool sized so that the longer request fits in the pool on its own (`num_blocks * block_size >= len(prompt1) + max_new_tokens1 - 1`) but requires reclaiming the shorter request's cached prefix block to finish decoding (for example: `num_blocks=4, block_size=2, max_num_batched_tokens=8`, or `num_blocks=3, block_size=8, max_num_batched_tokens=32`).

1. Submit two valid requests sharing at least one full `block_size` prefix before that prefix is in `RadixPrefixCache`:
   - `req0`: `prompt_ids=[1, 1]` (1 full block), `max_new_tokens=1`.
   - `req1`: `prompt_ids=[1, 1, 1, 1, 1]` (2 full blocks + 1 tail token), `max_new_tokens=3` (`max_cached_tokens = 7 <= 4 * 2 = 8`).
2. **Step 1, Phases 3–4**: Both requests miss `prefix_cache.match_prefix()` because the prefix is not yet cached, are admitted concurrently, and allocate disjoint physical blocks (`page_tables[0] = [0]`, `page_tables[1] = [1, 2, 3]`; `free_blocks = []`).
3. **Step 1, Phase 5 (`req0`)**: `req0` finishes prefill, calls `prefix_cache.insert_sequence_blocks([1, 1], [0])` creating `root -> Node((1, 1), block_id=0)` (`refcounts[0] = 2`), emits its 1 token, finishes, and calls `manager.free_sequence(0)`, dropping `refcounts[0]` to `1` (unpinned).
4. **Step 1, Phase 5 (`req1`)**: `req1` finishes prefill and calls `prefix_cache.insert_sequence_blocks([1, 1, 1, 1, 1], [1, 2, 3])`. For block 0 (`(1, 1)`), it walks the existing `Node(block_id=0)` without remapping `page_tables[1][0]` (`block_id=1`). For block 1 (`(1, 1)`), it increments `refcounts[2]` to `2` and attaches `Node((1, 1), block_id=2)` as a child of `Node(block_id=0)`. `req1` emits token 1 and stays running (`refcounts = [1, 1, 2, 1]`, `free_blocks = []`).
5. **Step 2**: `req1` decodes token 2 into the remaining slot of block `3` (`seq_lens[1] = 6`).
6. **Step 3, Phase 1**: `req1` (now the sole running sequence) needs 1 new block (`blocks_needed_for_append(1, 1) == 1`). `_ensure_free_blocks(1)` invokes `prefix_cache.evict(1)`, which returns `0` because `Node(block_id=0)` is not a leaf and its child `Node(block_id=2)` has `refcount == 2`. Because `len(self.running) <= 1`, `step()` raises `MemoryError`.

The same failure also occurs when `req0` finishes on a later step (`max_new_tokens > 1`), when prompts contain distinct token values across realistic block sizes (`block_size=8`), and on the deferred cache-insertion path in `_emit_and_maybe_abort()` when `min_step_conf_threshold` is set.

### Root cause

`RadixPrefixCache` assumes a reference-count monotonicity invariant across parent/child edges (`rc(parent) >= rc(child)` for active sequence pins), under which evicting only unpinned leaves (`not node.children and refcounts[node.block_id] == 1`) in `RadixPrefixCache._collect_evictable_leaves` (`src/infer_engine/prefix_cache.py`) is sufficient to reclaim every unpinned cached block bottom-up.

That invariant is broken by `RadixPrefixCache.insert_sequence_blocks` (`src/infer_engine/prefix_cache.py`), called from `ContinuousBatchingEngine.step` Phase 5 (`src/infer_engine/scheduler.py`) and `_emit_and_maybe_abort` (`src/infer_engine/scheduler.py`):

1. On a matching token chunk (`existing = node.children.get(chunk)` at `prefix_cache.py:95-99`), `insert_sequence_blocks` updates metadata and advances `node = existing`, **without** checking whether `existing.block_id == bid` or remapping the sequence's duplicate physical block `bid` onto `existing.block_id`.
2. On the next chunk (`prefix_cache.py:100-111`), it calls `self.manager.inc_ref(bid)` (`rc = 2`, pinned by the active sequence) and attaches the new child node under `existing` (`existing.block_id`, whose `rc` drops to `1` as soon as the earlier request finishes).
3. Consequently, `existing` becomes an unpinned internal node (`rc == 1`, `len(children) >= 1`) shielded by a live pinned child (`rc == 2`), while the active sequence continues holding its private duplicate prefix block (`rc == 1`).
4. When `ContinuousBatchingEngine.step` Phase 1 (`src/infer_engine/scheduler.py`) calls `_ensure_free_blocks` -> `prefix_cache.evict()`, `_collect_evictable_leaves` skips `existing` (has children) and skips its child (`rc == 2`), returning `[]`. With `len(self.running) <= 1`, Phase 1 raises `MemoryError`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 7/7 |

- **Test path**: `repro/test_bugMC-3_radix_ancestor_eviction_deadlock.py`
- **Method**: Level 0 (`Public API`) — no source modifications, no timing hooks, no state injection.
- **Exact command**:

```bash
timeout -k 10s 2m env PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 \
  PYTHONPATH=confirmation/shared-worktree/src \
  labs/llm-system/engine/.venv/bin/python \
  repro/test_bugMC-3_radix_ancestor_eviction_deadlock.py \
  < /dev/null 2>&1 | tee repro/MC-3.log
```

- **Decisive verbatim output** (full log at Bug 3.log (`repro/MC-3.log`)):

```text
=== Case 1: MC-trace-aligned step-by-step repro (num_blocks=4, block_size=2, LRU) ===
After step 1: tokens_processed=7, finished=[0], running=[1]
  page_tables={1: [1, 2, 3]}, seq_lens={1: 5}
  refcounts=[1, 1, 2, 1], free_blocks=[]
  radix parent: chunk=(1, 1), block_id=0, rc=1, num_children=1
  radix child:  chunk=(1, 1), block_id=2, rc=2, num_children=0
  pc.evict(1) returned 0 (unpinned ancestor block 0 is unreclaimable!)
After step 2: tokens_processed=1, seq_lens={1: 6}, free_blocks=[]
Step 3 attempt 1: CAUGHT MemoryError: Single sequence seq_id=1 exceeds entire KV block pool!
Step 3 attempt 2: CAUGHT MemoryError: Single sequence seq_id=1 exceeds entire KV block pool!

=== Case 2: Public API run_until_complete() matrix (block_size=8, num_blocks=3, distinct tokens) ===
  [TRIGGERED] policy=lru mode=recompute -> MemoryError: Single sequence seq_id=1 exceeds entire KV block pool!
  [TRIGGERED] policy=lru mode=swap -> MemoryError: Single sequence seq_id=1 exceeds entire KV block pool!
  [TRIGGERED] policy=lfu mode=recompute -> MemoryError: Single sequence seq_id=1 exceeds entire KV block pool!
  [TRIGGERED] policy=lfu mode=swap -> MemoryError: Single sequence seq_id=1 exceeds entire KV block pool!

=== Case 3: Multi-step decode overlap (req0 max_new=2 finishes on step 2, req1 crashes on step 9) ===
  [TRIGGERED] step=9 req0.finished=True req1.generated=8/12 free=0 refcounts=[1, 1, 1, 2, 1] -> MemoryError: Single sequence seq_id=1 exceeds entire KV block pool!

=== Case 4: Deferred prefix insert path via _emit_and_maybe_abort (req0 has min_step_conf_threshold=-100.0) ===
  [TRIGGERED] step=3 req0.finished=True req0.prefix_cached=True free=0 refcounts=[1, 1, 2, 1] -> MemoryError: Single sequence seq_id=1 exceeds entire KV block pool!
```

- **Observed vs. expected**:
  - **Observed**: After Step 1, `block_id=0` has `rc=1` (unpinned) while `req1` holds duplicate `block_id=1` and pins child `block_id=2` (`rc=2`); `pc.evict(1)` returns `0`, and `step()` / `run_until_complete()` permanently raises `MemoryError` on `seq_id=1` even though `req1` needs at most 4 blocks in a 4-block pool (or 3 blocks in a 3-block pool in Case 2).
  - **Expected**: Every request validated by `_validate_request` completes with exact greedy parity against dense inference, and unpinned cached blocks are either deduplicated on insertion or reclaimed when free blocks are needed.
- **Negative controls** (not counted in the table above):
  - **Control A (`prefix_cache=None`, identical concurrent workload)**: `[CONTROL A PASS] prefix_cache=None: both finished cleanly, parity=OK, free=4/4`.
  - **Control B (sequential submission with `prefix_cache` enabled, so `req1` hits the cache on admission)**: `[CONTROL B PASS] sequential with prefix_cache: req1.prefix_hit_tokens=2, parity=OK, free=4/4`.

### Suggested fix

Deduplicate matching full prompt blocks when inserting a live sequence's page table into `RadixPrefixCache`:

1. Add an optional `deduplicate: bool = False` (or `seq_id: int | None = None`) parameter to `RadixPrefixCache.insert_sequence_blocks` (or a dedicated `insert_sequence(seq_id, token_ids)` method called by `ContinuousBatchingEngine` at `scheduler.py:619` and `scheduler.py:428`), so that when `existing = node.children.get(chunk)` is present and `existing.block_id != bid`:
   - `self.manager.inc_ref(existing.block_id)`
   - `page_table[blk_idx] = existing.block_id`
   - `self.manager.dec_ref(bid)`
   This immediately reclaims the duplicate physical block `bid`, pins `existing.block_id` for the active sequence (`rc >= 2`), and preserves `rc(parent) >= rc(child)` for every active sequence in the radix tree. (Because `scheduler.py:619` runs before `fork_sequence` at `scheduler.py:634`, forked group children also inherit the deduplicated block automatically.)
2. As defense-in-depth for direct `insert_sequence_blocks(token_ids, physical_blocks)` callers that do not pass a managed `page_table` (`deduplicate=False`): if `existing.block_id != bid`, stop inserting deeper child blocks beneath `existing` (so an unpinned ancestor can never acquire a child pinned by a sequence that does not pin the ancestor).

*Fix status*: Not tested (reproduction ran against the read-only checkout without source edits).

## Bug 4: Duplicate `block_id` Insertion Under Distinct `RadixPrefixCache` Paths Causes Permanent Eviction Deadlock Unrecoverable Even by `clear()`

**Conditions** · Continuous batching avoids this when callers supply unique active sequence identifiers

**Location**: `src/infer_engine/prefix_cache.py:92-111` (HEAD; instrumented worktree `94-113`), `src/infer_engine/prefix_cache.py:114-125` (`134-145`), `src/infer_engine/prefix_cache.py:148-151` (`184-191`)

### Impact

Any physical KV block inserted into `RadixPrefixCache` under two or more distinct token paths (or duplicated within `physical_blocks` in a single `insert_sequence_blocks()` call) is permanently leaked for the lifetime of the `BlockManager` and `RadixPrefixCache`. After all active sequences are freed:

- `RadixPrefixCache.evict()` returns `0` and refuses to reclaim the block under memory pressure.
- `RadixPrefixCache.clear()` returns without evicting the duplicate radix nodes, violating its documented contract to evict all unpinned cached blocks and violating post-clear physical block conservation (`num_free_blocks == num_blocks`).
- Downstream allocations via `BlockManager.alloc_block()` fail with `MemoryError("KV cache out of physical blocks.")` even when zero active sequences remain and `clear()` has completed.

The leak does not self-recover. When `RadixPrefixCache` is accessed exclusively through `ContinuousBatchingEngine` with unique `seq_id` values, the engine does not pass duplicate `block_id` values under distinct paths; however, direct `RadixPrefixCache` callers (the same standalone public API used by `tests/test_infer_engine.py:211-246`) and `ContinuousBatchingEngine` callers that submit concurrent requests with a colliding `seq_id` (accepted without validation by `add_request()`) both trigger the permanent leak.

### Trigger scenario

Minimal sequence on a `BlockManager(num_blocks=2, block_size=2)` and `RadixPrefixCache(bm, eviction_policy="lru")` (also reproduces identically with `eviction_policy="lfu"` and full-block allocations):

1. Allocate a physical block `bid = 0` via `bm.allocate_slots_with_cow(0, 1)` (or `bm.alloc_block()`): `bm.refcounts[0] == 1`.
2. Insert `bid` under token path `(1, 1)` via `cache.insert_sequence_blocks([1, 1], [0])`: `bm.refcounts[0]` increments to `2`.
3. Insert the same `bid` under a distinct token path `(1, 2)` via `cache.insert_sequence_blocks([1, 2], [0])`: `bm.refcounts[0]` increments to `3` (alternatively, a single call `cache.insert_sequence_blocks([1, 1, 2, 2], [0, 0])` produces the same `refcounts[0] == 3` with parent/child nodes both owning `bid = 0`).
4. Release the sequence via `bm.free_sequence(0)` (or `bm.dec_ref(0)`): `bm.page_tables` is empty, while `bm.refcounts[0] == 2` remains held solely by the two `RadixNode`s.
5. Call `cache.evict(10)` and `cache.clear()`: `evict()` returns `0`, `clear()` exits immediately, both `(1, 1)` and `(1, 2)` stay in `cache.root.children`, and `bm.num_free_blocks` remains `1` instead of `2`.
6. Allocate `bm.num_blocks` (= `2`) fresh blocks via `bm.alloc_block()`: the second call raises `MemoryError("KV cache out of physical blocks.")`.

Through `ContinuousBatchingEngine`, submitting `SequenceRequest(seq_id=0, prompt_ids=[1, 2, 3, 4], max_new_tokens=3)`, running one `step()` so block `0` is cached under `(1, 2, 3, 4)`, then submitting a concurrent `SequenceRequest(seq_id=0, prompt_ids=[5, 6, 7, 8], max_new_tokens=2)` and calling `run_until_complete()` + `pc.clear()` reaches the same state (`block 0` pinned at `refcount == 2` under both `(1, 2, 3, 4)` and `(5, 6, 7, 8)`).

### Root cause

`RadixPrefixCache` relies on the invariant documented in `src/infer_engine/prefix_cache.py:4-8` that the radix tree holds at most **1** reference count per cached physical block, so `refcounts[bid] == 1` uniquely identifies an unpinned cached block while `refcounts[bid] >= 2` means an active sequence pins it.

1. **Missing uniqueness enforcement in `insert_sequence_blocks()`** (`src/infer_engine/prefix_cache.py:94-113`, uninstrumented HEAD `92-111`): when `node.children.get(chunk)` is `None`, the method unconditionally calls `self.manager.inc_ref(bid)` and attaches a new `RadixNode(block_tokens=chunk, block_id=bid, ...)` without checking whether `bid` is already owned by another `RadixNode` in the tree. Each duplicate insertion adds another tree-owned reference to `self.manager.refcounts[bid]`.
2. **Strict `== 1` eviction predicate in `_collect_evictable_leaves()`** (`src/infer_engine/prefix_cache.py:134-145`, HEAD `114-125`): a leaf is evictable only if `self.manager.refcounts[node.block_id] == 1`. Once `k >= 2` nodes reference `bid`, freeing all active sequences leaves `refcounts[bid] == k >= 2`, so neither leaf is ever collected.
3. **Unrecoverable `clear()` loop** (`src/infer_engine/prefix_cache.py:184-187`, HEAD `148-151`): `clear()` loops `while self.evict(10_000) > 0: pass`, so it terminates with zero progress and silently leaves the deadlocked nodes and leaked physical blocks intact. In addition, `evict()` (`src/infer_engine/prefix_cache.py:162-163`, HEAD `142-143`) asserts `freed = self.manager.dec_ref(victim.block_id)` is `True`, confirming that eviction assumes single-node ownership per physical block.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 4/4 |

- **Test file**: `repro/test_bugMC-4_radix_dup_block_deadlock.py`
- **Method**: Level 0 (`Public API` only; no source modifications, no timing hooks, no state injection)
- **Exact command**:
```bash
timeout -k 10s 60s env PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONPATH=confirmation/shared-worktree/src labs/llm-system/engine/.venv/bin/python -u repro/test_bugMC-4_radix_dup_block_deadlock.py < /dev/null 2>&1 | tee repro/MC-4.log
```
- **Decisive verbatim output** (from Bug 4.log (`repro/MC-4.log`)):
```text
[EXACT_CE] after clear(): evicted=0, refcounts=[2, 0], num_free_blocks=1/2, remaining_radix_keys=[(1, 1), (1, 2)]
[EXACT_CE_OOM] allocated=1, second alloc_block raised: KV cache out of physical blocks.
[FULL_BLOCK policy=lru] refcounts=[2, 0], num_free_blocks=1/2
[FULL_BLOCK policy=lfu] refcounts=[2, 0], num_free_blocks=1/2
[SINGLE_CALL policy=lru] inserted=2, evicted=0, refcounts=[2, 0], num_free_blocks=1/2
[SINGLE_CALL policy=lfu] inserted=2, evicted=0, refcounts=[2, 0], num_free_blocks=1/2
[ENGINE_COLLIDING_SEQ_ID] after run_until_complete() + pc.clear(): num_free_blocks=7/8, leaked_blocks=[(0, 2)], remaining_radix_keys=[(1, 2, 3, 4), (5, 6, 7, 8)]
```
- **Observed vs expected**: After releasing all sequences and calling `cache.clear()`, expected behavior is `refcounts == [0, 0]`, `num_free_blocks == 2/2`, empty `root.children`, and two subsequent `alloc_block()` calls succeeding. Observed behavior is `evicted == 0`, `refcounts == [2, 0]`, `num_free_blocks == 1/2`, both `[(1, 1), (1, 2)]` permanently stuck in `root.children`, and `MemoryError: KV cache out of physical blocks.` on the second `alloc_block()`.
- **Negative controls (reported separately)**:
  - Idempotent re-insertion under the **same** token path (`[1, 1]` twice): `[CONTROL_SAME_PATH] refcounts=[0, 0], num_free_blocks=2/2` (no leak).
  - `ContinuousBatchingEngine` with **unique** `seq_id`s (`0, 1, 2`): `[CONTROL_ENGINE_UNIQUE_SEQ_IDS] num_free_blocks=16/16` (no leak).

### Suggested fix

Track the set of physical block IDs currently owned by `RadixPrefixCache` (e.g., `self._cached_block_ids: set[int]` updated in `insert_sequence_blocks()` and `evict()`):

1. In `RadixPrefixCache.insert_sequence_blocks()` (`src/infer_engine/prefix_cache.py:94-113`), before inserting a new `RadixNode` for `bid`, reject duplicate physical block ownership (`if bid in self._cached_block_ids: raise ValueError(...)`, validating all blocks to be inserted before mutating the tree or refcounts so failure is atomic).
2. In `RadixPrefixCache.evict()` (`src/infer_engine/prefix_cache.py:161-163`), call `self._cached_block_ids.remove(victim.block_id)` when removing the victim node.
3. As defense-in-depth on the engine entry point, validate in `ContinuousBatchingEngine._validate_request()` (`src/infer_engine/scheduler.py:176-188`) that `req.seq_id` is not already active in `waiting`, `running`, `swapped`, or `manager.page_tables`.

*Not tested*: the shared checkout is read-only and was not modified.

## Bug 5: Phase 5 Shared-Prefill Group Fork Unconditionally Exceeds `max_running_seqs`

**Conditions** · Can occur even when a group fits the limit if co-admitted with another running request

**Location**: `src/infer_engine/scheduler.py:213-247`, `src/infer_engine/scheduler.py:516`, `src/infer_engine/scheduler.py:625-668` (snapshot `HEAD` `f050d38`; worktree lines `:213-284`, `:712`, `:933-1008`)

### Impact

When a caller submits a shared-prefill group via `ContinuousBatchingEngine.add_group_request(...)`, the engine permanently breaches its configured `max_running_seqs` sequence-concurrency cap as soon as the group leader finishes prefill:

- **Observed live harm**:
  1. `len(engine.running)` exceeds `engine.max_running_seqs` at the step boundary after prefill and stays over budget for every subsequent decode step until sequences finish (`max_new_tokens - 1` consecutive steps).
  2. On every subsequent decode step, Phase 1 (`src/infer_engine/scheduler.py:449-486`) schedules all over-budget sequences up to `max_num_batched_tokens`, `model.forward_paged(..., batch_items=batch_items)` (`src/infer_engine/model.py:617-670`) executes a batch larger than `max_running_seqs`, and `engine.step()` returns a decode token count exceeding `max_running_seqs`.
  3. In a KV block pool sized for `max_running_seqs` concurrent sequences (e.g., `max_running_seqs=2`, `num_blocks=4`, `block_size=4`), the sudden fan-out of forked children triggers unnecessary tail-COW preemptions (`total_preemptions=2` vs. `0` in the non-group control) and blocks Phase 2 swap-in (`len(self.running) < self.max_running_seqs`) while `self.running` remains above the cap.
  4. The breach occurs even when each individual group satisfies `n <= max_running_seqs`, whenever a group leader is co-admitted alongside already-running requests or another group leader.
- **Recovery**: The over-budget state is not corrected by any scheduler guard; it persists across steps until enough sequences finish naturally or KV exhaustion forces preemptions.

### Trigger scenario

1. Initialize `ContinuousBatchingEngine` with a positive sequence budget `max_running_seqs = K` and `max_num_batched_tokens > K` (e.g., `K = 1, max_num_batched_tokens = 4`, or `K = 2, max_num_batched_tokens = 64`).
2. Enqueue either:
   - **Path A (`n > K`)**: `engine.add_group_request(prompt_ids=[1, 1], n=2, max_new_tokens=2)` with `K = 1` (or `n = 4, max_new_tokens = 6` with `K = 2`), or
   - **Path B (`n <= K`)**: `engine.add_request(...)` plus `engine.add_group_request(..., n=2, max_new_tokens=4)` with `K = 2`.
3. Call `engine.step()` once: Phase 3 admits the group leader (counting it as 1 sequence), Phase 4 prefills the leader, and Phase 5 forks all `n - 1` children and appends every non-finished child to `still_running`, assigning `self.running = still_running` with `len(self.running) > K`.
4. Call `engine.step()` on the next iteration(s): Phase 1 schedules all `len(self.running) > K` sequences into `model.forward_paged(...)`.

### Root cause

Three gaps in `src/infer_engine/scheduler.py` allow shared-prefill groups to bypass the `max_running_seqs` sequence budget (clean `HEAD` `f050d38` line numbers; worktree adds trace hooks without altering logic):

1. **Missing group-size validation (`add_group_request`, `scheduler.py:213-247`)**: `add_group_request` checks `n >= 1`, `seeds` length, and individual request limits (`_validate_request`), but never checks `n <= self.max_running_seqs`. It attaches `reqs[1:]` to `leader.group_children` and enqueues only `leader` onto `self.waiting`.
2. **Leader-only slot accounting on admission (Phase 3, `scheduler.py:516`)**: `while self.waiting and len(self.running) < self.max_running_seqs and token_budget > 0:` treats a waiting group leader as consuming 1 slot instead of `1 + len(req.group_children)`, allowing co-admission even when `n <= self.max_running_seqs`.
3. **Unconditional fan-out into `self.running` (Phase 5, `scheduler.py:625-647`, `:668`) and unchecked Phase 1 execution (`scheduler.py:449-486`)**: When `req.is_prefill_done and req.group_children`, Phase 5 forks every child via `self.paged_kv.fork_sequence(req.seq_id, child.seq_id)`, emits its first token, and unconditionally executes `still_running.append(child)` for every non-finished child before setting `self.running = still_running` (`:668`). On subsequent steps, Phase 1 iterates `while i < len(self.running) and token_budget > 0:` without enforcing `self.max_running_seqs`, passing all over-budget sequences into `self.model.forward_paged(...)` (`scheduler.py:586-594`, `src/infer_engine/model.py:617-670`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 4/4 |

- **Test path**: `repro/test_bugMC-5_group_exceeds_max_running.py`
- **Method**: Level 0 (`Public API`, zero source modifications; read-only pass-through spy on `model.forward_paged` to observe exact `batch_items` passed by `step()`).
- **Exact command**:
```bash
timeout -k 10s 2m env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 labs/llm-system/engine/.venv/bin/python -u repro/test_bugMC-5_group_exceeds_max_running.py < /dev/null 2>&1 | tee confirmation/MC-5/repro.log
```
- **Decisive verbatim output** (from `confirmation/MC-5/repro.log`):
```text
[SCENARIO-1-MC] Step 1: tokens=2, forward_batch=[0], running_after_step1=[1, 0] (len=2 > max_running_seqs=1)
[SCENARIO-1-MC] Step 2: tokens=2, forward_batch=[1, 0] (len=2 > max_running_seqs=1), running_after_step2=[]
[SCENARIO-2-PERSIST] Step 1: tokens=4, forward_batch_size=1, running_after=4 (limit=2)
[SCENARIO-2-PERSIST] Step 2: tokens=4, forward_batch_size=4, running_after=4 (limit=2)
[SCENARIO-2-PERSIST] Step 3: tokens=4, forward_batch_size=4, running_after=4 (limit=2)
[SCENARIO-2-PERSIST] Step 4: tokens=4, forward_batch_size=4, running_after=4 (limit=2)
[SCENARIO-2-PERSIST] Step 5: tokens=4, forward_batch_size=4, running_after=4 (limit=2)
[SCENARIO-2-PERSIST] Step 6: tokens=4, forward_batch_size=4, running_after=0 (limit=2)
[SCENARIO-2-PERSIST] Summary: over_budget_boundary_steps=5, over_budget_forward_steps=5
[SCENARIO-3-N_LE_MAX] Step 1: tokens=6, forward_batch=[0, 1], running_after=[0, 2, 1] (limit=2)
[SCENARIO-3-N_LE_MAX] Step 2: tokens=3, forward_batch=[0, 2, 1], running_after=[0, 2, 1] (limit=2)
[SCENARIO-3-N_LE_MAX] Step 3: tokens=3, forward_batch=[0, 2, 1], running_after=[0, 2, 1] (limit=2)
[SCENARIO-3-N_LE_MAX] Step 4: tokens=3, forward_batch=[0, 2, 1], running_after=[] (limit=2)
[SCENARIO-4-BUG] Step 1: forward_batch=[0], running_after=[1, 2, 3, 0], swapped=0, preemptions=0
[SCENARIO-4-BUG] Step 2: forward_batch=[1, 2, 3], running_after=[1, 2, 3], swapped=1, preemptions=1
[SCENARIO-4-BUG] Step 3: forward_batch=[1, 2], running_after=[1, 2], swapped=2, preemptions=2
[SCENARIO-4-BUG] group n=4 (max_running_seqs=2, blocks=4): max_running=4, max_batch=3, total_preemptions=2, swapped_blocked_while_over_cap=True
Ran 4 tests in 0.229s
OK
```
- **Observed vs. expected**:
  - Observed: `len(engine.running)` reaches `2` (limit `1`), `4` (limit `2`), and `3` (limit `2`, with `n=2 <= max_running_seqs`), and `model.forward_paged` executes `2`, `4`, and `3` concurrent sequences respectively on every subsequent decode step.
  - Expected: `len(engine.running) <= engine.max_running_seqs` holds at every step boundary and `len(batch_items) <= engine.max_running_seqs` holds in every `model.forward_paged` invocation.
- **Negative control (separate from table)**: Under the identical `max_running_seqs=2, num_blocks=4, block_size=4, preemption_mode="swap"` configuration, submitting 4 individual requests via `add_request` produced:
  `[SCENARIO-4-CONTROL] non-group 4 reqs (max_running_seqs=2, blocks=4): max_running=2, max_batch=2, total_preemptions=0`.

### Suggested fix

Enforce `max_running_seqs` consistently for group requests (not tested in this read-only worktree):

1. **Option A (strict admission for whole-group concurrency)**:
   - In `add_group_request` (`scheduler.py:213`), reject `n > self.max_running_seqs` with `ValueError` (if all siblings must run concurrently) OR allow queuing overflow children (Option B below).
   - In Phase 3 (`scheduler.py:516`), account for reserved pending children across running leaders (`in_flight = sum(1 + len(r.group_children) for r in self.running)`) and admit a waiting leader only when `in_flight + 1 + len(req.group_children) <= self.max_running_seqs` (skipping oversized leaders when other waiting requests can fit, or breaking under FIFO).
2. **Option B (support `n > max_running_seqs` without violating the cap)**:
   - Keep `add_group_request` accepting arbitrary `n`, and in Phase 5 (`scheduler.py:625-648`), only append forked children to `still_running` while `len(still_running) + remaining_running < self.max_running_seqs`; park overflow children either in `self.swapped` (via `swap_out_sequence`, or defer their `fork_sequence` / place them in `self.waiting` with `prefix_cache` or a pending-fork queue) until running slots open up.

## Bug 6: Phase 3 Admits `waiting` Requests While `swapped` Queue Is Non-Empty, Violating Swap-In Priority

**Conditions** · Requires swap preemption mode and smaller incoming requests arriving while memory remains tight

**Location**: `src/infer_engine/scheduler.py:516` (also `src/infer_engine/scheduler.py:277`, `src/infer_engine/scheduler.py:489-502`, `src/infer_engine/scheduler.py:516-547` in clean `HEAD` `f050d38`; shifted to `:338`, `:640-672`, `:712-790` in instrumented `shared-worktree`)

### Impact

Callers using `ContinuousBatchingEngine` with `preemption_mode="swap"` experience priority inversion, severe inter-token latency (ITL) inflation, extra swap preemptions, and unbounded starvation of preempted sequences:

- **Observed harm (deterministic, unmasked)**: Once a running sequence holding $B$ KV blocks is preempted into `self.swapped` and cannot immediately fit back in during Phase 2, smaller requests from `self.waiting` are admitted ahead of it in Phase 3, consume the freed GPU blocks and running slots, and run to completion before the swapped sequence resumes.
- **Persistent relay starvation & ITL spike**: In a 22-request `fifo` batch (`num_blocks=7, block_size=8, max_running_seqs=2`), a preempted sequence (`seq_id=1`) is leaped over by all 20 younger waiting requests, remains stuck in `swapped` for 21 consecutive steps, finishes **22nd/22** instead of **2nd/22**, and suffers an **11.7× ITL spike** (`135.61 ms` vs `11.59 ms` in the `recompute` control).
- **Unbounded starvation under online arrivals**: With 1 small request arriving per step for 50 steps, 51 younger requests finish while `seq_id=1` makes **0 decode progress** (`1/2` tokens) and remains pinned in `self.swapped` with its KV blocks held in host RAM until arrivals cease.
- **LIFO compounding & extra preemptions**: Younger waiting requests admitted while `self.swapped` is non-empty can themselves grow and trigger additional preemptions; `_preempt_one` pushes the newer victim to the front of `self.swapped` via `appendleft`, causing younger victims to swap back in and finish ahead of older swapped sequences.

### Trigger scenario

Required configuration: `ContinuousBatchingEngine` with `preemption_mode="swap"`, `max_running_seqs >= 2`, and a KV block pool tight enough that a swapped sequence requires more free blocks (`blocks_for_swap + extra_blocks`) than a smaller waiting request requires (`needed_blocks`).

Minimal 3-request sequence (`num_blocks=3, block_size=2, max_num_batched_tokens=6, max_running_seqs=2, preemption_mode="swap", scheduling_policy="fifo"`):

1. Submit via `engine.add_request(...)`:
   - `seq_0`: `prompt_ids=[1]`, `max_new_tokens=2` (needs 1 block for prefill; 0 extra blocks for decode token 2).
   - `seq_1`: `prompt_ids=[1, 1, 1, 1]`, `max_new_tokens=2` (needs 2 blocks for prefill; +1 block for decode token 2).
   - `seq_2`: `prompt_ids=[1]`, `max_new_tokens=1` (needs 1 block).
2. Call `engine.step()` (Step 1): Phase 3 admits `seq_0` (1 block) and `seq_1` (2 blocks), filling all 3 blocks (`free_blocks=0`, `waiting=[2]`). Both complete prefill and emit token 1.
3. Call `engine.step()` (Step 2):
   - Phase 1 schedules `seq_0` (`needed_blocks=0`). Next, `seq_1` requires 1 new block with 0 free, so Phase 1 preempts `seq_1` via `_preempt_one(seq_1)`, moving its 2 blocks to CPU (`swapped=[1]`, `free_blocks=2`).
   - Phase 2 checks whether `seq_1` can swap back in: `blocks_for_swap (2) + extra_blocks (1) = 3 > 2` free blocks → breaks out of the Phase 2 loop with `swapped=[1]`.
   - Phase 3 enters its `while self.waiting ...` loop without checking `not self.swapped`, sees `seq_2` needs only `1 <= 2` free blocks, and immediately admits `seq_2` into `running`, allocates GPU blocks for it in Phase 4, and completes it in Phase 5 while `seq_1` stays swapped.
4. (Relay / starvation extension) If additional small waiting requests are queued or continue arriving while `seq_2` holds 1 block, `free_blocks` stays `< 3` even after `seq_0` finishes, repeating step 3 indefinitely.

### Root cause

In `src/infer_engine/scheduler.py` (`HEAD` `f050d38` lines `488-547`; instrumented working copy lines `638-790`), `ContinuousBatchingEngine.step()` documents that Phase 2 gives swapped-out sequences priority over new waiting requests:

```python
# src/infer_engine/scheduler.py:488-502 (HEAD f050d38)
# 2. Swap back in preempted sequences if blocks and slots allow (priority over new waiting).
while self.swapped and len(self.running) < self.max_running_seqs and token_budget > 0:
    ...
    if not self._ensure_free_blocks(reserved_blocks + blocks_for_swap + extra_blocks):
        break
```

When `self.swapped[0]` does not fit in the currently free blocks, Phase 2 executes `break` leaving `self.swapped` non-empty. Execution immediately falls through to Phase 3:

```python
# src/infer_engine/scheduler.py:515-516 (HEAD f050d38)
# 3. Admit waiting requests (with optional Radix Prefix Cache lookup).
while self.waiting and len(self.running) < self.max_running_seqs and token_budget > 0:
```

Because Phase 3 omits `and not self.swapped`, any smaller waiting request that fits in the remaining free blocks is admitted immediately, consumes GPU blocks and running slots needed for `self.swapped[0]` to swap back in on the next step, and can sustain a chain of small admissions that starves `self.swapped`. Furthermore, `_preempt_one` (`src/infer_engine/scheduler.py:277` in `HEAD`, `:338` in `shared-worktree`) inserts newly preempted victims at the head of `self.swapped` via `self.swapped.appendleft((victim, rec))` (LIFO), so if an improperly admitted younger request triggers another preemption, it is placed ahead of older swapped victims.

By contrast, `preemption_mode="recompute"` (`src/infer_engine/scheduler.py:282`) pushes preempted victims onto the front of `self.waiting`, where Phase 3's `break` on insufficient blocks prevents younger `fifo` waiting requests from leapfrogging.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugMC-6_swap_priority_starvation.py`
- **Method**: Level 0 (`Public API` only; no source modifications, no internal hooks, no state injection)
- **Command**:
```bash
timeout -k 10s 2m env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONPATH=confirmation/shared-worktree/src labs/llm-system/engine/.venv/bin/python -u repro/test_bugMC-6_swap_priority_starvation.py < /dev/null
```
- **Decisive verbatim output** (full log in `confirmation/MC-6/repro.log`):
```text
test_1_exact_ce_waiting_admitted_while_swapped_nonempty (__main__.TestBugMC6SwapPriorityStarvation.test_1_exact_ce_waiting_admitted_while_swapped_nonempty)
Exact MC counterexample: 3 blocks (block_size=2), 3 requests, swap mode. ... [CE Step 2] swapped=[1], waiting=[], running=[], finished=[0, 2], req1.preempt_count=1
[CE Final] finish_order=[0, 2, 1] (expected [0, 1, 2] under swap priority)
ok
test_2_swapped_sequence_starved_by_waiting_relay_and_online_arrivals (__main__.TestBugMC6SwapPriorityStarvation.test_2_swapped_sequence_starved_by_waiting_relay_and_online_arrivals)
Real serving harm: 20 younger waiting requests leapfrog swapped seq 1 in a relay, ... [Relay swap] total_steps=23, seq1_steps_stuck_in_swapped=21, seq1_finish_rank=22/22, seq1_itl_ms=135.61, first5=[0, 2, 3, 4, 5], last3=[20, 21, 1]
[Control recompute] total_steps=23, seq1_finish_rank=2/22, seq1_itl_ms=11.59, first5=[0, 1, 2, 3, 4], last3=[19, 20, 21]
[Online Starvation] after 50 steady arrivals: finished_count=51 (all younger reqs), seq1_still_swapped=[1], seq1_generated=1/2
ok
test_3_lifo_swapped_appendleft_reorders_victims_and_amplifies_starvation (__main__.TestBugMC6SwapPriorityStarvation.test_3_lifo_swapped_appendleft_reorders_victims_and_amplifies_starvation)
When Phase 3 admits waiting requests while seq 1 is swapped, a younger admitted ... [LIFO Step 2] running=[0, 2, 3], swapped=[1]
[LIFO Step 3] running=[2], swapped=[3, 1]
[LIFO Final] finish_order=[0, 2, 3, 1], total_preemptions=2
ok

----------------------------------------------------------------------
Ran 3 tests in 0.715s

OK
```
- **Observed vs. Expected**:
  - In Test 1, `seq_2` (from `waiting`) is admitted and finishes in Step 2 while `seq_1` remains in `swapped`, giving `finish_order=[0, 2, 1]` instead of `[0, 1, 2]`.
  - In Test 2, all 20 younger waiting requests leapfrog `seq_1` (`seq1_finish_rank=22/22`, `seq1_itl_ms=135.61 ms`), and 50 steady arrivals keep `seq_1` at `1/2` generated tokens with 0 progress.
  - In Test 3, admitting younger `seq_2` and `seq_3` while `swapped=[1]` causes a second preemption that pushes `seq_3` ahead of `seq_1` (`swapped=[3, 1]`) and finishes `seq_3` before `seq_1`.
- **Control**: Running the identical 22-request workload with `preemption_mode="recompute"` finishes `seq_1` **2nd/22** with `seq1_itl_ms=11.59 ms` and zero waiting requests leapfrogging it. The test also reproduces identically (`PASS`) against the uninstrumented upstream `HEAD` at `labs/llm-system/engine/src`.

### Suggested fix

1. Guard Phase 3 admission in `ContinuousBatchingEngine.step()` (`src/infer_engine/scheduler.py:516` in `HEAD`) so new waiting requests are not admitted while any swapped-out sequence is waiting to return (matching vLLM's scheduling discipline and the Phase 2 priority comment at `:488`):
   ```python
   while (
       not self.swapped
       and self.waiting
       and len(self.running) < self.max_running_seqs
       and token_budget > 0
   ):
   ```
2. Consider ordering `self.swapped` FIFO (`self.swapped.append((victim, rec))` instead of `appendleft` at `src/infer_engine/scheduler.py:277`) — or by arrival/age order — so repeated preemptions cannot starve the oldest swapped sequence behind newer victims.

*(Not tested in-tree because `shared-worktree` is read-only.)*

## Bug 7: `SequenceRequest.remaining_tokens` Cancels `len(prompt_ids)`, Causing SJF Scheduling Inversions

**Conditions** · Affects only shortest-job-first scheduling when requests differ in uncomputed prompt or replay length

**Location**: `src/infer_engine/scheduler.py:72-82`, `src/infer_engine/scheduler.py:284-303` (clean `HEAD`; lines `73-83` and `345-364` in the instrumented checkout)

### Impact

When `ContinuousBatchingEngine` runs with `scheduling_policy="sjf"`, callers experience inverted Shortest-Job-First scheduling whenever queued, running, or recompute-preempted requests differ in uncomputed prompt or replay work:

- **Waiting-queue head-of-line (HOL) blocking**: A request with a long uncomputed prompt and small `max_new_tokens` (e.g., 64 prompt tokens, `max_new_tokens=1`, 64 forward tokens across 4 steps) jumps ahead of a shorter request that arrived earlier (e.g., 2 prompt tokens, `max_new_tokens=2`, 3 forward tokens across 2 steps), permanently delaying the shorter request's `first_token_time_s` (TTFT) and `finish_time_s` (E2E latency) and inverting completion order in `engine.finished`.
- **Running-queue token-budget starvation and inverted preemption**: Inside `step()`, a long chunked-prefill sequence with smaller `max_new_tokens - len(generated_ids)` is sorted ahead of a short decoding sequence in `self.running`, consuming the entire `max_num_batched_tokens` budget and—under KV-block pressure—causing the tail pop (`self.running.pop()`) to preempt the short decoding sequence (`preempt_count` increments, `total_recomputed_tokens` increases) to free blocks for the long prefill.
- **Recompute-preempted replay priority inversion**: A long sequence preempted in `preemption_mode="recompute"` (`num_computed_tokens = 0`, requiring full replay of all prompt and already-generated tokens) still reports `remaining_tokens = max_new_tokens - len(generated_ids)` and jumps ahead of genuinely short waiting requests.

These effects are permanent for the affected requests; no downstream mechanism in `step()` or `run_until_complete()` corrects the admission order, token-budget allocation, latency, or preemption victim choice. Output token values remain unaffected, and KV block invariants continue to hold.

### Trigger scenario

Required configuration: `ContinuousBatchingEngine` with `scheduling_policy="sjf"` (also exposed via `PagedRolloutEngine(..., scheduling_policy="sjf")`) and bounded `max_running_seqs`, `max_num_batched_tokens`, or KV `num_blocks`.

1. **Waiting admission inversion (strict, arrival-order independent)**:
   1. Configure `ContinuousBatchingEngine(..., max_num_batched_tokens=16, max_running_seqs=1, scheduling_policy="sjf")`.
   2. Enqueue `seq 0` (`prompt_len=2, max_new_tokens=2`, 3 forward tokens total) followed by `seq 1` (`prompt_len=64, max_new_tokens=1`, 64 forward tokens total).
   3. Call `engine.step()` / `engine.run_until_complete()`. `seq 1` reports `remaining_tokens=1 < seq 0.remaining_tokens=2`, skips `seq 0`, holds the engine for 4 steps, and finishes before `seq 0` emits its first token.
2. **Running-queue starvation and inverted preemption**:
   1. Configure `ContinuousBatchingEngine(..., num_blocks=4, block_size=8, max_num_batched_tokens=10, max_running_seqs=2, preemption_mode="recompute", scheduling_policy="sjf")`.
   2. Step 1: admit and run `seq 0` (`prompt_len=2, max_new_tokens=4`, fits in 1 KV block).
   3. Step 2: enqueue `seq 1` (`prompt_len=30, max_new_tokens=1`, requires 4 KV blocks); `seq 0` decodes (2 tokens remaining to finish, 0 extra blocks needed) while `seq 1` starts chunked prefill (9/30 tokens computed, 21 tokens and 2 blocks still needed).
   4. Step 3: `_order_running_for_step()` sorts `self.running` as `[seq 1, seq 0]` because `1 < 2`; `seq 1` consumes all 10 budget tokens, starving `seq 0`.
   5. Step 4: `seq 1` requires a 4th block while `num_free_blocks == 0`; `self.running.pop()` preempts `seq 0` instead of `seq 1`.
3. **Recompute-preempted replay inversion**:
   1. Run `seq 1` (`prompt_len=23, max_new_tokens=3`) until 2 tokens are generated (`len(all_tokens)=25`, `remaining_tokens=1`) alongside `seq 0` (`prompt_len=2, max_new_tokens=2`, `remaining_tokens=1`) with `num_blocks=4, block_size=8, max_num_batched_tokens=16, max_running_seqs=2`.
   2. Enqueue short `seq 2` (`prompt_len=2, max_new_tokens=2`, 3 forward tokens, `remaining_tokens=2`).
   3. On the next `step()`, `seq 1` is recompute-preempted to `waiting` (`num_computed_tokens=0`, 25 replay tokens required), yet immediately selected over `seq 2` in Phase 3 (`1 < 2`), consuming all 15 remaining budget tokens and leaving `seq 2` unadmitted.

### Root cause

In `src/infer_engine/scheduler.py:73-83` (`src/infer_engine/scheduler.py:72-82` in clean `HEAD`), `SequenceRequest.remaining_tokens` subtracts `self.total_len` instead of `self.num_computed_tokens`:

```python
@property
def total_len(self) -> int:
    return len(self.prompt_ids) + len(self.generated_ids)

@property
def is_prefill_done(self) -> bool:
    return self.num_computed_tokens >= len(self.prompt_ids)

@property
def remaining_tokens(self) -> int:
    return max(0, (len(self.prompt_ids) + self.max_new_tokens) - self.total_len)
```

Expanding `self.total_len = len(self.prompt_ids) + len(self.generated_ids)` cancels `len(self.prompt_ids)` algebraically:

`(len(prompt_ids) + max_new_tokens) - (len(prompt_ids) + len(generated_ids)) = max_new_tokens - len(generated_ids)`

As a result, `remaining_tokens` completely ignores both uncomputed prompt tokens (`len(prompt_ids) - num_computed_tokens`) and uncomputed replay tokens after recompute preemption (`_preempt_one` resets `victim.num_computed_tokens = 0` at `src/infer_engine/scheduler.py:340-343`, clean `HEAD` lines `279-282`).

Both SJF decision points rely strictly on `(r.remaining_tokens, r.seq_id)`:

- `ContinuousBatchingEngine._order_running_for_step` (`src/infer_engine/scheduler.py:345-351`, clean `HEAD` lines `284-290`), which determines Phase 1 token-budget order and places the preemption victim at the tail (`victim = self.running.pop()` at line `573`, clean `HEAD` line `463`).
- `ContinuousBatchingEngine._pick_waiting_index` (`src/infer_engine/scheduler.py:353-364`, clean `HEAD` lines `292-303`), which chooses the next waiting request to admit in Phase 3.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugMC-7_sjf_remaining_tokens.py`
- **Method**: Level 0 (`Public API`) — unmodified engine, public `ContinuousBatchingEngine` / `SequenceRequest` APIs only, no source modifications.
- **Exact command**:
  ```bash
  timeout -k 10s 120s env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONPATH=confirmation/shared-worktree/src labs/llm-system/engine/.venv/bin/python repro/test_bugMC-7_sjf_remaining_tokens.py < /dev/null
  ```
- **Decisive verbatim output** (full log at Bug 7.log (`repro/MC-7.log`)):
  ```text
  Ran 5 tests in 0.255s

  OK
  [Case 1] pre-step: seq0(prompt=4, max_new=1).remaining_tokens=1, seq1(prompt=1, max_new=1).remaining_tokens=1
  [Case 1] step1_tokens=4, finished_after_step1=[0], waiting_after_step1=[1], final_finished_order=[0, 1]
  [Case 2] pre-step: short(seq0, prompt=2, max_new=2).remaining_tokens=2 (actual_work=3), long(seq1, prompt=64, max_new=1).remaining_tokens=1 (actual_work=64)
  [Case 2] step=1: toks=16, running=[1], waiting=[0], finished=[]
  [Case 2] step=2: toks=16, running=[1], waiting=[0], finished=[]
  [Case 2] step=3: toks=16, running=[1], waiting=[0], finished=[]
  [Case 2] step=4: toks=16, running=[], waiting=[0], finished=[1]
  [Case 2] step=5: toks=2, running=[0], waiting=[], finished=[1]
  [Case 2] step=6: toks=1, running=[], waiting=[], finished=[1, 0]
  [Case 2] finished_order=[1, 0], short_first_tok > long_finish: True, short_ttft_ms=43.045, long_e2e_ms=38.277
  [Case 3] after step 2: short(seq0: computed=3, gen=2, remaining_tokens=2, actual_rem_work=2) | long(seq1: computed=9, gen=0, remaining_tokens=1, actual_rem_work=21)
  [Case 3] after step 3: running=[1, 0], short_gen=2->2 (starved=True), long_computed=19, free_blocks=0
  [Case 3] after step 4: running=[1], waiting=[0], short.preempt_count=1, long.preempt_count=0, total_recomputed_tokens=3
  [Case 3] final finished_order=[1, 0]
  [Case 4] before step 4: running s1(all_tokens=25, gen=2, rem=1), waiting s2(prompt=2, max_new=2, rem=2, actual_work=3)
  [Case 4] after step 4: s1.preempt_count=1, s1.num_computed_tokens=15, s1.remaining_tokens=1, running=[1], still_waiting=[2]
  [Case 4] final_finished_order=[0, 1, 2]
  ```
- **Observed vs. expected**:
  - Case 1 (equal `max_new_tokens=1`): `seq 0` (4 prompt tokens) was admitted and finished before `seq 1` (1 prompt token); expected `[1, 0]`.
  - Case 2 (strict inversion): `seq 1` (64 forward tokens, 4 steps) jumped ahead of earlier-arrived `seq 0` (3 forward tokens, 2 steps), producing `finished_order=[1, 0]` and `short_first_tok > long_finish: True`; expected `[0, 1]` with `seq 0` finishing in steps 1–2 before `seq 1`.
  - Case 3 (running queue + preemption): `seq 1` (21 remaining forward tokens) starved `seq 0` (2 remaining decode tokens, 0 blocks needed) in step 3 and preempted `seq 0` (`short.preempt_count=1`, `total_recomputed_tokens=3`) in step 4; expected `seq 0` prioritized ahead of `seq 1` with zero preemptions of `seq 0` and `finished_order=[0, 1]`.
  - Case 4 (recompute replay): recompute-preempted `seq 1` (25 replay tokens) jumped ahead of waiting `seq 2` (3 tokens total), starving `seq 2` in step 4 and finishing `[0, 1, 2]`; expected `seq 2` admitted ahead of `seq 1` (`[0, 2, 1]`).
- **Control** (negative control in the same script, not counted in the table):
  ```text
  [Control] equal prompt_len=4 (max_new 6 vs 2): finished_order=[1, 0]
  ```
  When `len(prompt_ids)` is equal across requests, cancellation does not invert priority and SJF completes the shorter request first.

### Suggested fix

Compute `SequenceRequest.remaining_tokens` against `self.num_computed_tokens` (the actual forward-pass work already completed, matching `max_cached_tokens = len(req.prompt_ids) + req.max_new_tokens - 1` at `scheduler.py:184`), returning `0` when finished:

```python
@property
def remaining_tokens(self) -> int:
    if self.is_finished:
        return 0
    total_forward_tokens = len(self.prompt_ids) + self.max_new_tokens - 1
    return max(0, total_forward_tokens - self.num_computed_tokens)
```

For waiting requests (`num_computed_tokens=0`), this equals `len(prompt_ids) + max_new_tokens - 1` (exact forward tokens remaining, including uncomputed prompt); during chunked prefill or decode it decreases monotonically as `num_computed_tokens` advances; after recompute preemption (`num_computed_tokens=0`), it reflects the full replay plus remaining generation tokens. (If desired, waiting selection with an active `prefix_cache` could additionally discount cached prefix length, though even without prefix-cache lookahead this directly fixes the cancellation bug.) This fix was **not** applied or tested against the read-only checkout.

## Bug 8: `recompute`-Preempted Sequence Is Immediately Re-Admitted in Phase 3 of the Same `step()`

**Conditions** · Requires chunked prefill under tight memory; requests eventually finish with correct outputs

**Location**: `src/infer_engine/scheduler.py:278-282, 457-479, 516-547`

### Impact

Callers driving `ContinuousBatchingEngine.step()` or `ContinuousBatchingEngine.run_until_complete()` with the default `preemption_mode="recompute"` suffer immediate same-step preemption-and-re-admission thrashing whenever KV block capacity is tight under chunked prefill:

- **Zero net progress & wasted forward-pass compute**: On every decode step of a higher-priority running sequence that holds the remaining blocks, the preempted victim is evicted in Phase 1 (discarding its KV cache), immediately re-admitted in Phase 3 of the same `step()`, and run through `model.forward_paged()` only to be evicted again on the very next step. In a 2-request workload (`block_size=16`, `num_blocks=3`, 17-token decode + 32-token prompt), the victim was preempted and re-admitted on **16 consecutive steps**, making **zero net progress for 15 straight steps** while recomputing **241 wasted tokens** (7.5× its 32-token prompt) and inflating total forwarded tokens from **65** to **306** (**4.7×**).
- **Co-running latency degradation**: Because each decode step of the higher-priority sequence carries a wasted prefill chunk for the thrashing victim inside `model.forward_paged()`, the higher-priority sequence's mean inter-token latency (`itl_ms`) degraded by **+63%** (`7.29 ms` vs `4.483 ms` in the `swap` control) and total wall-clock time increased by **+39%** (`134.97 ms` vs `97.20 ms` on CPU `TINY_TEST_CONFIG`).
- **Permanent telemetry distortion**: `total_preemptions` (`16` vs `1`), `victim.preempt_count` (`16` vs `1`), `total_recomputed_tokens` (`241`), and `total_prefill_tokens` (`289` vs `48` actual prompt tokens) remain permanently inflated after `run_until_complete()` completes.
- **Recovery / unaffected invariants**: Once the higher-priority sequence finishes and releases its blocks, the victim eventually completes with correct `generated_ids` and intact `BlockManager.check_invariants()`, so output token parity and block conservation are not broken, but all wasted compute, latency overhead, and distorted metrics are permanent.

### Trigger scenario

Required configuration: `ContinuousBatchingEngine` with default `preemption_mode="recompute"`, tight physical KV pool, and chunked prefill (`max_num_batched_tokens` smaller than total pending prompt tokens). Triggers under all three scheduling policies (`fifo`, `decode_priority`, and `sjf`).

Minimal sequence (2 requests, `num_blocks=3`, `block_size=2`, `max_num_batched_tokens=3`, `max_running_seqs=2`):

1. Submit `seq 0` (`prompt_ids=[1, 1]`, `max_new_tokens=2`) and `seq 1` (`prompt_ids=[1, 1, 1, 1]`, `max_new_tokens=2`) via `engine.add_request(...)`.
2. Call `engine.step()` (Step 1): `seq 0` prefills 2 tokens (block 0) and emits its first generated token (`num_computed_tokens=2`, `total_len=3`); `seq 1` prefills 1 token (block 1, `num_computed_tokens=1`). 1 free block remains.
3. Call `engine.step()` (Step 2):
   - Phase 1 reserves 1 free block for `seq 0`'s decode token (`reserved_blocks=1`, `token_budget=2`).
   - Phase 1 inspects `seq 1`, which needs 1 more block (`blocks_needed_for_append(1, 2) == 1`); `reserved_blocks + needed_blocks = 2 > 1` free block, so Phase 1 pops `seq 1` and calls `_preempt_one(seq 1)`, freeing block 1 (now **2** free blocks), resetting `seq 1.num_computed_tokens = 0`, incrementing `preempt_count` and `total_recomputed_tokens`, and pushing `seq 1` to `self.waiting.appendleft`.
   - Phase 3 of the **same `step()`** immediately pops `seq 1` from `self.waiting`, computes `chunk_len = min(4, 2) = 2` and `needed_blocks = 1`, checks `reserved_blocks + needed_blocks = 2 <= 2` free blocks (satisfied because `seq 1`'s own freed block is now available), re-admits `seq 1` into `self.running`, and executes `model.forward_paged()` on both sequences in Phase 4.

Sustained thrashing sequence (`num_blocks=3`, `block_size=16`, `max_num_batched_tokens=17`, `max_running_seqs=2`, `seq 0`: 16-token prompt + `max_new_tokens=17`, `seq 1`: 32-token prompt + `max_new_tokens=2`):

1. Step 1 fills block 0 with `seq 0` (16 tokens) and allocates block 1 for `seq 1` (1 token).
2. Step 2 preempts `seq 1` in Phase 1 and immediately re-admits it in Phase 3 for 16 tokens (1 block), leaving 0 free blocks while `seq 0` holds 2 blocks.
3. On every subsequent decode step of `seq 0` (Steps 3–17), `seq 0` needs 0 new blocks (`token_budget` remains 16), `seq 1` needs a 2nd block with 0 free blocks -> Phase 1 preempts `seq 1` (discarding all 16 computed tokens and freeing its 1 block) -> Phase 3 immediately re-admits `seq 1` for the exact same 16 tokens (`[0..15]`) in the same `step()`.

### Root cause

In `src/infer_engine/scheduler.py` (line numbers below refer to uninstrumented `HEAD` `f050d38`; instrumented working-tree equivalents are noted in Supporting evidence):

- `_preempt_one` (`src/infer_engine/scheduler.py:278-282`) implements `preemption_mode == "recompute"` by freeing the victim's blocks, resetting `victim.num_computed_tokens = 0`, and pushing the victim to the front of `self.waiting`:
  ```python
  self.total_recomputed_tokens += victim.num_computed_tokens
  self.manager.free_sequence(victim.seq_id)
  victim.num_computed_tokens = 0
  self.waiting.appendleft(victim)
  ```
- Phase 1 of `step()` (`src/infer_engine/scheduler.py:457-479`) invokes `_preempt_one(victim)` whenever `_ensure_free_blocks(reserved_blocks + needed_blocks)` fails, but does **not** record preempted sequence IDs or set a flag indicating that preemption occurred in this iteration.
- Phase 3 of the same `step()` (`src/infer_engine/scheduler.py:516-547`) unconditionally runs `while self.waiting and len(self.running) < self.max_running_seqs and token_budget > 0:`. Because `victim` sits at the front of `self.waiting` and its just-freed blocks now reside in `self.manager.free_blocks`, Phase 3 computes `needed_blocks = ceil(min(len(all_toks), token_budget) / block_size)` from offset 0 (which is `<=` the blocks `victim` just freed), passes `_ensure_free_blocks(reserved_blocks + needed_blocks)`, and immediately re-admits `victim` into `self.running` and `scheduled`.
- By contrast, in `preemption_mode == "swap"`, Phase 2 (`src/infer_engine/scheduler.py:489-502`) requires `reserved_blocks + blocks_for_swap + extra_blocks` (all previously held blocks plus new blocks), so a sequence swapped out for lacking blocks cannot be swapped back in during the same step.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 20/20 |

- **Test path**: `repro/test_bugMC-8_same_step_preempt_readmit.py`
- **Method**: Level 0 (`Public API` only; no source modifications, no private/internal hooks, no state injection).
- **Exact command**:
  ```bash
  OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=confirmation/shared-worktree/src timeout -k 10s 60s labs/llm-system/engine/.venv/bin/python repro/test_bugMC-8_same_step_preempt_readmit.py < /dev/null 2>&1 | tee confirmation/MC-8/repro.log
  ```
- **Decisive verbatim output** (full log at `confirmation/MC-8/repro.log`):
  ```text
  === [1] Exact MC-8 Counterexample Replay (Level 0: Public API) ===
  Exact CE reproduced: 5/5
    step1_tokens=3, step2_tokens=3 (expected 1 if seq1 not re-admitted in step 2)
    preempted_in_step2=True, readmitted_same_step=True, seq1_computed_after_step2=2
    total_preemptions=1, total_recomputed_tokens=1, total_prefill_tokens=7 (actual prompt sum=6)

  === [2] Sustained Per-Step Recompute Thrashing (Level 0: Public API) ===
  policy=fifo            reproduced=5/5 steps=19 total_preemptions=16 same_step_readmits=16 recomputed_toks=241 prefill_toks=289/48 forwarded_toks=306 mean_seq0_itl_ms=7.29 wall_ms=134.97
    fifo same_step_readmit_steps=[2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17]
    fifo seq1 num_computed_tokens per step=[1, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 32, 33]
  policy=decode_priority reproduced=5/5 steps=19 total_preemptions=16 same_step_readmits=16 recomputed_toks=241 prefill_toks=289/48 forwarded_toks=306 mean_seq0_itl_ms=7.062 wall_ms=130.53
  policy=sjf             reproduced=5/5 steps=34 total_preemptions=16 same_step_readmits=16 recomputed_toks=241 prefill_toks=289/48 forwarded_toks=321 mean_seq0_itl_ms=7.242 wall_ms=201.24

  === [3] Control: Identical Workload with preemption_mode='swap' ===
  mode=swap            reproduced=0/1 steps=20 total_preemptions=1 same_step_readmits=0 recomputed_toks=0 prefill_toks=48/48 forwarded_toks=65 mean_seq0_itl_ms=4.483 wall_ms=97.2

  RESULT: BUG MC-8 REPRODUCED (Level 0 Public API)
  ```
- **Observed vs expected behavior**:
  - *Observed*: In the minimal sequence, Step 2 preempts `seq 1` (`preempted_in_step2=True`) and immediately re-admits it in the same step (`readmitted_same_step=True`, `step2_tokens=3`, `seq1_computed_after_step2=2`). In the multi-step workload, `seq 1` is preempted and re-admitted on all 16 consecutive steps `[2..17]`, keeping `num_computed_tokens` stuck at `16` for 15 straight steps while forwarding `306` tokens (`241` recomputed, `289` prefill vs `48` prompt tokens).
  - *Expected*: A sequence preempted in Phase 1 should remain queued in `self.waiting` at least for the remainder of the current `step()` (and waiting-queue admission should be skipped whenever Phase 1 performed preemptions, matching vLLM's scheduler), avoiding immediate same-step re-admission and per-step recompute thrashing.
- **Negative control**: On the identical workload with `preemption_mode="swap"`, `total_preemptions=1`, `same_step_readmits=0`, `recomputed_toks=0`, `prefill_toks=48/48`, `forwarded_toks=65`, `mean_seq0_itl_ms=4.483`, and `wall_ms=97.2`.

### Suggested fix

Follow standard vLLM continuous-batching scheduler discipline in `ContinuousBatchingEngine.step()` (`src/infer_engine/scheduler.py`):

1. Track `preempted_in_phase1 = False` (or `preempted_this_step: set[int] = set()`) in Phase 1 whenever `self._preempt_one(victim)` is called (`src/infer_engine/scheduler.py:475`).
2. Skip Phase 3 waiting-queue admission (and Phase 2 swap-in) when `preempted_in_phase1` is `True`:
   ```python
   if not preempted_in_phase1:
       # Phase 2 & Phase 3 ...
   ```
3. To also prevent alternate-step thrashing across subsequent steps (where `seq 1` would otherwise re-enter on step $t+1$ with 1 block and get preempted again on step $t+2$), consider requiring Phase 3 admission of a previously preempted request (or any waiting request when `self.running` is non-empty) to have enough free blocks for its full uncached prompt (or `all_tokens`) rather than a single partial chunk when memory is tight.

*(Not tested in code because the shared confirmation checkout is read-only.)*

## Bug 9: Non-Atomic `BlockManager.allocate_slots_with_cow` Leaves Uncopied Uninitialized COW Block and Stale `seq_lens` After Mid-Loop `MemoryError`

**Conditions** · Affects direct memory-cache callers only; the continuous batching scheduler currently pre-reserves blocks beforehand

**Location**: `src/infer_engine/paged_kv.py:132-167`, `src/infer_engine/paged_kv.py:271-278` (analogous non-atomic loop at `src/infer_engine/paged_kv.py:169-195`)

### Impact

When a direct caller of `PagedKVCache.allocate_slots_with_cow` attempts a multi-token append on a forked sequence with insufficient free physical blocks (1 free block available while 1 COW block plus at least 1 additional block are needed), the call raises `MemoryError` **after** silently replacing the sequence's tail entry in `page_tables[seq_id]` with a newly allocated physical block whose KV tensors were never copied.

Observed harm:
- **Permanent silent KV corruption**: `page_tables[seq_id]` permanently points to an uncopied block containing uninitialized `torch.empty` memory or stale KV tensors from a previously freed sequence, while `seq_lens[seq_id]` stays unchanged and `BlockManager.check_invariants()` still passes.
- **Wrong consumer outputs**: `PagedKVCache.gather_sequence_kv` returns corrupted KV tensors (`max_abs_diff = 3.659291` on layer 0 K, `3.556392` on V); a caller that catches `MemoryError` and retries with a smaller chunk (`allocate_slots_with_cow(0, 1)`, which now succeeds with 0 free blocks needed) feeds corrupted KV into `MiniLLM.forward_paged`, producing severely diverged logits (`max_logit_diff = 4.341793`) and the wrong greedy token (`176` instead of reference `90`). `PagedKVCache.swap_out_sequence` persists the corrupted block to CPU memory (`max_abs_diff = 3.659291`). Freeing the sibling sequence does not recover the lost KV.
- **Spurious resource/counter mutation**: `num_free_blocks` permanently drops from `1` to `0` and `total_cow_copies` increments by `1` despite the failed call and zero physical tensor copies.
- **Analogous block leak in `BlockManager.allocate_slots`**: A mid-loop `MemoryError` in `allocate_slots` leaks all physical blocks allocated by earlier loop iterations into `page_tables[seq_id]` while `seq_lens[seq_id]` remains stale (`0` for a new sequence), starving subsequent valid allocations for unrelated sequences while `check_invariants()` still passes.

Scope boundary: `ContinuousBatchingEngine.step()` (`src/infer_engine/scheduler.py:439-565`) currently avoids hitting this failure in Phase 4 because Phases 1–3 pre-reserve `blocks_needed_for_append` before invoking `allocate_slots_with_cow`. The live harm affects direct public callers of `PagedKVCache` / `BlockManager` (such as MCTS branching or custom decode loops like `tests/test_infer_engine.py:551-632` and `tools/bench_suite.py:808-850`) and would also trigger in any scheduler path whose pre-reservation drifts from actual block demand.

### Trigger scenario

Required setup: `PagedKVCache` with `num_blocks=2`, `block_size=2` (any `num_blocks >= 2`, `block_size >= 2` with exactly 1 free block remaining works).

1. Run a normal prior sequence (`seq_id=99`, 4 tokens) through `allocate_slots_with_cow` + `MiniLLM.forward_paged`, then release it via `free_sequence(99)` so recycled free blocks hold valid prior-sequence KV tensors (realistic pool reuse; on unrecycled blocks the target block holds uninitialized `torch.empty` memory).
2. Prefill `seq_id=0` with 1 token (`[17]`, non-block-aligned for `block_size=2`) via `kv.allocate_slots_with_cow(0, 1)` + `MiniLLM.forward_paged`. `seq_id=0` occupies 1 physical block (`old_bid`), `seq_lens[0] == 1`, and `num_free_blocks == 1`.
3. Fork `seq_id=0` to `seq_id=1` via `kv.fork_sequence(0, 1)`. Both sequences share `old_bid` (`refcounts[old_bid] == 2`), and 1 free block (`new_bid`) remains.
4. Call `kv.allocate_slots_with_cow(0, 2)` (requires 2 blocks: 1 COW tail block for `i=0` + 1 new block for `i=1`, with only 1 free block available):
   - Iteration `i=0` (`pos=1, logical_blk=0`) pops `new_bid`, overwrites `page_tables[0][0] = new_bid`, calls `dec_ref(old_bid)`, and increments `total_cow_copies`.
   - Iteration `i=1` (`pos=2, logical_blk=1`) calls `alloc_block()` on an empty `free_blocks` list and raises `MemoryError`.
   - `PagedKVCache.allocate_slots_with_cow` exits before its physical tensor copy loop.
5. The caller catches `MemoryError` and reads `kv.gather_sequence_kv(0, 0)`, falls back to a 1-token append `kv.allocate_slots_with_cow(0, 1)` + `MiniLLM.forward_paged`, or swaps out `seq_id=0` via `kv.swap_out_sequence(0)`.

### Root cause

In uninstrumented `HEAD` (`f050d38`, identical to upstream `f7dc720`):
- `BlockManager.allocate_slots_with_cow` (`src/infer_engine/paged_kv.py:132-167`, loop at `L149-164`) mutates `self.page_tables[seq_id]`, `self.free_blocks`, `self.refcounts`, and `self.total_cow_copies` inside the per-token `for i in range(num_new_tokens)` loop without first checking `self.blocks_needed_for_append(seq_id, num_new_tokens) <= self.num_free_blocks` and without rolling back on `MemoryError`. It updates `self.seq_lens[seq_id]` only after the loop completes (`L166`).
- `PagedKVCache.allocate_slots_with_cow` (`src/infer_engine/paged_kv.py:271-278`) defers all physical `k_pools`/`v_pools` `.copy_()` operations (`L274-277`) until after `self.manager.allocate_slots_with_cow(...)` returns (`L273`). When `MemoryError` unwinds out of `L273`, the COW page-table redirect and `dec_ref(old_bid)` have already committed, while the physical copy never executes.
- `PagedKVCache.__init__` (`src/infer_engine/paged_kv.py:245-260`) allocates `k_pools` and `v_pools` with `torch.empty(...)`, and `free_sequence` does not zero freed blocks.
- `BlockManager.check_invariants` (`src/infer_engine/paged_kv.py:50-65`) only validates `free_blocks` vs `refcounts` conservation and cannot detect uncopied COW blocks or `len(page_tables[seq_id]) != ceil(seq_lens[seq_id] / block_size)`.
- `BlockManager.allocate_slots` (`src/infer_engine/paged_kv.py:169-195`) has the same non-atomic per-token allocation loop without an upfront capacity check or rollback.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugMC-9_cow_midloop_oom.py`
- **Method**: Level 0 (`Public API`), no source modification.
- **Exact command**:
```bash
timeout -k 10s 60s labs/llm-system/engine/.venv/bin/python -u repro/test_bugMC-9_cow_midloop_oom.py < /dev/null 2>&1 | tee confirmation/MC-9/repro.log
```
- **Decisive captured output**:
```text
[ALLOCATE_SLOTS OBSERVED] after MemoryError: page_tables={0: [0, 1]}, seq_lens={0: 0}, num_free_blocks=0
[MC-9 OBSERVED] after MemoryError: page_tables[0]=[0] (was [1], expected_free=0), page_tables[1]=[1], seq_lens[0]=1, refcounts=[1, 1], num_free_blocks=0, total_cow_copies=1
[MC-9 CONSUMER gather_sequence_kv] layer0 max_abs_diff: K=3.659291, V=3.556392 (expected 0.0)
[MC-9 CONSUMER MiniLLM.forward_paged] fallback_slots=[(0, 1)], max_logit_diff=4.341793, pred_corrupt=176, pred_ref=90
[MC-9 CONSUMER swap_out_sequence] swapped slot0 K max_abs_diff=3.659291
```
- **Expected vs observed**: On `MemoryError`, `allocate_slots_with_cow` should leave `page_tables[0] == [1]`, `refcounts[1] == 2`, `num_free_blocks == 1`, `total_cow_copies == 0`, and `gather_sequence_kv` / `forward_paged` matching the dense reference (`max_abs_diff == 0.0`, greedy token `90`). Instead, `page_tables[0]` silently changed to uncopied block `[0]`, `num_free_blocks` dropped to `0`, `gather_sequence_kv` returned stale KV (`max_abs_diff = 3.659291`), and `MiniLLM.forward_paged` emitted wrong token `176` (`max_logit_diff = 4.341793`).
- **Control** (same test suite, `test_control_sufficient_free_blocks_preserves_kv_and_parity` with `num_blocks=3`, 2 free blocks available):
```text
[CONTROL] prefix_K_diff=0.000000, max_logit_diff=0.000002, pred=8, ref=8
```

### Suggested fix

Add an upfront capacity guard at the start of both `BlockManager.allocate_slots_with_cow` (`src/infer_engine/paged_kv.py:132`) and `BlockManager.allocate_slots` (`src/infer_engine/paged_kv.py:169`), matching sibling `PagedKVCache.swap_in_sequence` (`src/infer_engine/paged_kv.py:340-341`):

```python
if not self.can_append(seq_id, num_new_tokens):
    raise MemoryError("KV cache out of physical blocks.")
```

Additionally, for defense in depth in `PagedKVCache.allocate_slots_with_cow`, perform the physical `k_pools`/`v_pools` `.copy_()` before committing the page-table replacement / `dec_ref(old_bid)` (or roll back `page_tables`, `refcounts`, `free_blocks`, and `total_cow_copies` on any exception during the copy loop), and verify `len(table) == math.ceil(seq_len / self.block_size)` in `BlockManager.check_invariants()`.

*Fix status*: Not tested against source (shared confirmation checkout is read-only).

## Bug 10: `PagedKVCache.swap_in_sequence` Permanently Leaks Physical Blocks on Layer Copy Failure or Active `seq_id` Overwrite

**Conditions** · Mid-loop single-cache copy failures required injected faults; active-identifier overwrites and mismatched swap records triggered directly

**Location**: `src/infer_engine/paged_kv.py:339-350`

### Impact
Calling `PagedKVCache.swap_in_sequence` either when the layer copy loop raises an exception (e.g., transient GPU/device OOM during `k_cpu.to(self.device)` or an incompatible `SwapRecord`) or when `seq_id` is already active in `manager.page_tables` permanently leaks physical KV cache blocks (`refcounts[bid] == 1` with zero references in `page_tables`). The leak does not self-heal: `BlockManager.check_invariants()` still passes, and `BlockManager.free_sequence(seq_id)` cannot reclaim the orphaned blocks.

Observed harm to real callers:
- Subsequent allocations via `PagedKVCache.allocate_slots_with_cow` / `BlockManager.alloc_block` (`src/infer_engine/paged_kv.py:67-74`, `271-278`) fail with `MemoryError: KV cache out of physical blocks.` even when `page_tables` is empty.
- Subsequent requests submitted to `ContinuousBatchingEngine.run_until_complete` (`src/infer_engine/scheduler.py:672-677`) stall and fail with `RuntimeError: Scheduler has pending requests but cannot make progress` because `_validate_request` accepts full-pool requests that Phase 3 can never allocate after blocks are permanently lost.
- In `ContinuousBatchingEngine.step` Phase 2 (`src/infer_engine/scheduler.py:503-508`), `(req, rec)` is popped from `self.swapped` before `swap_in_sequence` runs, so a copy failure drops the sequence in addition to leaking all of its newly allocated blocks.

### Trigger scenario

**Path A — Layer copy failure during `swap_in_sequence`:**
1. Initialize a `PagedKVCache` with `num_blocks = 2`, allocate 1 block for `seq_id = 0` via `allocate_slots_with_cow`, and swap it out via `rec = swap_out_sequence(0)`.
2. Call `swap_in_sequence(0, rec)` when the per-layer copy loop raises (for example, a transient device OOM on `k_cpu.to(self.device)` at layer 1 in `ContinuousBatchingEngine.step` Phase 2 or direct `PagedKVCache` usage, or passing a `SwapRecord` from a cache with more layers / mismatched dtype).
3. `alloc_block()` has already removed block `0` from `free_blocks` and set `refcounts[0] = 1`, but the exception exits before `manager.page_tables[0] = new_blocks`. Calling `free_sequence(0)` cannot recover block `0`.
4. Any subsequent allocation or `ContinuousBatchingEngine` request requiring all `num_blocks` fails with `MemoryError` or `RuntimeError: Scheduler has pending requests but cannot make progress`.

**Path B — Active `seq_id` overwrite during `swap_in_sequence`:**
1. **Direct API**: Allocate block `0` for `seq_id = 0`, call `rec = kv.swap_out_sequence(0)`, allocate block `0` again for `seq_id = 0`, then call `kv.swap_in_sequence(0, rec)`. `page_tables[0]` is silently overwritten with `[1]` while block `0` stays allocated with `refcounts[0] = 1` and zero references. Freeing `seq_id = 0` leaves `page_tables == {}` and `num_free_blocks == 1 < 2`.
2. **Through `ContinuousBatchingEngine` (`preemption_mode="swap"`, `num_blocks=4`, `block_size=4`, `max_running_seqs=2`)**:
   1. Enqueue `req0` (`seq_id=0`, 8 prompt tokens), `req1_a` (`seq_id=1`, 8 prompt tokens), and `req1_b` (`seq_id=1`, 2 prompt tokens) — `add_request` does not reject duplicate `seq_id`s.
   2. Step 1 admits `req0` and `req1_a` (4/4 blocks used). Step 2 preempts `req1_a` to `engine.swapped` (2 blocks), cannot yet swap `req1_a` back in, and admits `req1_b` (`seq_id=1`, 1 block) in Phase 3.
   3. Step 3 swaps `req1_a` back in via `self.paged_kv.swap_in_sequence(1, rec)` while `req1_b` is still active in `page_tables[1]`, permanently leaking `req1_b`'s block (`refcounts=[0, 0, 1, 0]`, `free=3/4` after draining).
   4. A follow-up valid 4-block request (`seq_id=2`, 15 prompt tokens, `max_new_tokens=2`) fails with `RuntimeError: Scheduler has pending requests but cannot make progress`.

### Root cause
In `src/infer_engine/paged_kv.py` (`HEAD` lines `339-350`; instrumented worktree lines `397-425`):

```python
    def swap_in_sequence(self, seq_id: int, rec: SwapRecord) -> None:
        num_seq_blocks = len(rec.layers_kv[0][0])
        if num_seq_blocks > self.manager.num_free_blocks:
            raise MemoryError("Not enough free GPU blocks to swap sequence back in.")
        new_blocks = [self.manager.alloc_block() for _ in range(num_seq_blocks)]
        idx = torch.tensor(new_blocks, device=self.device, dtype=torch.long)
        for layer_idx, (k_cpu, v_cpu) in enumerate(rec.layers_kv):
            self.k_pools[layer_idx].index_copy_(0, idx, k_cpu.to(self.device))
            self.v_pools[layer_idx].index_copy_(0, idx, v_cpu.to(self.device))
        self.manager.page_tables[seq_id] = new_blocks
        self.manager.seq_lens[seq_id] = rec.num_tokens
```

1. **Missing active-`seq_id` guard**: Unlike `BlockManager.attach_prefix_blocks` (`HEAD` line `113`: `assert seq_id not in self.page_tables`) and `BlockManager.fork_sequence` (`HEAD` lines `124-125`: `if dst_seq_id in self.page_tables: raise ValueError(...)`), `swap_in_sequence` does not check `seq_id in self.manager.page_tables` before overwriting `self.manager.page_tables[seq_id] = new_blocks`. In addition, `ContinuousBatchingEngine._validate_request` / `add_request` (`src/infer_engine/scheduler.py`, `HEAD` lines `171-189`) does not reject duplicate active `seq_id`s.
2. **Missing rollback on copy failure**: `new_blocks` are allocated via `alloc_block()` (`refcounts[bid] = 1`) before `torch.tensor(...)` and the per-layer `.to(self.device)` / `index_copy_` loop, with no `try/except` calling `self.manager.dec_ref(bid)` for every allocated block on exception.
3. **Blind spot in `check_invariants()`**: `BlockManager.check_invariants()` (`HEAD` lines `50-65`) only checks `used_count (rc > 0) + len(free_blocks) == num_blocks`, not that each block's `refcount` matches live references in `page_tables` (and prefix cache), so permanently leaked blocks pass invariant checks undetected.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 15/15 |
| State injection | 10/10 |

- **Test file**: `repro/test_bugMC-10_swap_in_leak.py`
- **Source modification**: None (read-only `shared-worktree`).
- **Exact command**:
```bash
timeout -k 10s 2m env PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 labs/llm-system/engine/.venv/bin/python repro/test_bugMC-10_swap_in_leak.py < /dev/null 2>&1 | tee repro/MC-10.log
```
- **Decisive verbatim output** (full log at Bug 10.log (`repro/MC-10.log`)):
```text
=== MC-10 Reproduction Suite ===
[CONTROL] happy_path: ok_mid=True ({}) ok_end=True ({}) free=2/2 -> PASS
[LEVEL 0 / Public API] direct_overwrite: old_blocks=[0] new_blocks=[1] after_swap_mismatch={0: (1, 0)} after_free_page_tables={} after_free_refcounts=[1, 0] free=1/2 check_invariants=PASSED consumer_alloc_error='MemoryError: KV cache out of physical blocks.' -> REPRODUCED
[LEVEL 0 / Public API] direct_copy_fail (layer_count): copy_exc='IndexError: list index out of range' page_tables={} refcounts=[1, 0] free=1/2 mismatch={0: (1, 0)} check_invariants=PASSED consumer_alloc_error='MemoryError: KV cache out of physical blocks.' -> REPRODUCED
[LEVEL 0 / Public API] engine_overwrite: preemptions=1 leak_seen_at_step=3 leak_mismatch={2: (1, 0)} step_exc=None final_page_tables={} final_refcounts=[0, 0, 1, 0] free=3/4 check_invariants=PASSED followup_engine_error='RuntimeError: Scheduler has pending requests but cannot make progress' -> REPRODUCED
[LEVEL 2 / State injection (MC State 1-6)] direct_copy_fail_same_cache: copy_exc='RuntimeError: CUDA out of memory during layer 1 swap-in' page_tables={} refcounts=[1, 0] free_blocks=[1] mismatch={0: (1, 0)} check_invariants=PASSED consumer_alloc_error='MemoryError: KV cache out of physical blocks.' -> REPRODUCED
[LEVEL 2 / State injection (Engine Phase 2)] engine_copy_fail: swapped_seq=1 swapped_blocks=2 step_exc='RuntimeError: CUDA out of memory during engine Phase 2 swap-in' remaining_swapped=0 page_tables={} refcounts=[0, 1, 0, 1] free=2/4 mismatch={1: (1, 0), 3: (1, 0)} check_invariants=PASSED followup_engine_error='RuntimeError: Scheduler has pending requests but cannot make progress' -> REPRODUCED

=== Batch Summary ===
Control (happy path): PASS
  Public API (direct overwrite): 5/5
  Public API (direct copy fail): 5/5
  Public API (engine overwrite): 5/5
  State injection (MC State 1-6 direct copy fail): 5/5
  State injection (engine Phase 2 copy fail): 5/5
```
- **Observed vs. expected**: After either a failed `swap_in_sequence` copy or an active `seq_id` swap-in, `free_blocks` is permanently reduced below `num_blocks` with orphaned `refcounts[b] == 1` entries (`page_tables == {}`), `check_invariants()` still passes, and subsequent valid allocations / engine runs fail with `MemoryError` / `RuntimeError`. Expected behavior: `swap_in_sequence` rejects an already-active `seq_id` before allocating any blocks, rolls back all `new_blocks` via `dec_ref` if any step before committing `page_tables[seq_id]` raises, and leaves `num_free_blocks == num_blocks` when no sequences are active.
- **Negative control**: On the normal path (`swap_out_sequence(0)` -> `swap_in_sequence(0, rec)` -> `free_sequence(0)`), refcount accounting holds (`ok_mid=True`, `ok_end=True`, `free=2/2`) and a subsequent full-pool allocation succeeds.

### Suggested fix
In `PagedKVCache.swap_in_sequence` (`src/infer_engine/paged_kv.py:339-350`), validate preconditions before allocating and roll back `new_blocks` on any exception:

```python
    def swap_in_sequence(self, seq_id: int, rec: SwapRecord) -> None:
        if seq_id in self.manager.page_tables:
            raise ValueError(f"Sequence {seq_id} is already active in page_tables.")
        if len(rec.layers_kv) != self.num_layers:
            raise ValueError(
                f"SwapRecord has {len(rec.layers_kv)} layers, expected {self.num_layers}."
            )
        num_seq_blocks = len(rec.layers_kv[0][0])
        if num_seq_blocks > self.manager.num_free_blocks:
            raise MemoryError("Not enough free GPU blocks to swap sequence back in.")
        new_blocks = [self.manager.alloc_block() for _ in range(num_seq_blocks)]
        try:
            idx = torch.tensor(new_blocks, device=self.device, dtype=torch.long)
            for layer_idx, (k_cpu, v_cpu) in enumerate(rec.layers_kv):
                self.k_pools[layer_idx].index_copy_(0, idx, k_cpu.to(self.device))
                self.v_pools[layer_idx].index_copy_(0, idx, v_cpu.to(self.device))
        except Exception:
            for bid in new_blocks:
                self.manager.dec_ref(bid)
            raise
        self.manager.page_tables[seq_id] = new_blocks
        self.manager.seq_lens[seq_id] = rec.num_tokens
```

Additionally, in `ContinuousBatchingEngine`:
- Reject duplicate active `seq_id`s across `waiting`, `running`, and `swapped` in `_validate_request` / `add_group_request` (`src/infer_engine/scheduler.py:171-235`).
- In Phase 2 (`src/infer_engine/scheduler.py:503-508`), call `self.swapped.popleft()` only after `swap_in_sequence` succeeds.

*(Not tested in-tree because `shared-worktree` is read-only.)*

## Bug 11: `speculative_generate` Overflows Model `max_seq_len` RoPE Tables at `P + max_new_tokens == max_seq_len + 1`

**Conditions** · Single-token final verification rounds are masked by tensor broadcasting rather than raising an error

**Location**: `src/infer_engine/speculative.py:180-185` (worktree `:247-252`), `src/infer_engine/model.py:587-589`, `src/infer_engine/model.py:143`

### Impact

Calling `speculative_generate` at the model's exact maximum context boundary (`len(prompt_ids) + max_new_tokens == target_model.cfg.max_seq_len + 1`, equivalently `max_cached_tokens == max_seq_len`) crashes with an unhandled `RuntimeError` in `apply_rope` whenever a verification round proposes `k_steps == remaining >= 2` draft tokens. The same inputs are explicitly accepted and completed by `ContinuousBatchingEngine` (`src/infer_engine/scheduler.py:183-186`) and by autoregressive dense decoding (`StaticKVCache` / no-cache).

The call aborts completely with no tokens returned and no recovery path. The failure occurs in both greedy (`temperature=0.0`) and sampling (`temperature > 0.0`) modes, with both fixed `gamma` (including the default `gamma=4`) and `dynamic_gamma=True`, and in both single-round and multi-round speculative decoding. When `k_steps == remaining == 1`, `cos_all[start_pos : start_pos + 2]` is still truncated to 1 row, but PyTorch singleton broadcasting on dimension 1 silently masks the exception by applying position `max_seq_len - 1`'s RoPE to the unused trailing token.

### Trigger scenario

1. Configure `target_model` and `draft_model` with any `ModelConfig(max_seq_len=M)` (e.g., `max_seq_len=4` or the built-in preset `TINY_TEST_CONFIG` with `max_seq_len=512`).
2. Choose `prompt_ids` of length `P` and `max_new_tokens >= 3` such that `P + max_new_tokens == M + 1` (for example, `M=4, P=2, max_new_tokens=3, gamma=2`, or `TINY_TEST_CONFIG` `M=512, P=509, max_new_tokens=4, gamma=4`, or multi-round `M=512, P=500, max_new_tokens=13, gamma=4`).
3. Call `speculative_generate(target_model, draft_model, prompt_ids, max_new_tokens, gamma=...)`.
4. Prefill runs at positions `0 .. P - 1` and emits the first token, leaving `target_pos == P` and `remaining == max_new_tokens - 1`. In the round where `remaining <= gamma` (and `remaining >= 2`), the draft loop proposes `k_steps == remaining` tokens at positions `<= M - 1`.
5. Target verification constructs `verify_ids = [generated[-1]] + draft_tokens` of length `k_steps + 1` and calls `target_model.forward_dense(verify_tensor, target_kv, start_pos=target_pos)` with `target_pos + len(verify_ids) == M + 1`.
6. `MiniLLM.forward_dense` slices `cos_all[target_pos : M + 1]`, which truncates to length `k_steps`, and `apply_rope` raises `RuntimeError` due to the dimension-1 mismatch (`k_steps + 1` vs `k_steps`).

### Root cause

In `src/infer_engine/scheduler.py:183-186`, the engine defines the valid context boundary as `len(prompt_ids) + max_new_tokens - 1 <= model.cfg.max_seq_len` because the final output token is returned to the caller without being cached or forwarded through the model.

In `speculative_generate` (`src/infer_engine/speculative.py:180-185`, instrumented worktree `:247-252`), target verification unconditionally includes the trailing draft token:

```python
verify_ids = [generated[-1]] + draft_tokens
verify_tensor = torch.tensor([verify_ids], device=device, dtype=torch.long)
t_logits_all = target_model.forward_dense(verify_tensor, target_kv, start_pos=target_pos)[
    0
].float()
```

The trailing entry `draft_tokens[-1]` produces `t_logits_all[k_steps]`, which is only needed to sample a bonus token when `accepted == k_steps and len(generated) < max_new_tokens` (`src/infer_engine/speculative.py:215-216`, worktree `:330-331`). When `k_steps == remaining`, accepting all `k_steps` tokens already satisfies `len(generated) == max_new_tokens`, so `t_logits_all[k_steps]` is never read. Passing `draft_tokens[-1]` anyway pushes `start_pos + seq_len` to `P + max_new_tokens == max_seq_len + 1`.

In `MiniLLM.forward_dense` (`src/infer_engine/model.py:552-557`, `587-589`), `_get_rope` allocates `cos_all` and `sin_all` with shape `[cfg.max_seq_len, head_dim // 2]`, and `forward_dense` slices `cos_all[start_pos : start_pos + seq_len]` without bounds checking. Because `StaticKVCache` is pre-allocated to `P + max_new_tokens + effective_max_gamma + 4` (`src/infer_engine/speculative.py:87`, worktree `:88`), KV cache allocation does not catch the overrun. Python slicing silently truncates `cos` and `sin` to length `k_steps` instead of `k_steps + 1`, so `DecoderLayer.forward_dense` (`src/infer_engine/model.py:397-400`) passes mismatched tensors into `apply_rope` (`src/infer_engine/model.py:143`), where `x1 * cos` fails with `RuntimeError` for any `k_steps >= 2`. Additionally, `speculative_generate` (`src/infer_engine/speculative.py:76-80`) performs no upfront `max_seq_len` validation.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 6/7 |

- **Test file**: `repro/test_bugMC-11_spec_rope_overflow.py`
- **Method**: Level 0 (`Public API`) — pure public API calls, no failpoints, no state injection, no source modifications. Across 7 boundary trials with `P + max_new_tokens == max_seq_len + 1`, all 6/6 trials with `k_steps >= 2` raised `RuntimeError`; 0/1 trial with `k_steps == 1` (`P=3, max_new_tokens=2, max_seq_len=4`) raised `RuntimeError` because PyTorch singleton broadcasting masked the truncated 1-row RoPE slice (still observed as `cos_all[3:5].shape=(1, 4)` instead of `(2, 4)`).
- **Source modification**: None (`shared-worktree` was not modified; `TLA_TRACE_MODE` unset).
- **Command**:
```bash
timeout -k 10s 2m env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONPATH=confirmation/shared-worktree/src labs/llm-system/engine/.venv/bin/python repro/test_bugMC-11_spec_rope_overflow.py < /dev/null 2>&1 | tee repro/MC-11.log
```
- **Decisive verbatim output** (from Bug 11.log (`repro/MC-11.log`)):
```text
=== Case: ctx4_P2_new3_same_draft_gamma2 ===
config: max_seq_len=4, P=2, max_new_tokens=3, P+max_new=5, max_cached=4, gamma=2, temp=0.0, dynamic_gamma=False
Autoregressive baseline (StaticKVCache & ContinuousBatchingEngine): OK -> [21, 13, 3]
TRIGGERED RuntimeError: The size of tensor a (3) must match the size of tensor b (2) at non-singleton dimension 1
  Traceback (most recent call last):
    File "repro/test_bugMC-11_spec_rope_overflow.py", line 116, in run_case
      res = speculative_generate(
            ^^^^^^^^^^^^^^^^^^^^^
    File "labs/llm-system/engine/.venv/lib/python3.11/site-packages/torch/utils/_contextlib.py", line 116, in decorate_context
      return func(*args, **kwargs)
             ^^^^^^^^^^^^^^^^^^^^^
    File "confirmation/shared-worktree/src/infer_engine/speculative.py", line 250, in speculative_generate
      t_logits_all = target_model.forward_dense(
                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^
    File "labs/llm-system/engine/.venv/lib/python3.11/site-packages/torch/utils/_contextlib.py", line 116, in decorate_context
      return func(*args, **kwargs)
             ^^^^^^^^^^^^^^^^^^^^^
    File "confirmation/shared-worktree/src/infer_engine/model.py", line 592, in forward_dense
      x = layer.forward_dense(x, cos, sin, idx, kv_cache, start_pos)
          ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    File "confirmation/shared-worktree/src/infer_engine/model.py", line 399, in forward_dense
      q = apply_rope(q, cos_b, sin_b).transpose(1, 2)
          ^^^^^^^^^^^^^^^^^^^^^^^^^^^
    File "confirmation/shared-worktree/src/infer_engine/model.py", line 143, in apply_rope
      out = torch.cat((x1 * cos - x2 * sin, x2 * cos + x1 * sin), dim=-1)
                       ~~~^~~~~
  RuntimeError: The size of tensor a (3) must match the size of tensor b (2) at non-singleton dimension 1
```
```text
=== Case: preset512_P509_new4_default_gamma4 ===
config: max_seq_len=512, P=509, max_new_tokens=4, P+max_new=513, max_cached=512, gamma=4, temp=0.0, dynamic_gamma=False
Autoregressive baseline (StaticKVCache & ContinuousBatchingEngine): OK -> [136, 48, 226, 208]
TRIGGERED RuntimeError: The size of tensor a (4) must match the size of tensor b (3) at non-singleton dimension 1
```
```text
=== Case: preset512_P500_new13_multi_round_default_gamma4 ===
config: max_seq_len=512, P=500, max_new_tokens=13, P+max_new=513, max_cached=512, gamma=4, temp=0.0, dynamic_gamma=False
Autoregressive baseline (StaticKVCache & ContinuousBatchingEngine): OK -> [164, 33, 17, 87, 203, 38, 192, 70, 69, 72, 108, 48, 226]
TRIGGERED RuntimeError: The size of tensor a (3) must match the size of tensor b (2) at non-singleton dimension 1
```
```text
SUMMARY: Level-0 Public API reproduced RuntimeError in 6/6 trials with k_steps>=2 (6/7 across all P+max_new_tokens==max_seq_len+1 trials).
```
- **Observed vs. expected**: Autoregressive decoding (`StaticKVCache` and `ContinuousBatchingEngine`) succeeds and produces `[21, 13, 3]` (ctx4), `[136, 48, 226, 208]` (preset512 single-round), and `[164, 33, 17, 87, 203, 38, 192, 70, 69, 72, 108, 48, 226]` (preset512 multi-round); `speculative_generate` crashes with `RuntimeError` instead of returning matching tokens.
- **Controls** (reported separately from the table above): Both negative controls one token below the boundary (`P + max_new_tokens == max_seq_len`: `control_ctx4_P2_new2` and `control_preset512_P508_new4`) succeeded and matched the autoregressive greedy outputs (`matches_greedy_ref=True`).

### Suggested fix

Untested (read-only shared worktree):

1. In `src/infer_engine/speculative.py:180` (worktree `:247`), omit the unused trailing draft token whenever `k_steps == remaining`:
   ```python
   verify_ids = [generated[-1]] + (draft_tokens[:-1] if k_steps == remaining else draft_tokens)
   ```
   This still produces `t_logits_all[0 .. k_steps - 1]` to verify every token in `draft_tokens`, keeps `target_pos + len(verify_ids) <= target_pos + remaining == P + max_new_tokens - 1 <= max_seq_len`, and preserves rejection handling because `target_kv` has entries through `target_pos + k_steps - 1 >= target_pos + accepted`.
2. In `src/infer_engine/speculative.py:76-80`, add upfront context-length validation matching `ContinuousBatchingEngine._validate_request`:
   ```python
   max_cached_tokens = len(prompt_ids) + max_new_tokens - 1
   if max_cached_tokens > min(target_model.cfg.max_seq_len, draft_model.cfg.max_seq_len):
       raise ValueError("Prompt + max_new_tokens - 1 exceeds model max_seq_len")
   ```
3. In `src/infer_engine/model.py:585-589`, check `if start_pos < 0 or start_pos + seq_len > self.cfg.max_seq_len: raise ValueError(...)` so out-of-bounds slices fail explicitly rather than silently truncating or broadcasting wrong RoPE rows.

## Bug 12: `speculative_generate(..., dynamic_gamma=True)` Stops Drafting Below `min_gamma` When `gamma &lt; min_gamma`

**Conditions** · Output tokens stay lossless; setting base draft length above the maximum instead over-allocates cache slots

**Location**: `src/infer_engine/speculative.py:78-79, 83, 144, 168-174`

### Impact

When a caller enables entropy-adaptive speculative decoding (`dynamic_gamma=True`) with `gamma < min_gamma`—including the common case of omitting `gamma` (default `4`) while configuring `min_gamma=5, max_gamma=8`—every drafting round with `remaining >= min_gamma` and draft entropy `>= extend_threshold` (default `0.1`) stops early at `k_steps == gamma < min_gamma`. The caller receives a permanently degraded `SpeculativeResult` (`mean_draft_len < min_gamma`, reduced `total_draft_tokens`, lower `mean_tokens_per_target_step`, and inflated `target_forward_calls`—for example `11` vs `5` target forward passes for `gamma=1, min_gamma=4, max_new_tokens=21`, and `7` vs `6` for default `gamma=4, min_gamma=5, max_new_tokens=31`). The extra target forward passes are already executed and never recovered. Output token parity (`generated_ids`) is unaffected because target verification remains lossless for any `k_steps >= 1`.

Separately, when `dynamic_gamma=True` and `gamma > max_gamma` (for example default `gamma=4` with `max_gamma=3`), validation also accepts the configuration; `StaticKVCache` over-allocates by `gamma - max_gamma` slots via `effective_max_gamma = max(gamma, max_gamma)` while `step_cap` caps drafting at `max_gamma`, making the `proposed >= gamma` branch unreachable.

### Trigger scenario

1. Initialize a target and draft `MiniLLM` (for example `TINY_TEST_CONFIG` on CPU FP32).
2. Call public API `speculative_generate(target_model, draft_model, prompt_ids, max_new_tokens, dynamic_gamma=True, min_gamma=5, max_gamma=8)` (leaving `gamma` at its default `4`), or explicitly pass `gamma=1, min_gamma=2, max_gamma=3` with `prompt_ids=[1, 2], max_new_tokens=3`.
3. Validation at `src/infer_engine/speculative.py:78-79` succeeds because `gamma >= 1`, `min_gamma >= 1`, and `max_gamma >= min_gamma`.
4. After prefill emits 1 token, the loop enters a drafting round with `remaining >= min_gamma` and `step_cap = min(max_gamma, remaining) >= min_gamma`.
5. At `step_idx = gamma - 1` (`proposed == gamma < min_gamma`), `_token_entropy(d_logits, temperature)` is `>= extend_threshold` (default `0.1`). Even though the `proposed >= min_gamma` guard on early stopping is False (and even if `entropy_stop_threshold` is raised to `100.0`), the next `if` statement (`proposed >= gamma and entropy >= extend_threshold`) triggers `break`.
6. Target verification runs immediately on only `gamma` draft tokens instead of at least `min_gamma`, permanently lowering `mean_draft_len` below `min_gamma` and increasing `target_forward_calls`.

### Root cause

In `labs/llm-system/engine/src/infer_engine/speculative.py#L78-L83` (instrumented checkout: `src/infer_engine/speculative.py:79-84`):

- Lines `78-79` check only `gamma < 1 or min_gamma < 1 or max_gamma < min_gamma` and fail to require `min_gamma <= gamma <= max_gamma` when `dynamic_gamma=True`.
- Lines `83` and `144` disagree on the upper bound when `gamma > max_gamma`: `effective_max_gamma = max(gamma, max_gamma)` sizes `StaticKVCache`, whereas `step_cap = min(max_gamma if dynamic_gamma else gamma, remaining)` caps drafting at `max_gamma`.
- Inside the drafting loop (`labs/llm-system/engine/src/infer_engine/speculative.py#L168-L174`):
  ```python
  if dynamic_gamma:
      proposed = step_idx + 1
      entropy = _token_entropy(d_logits, temperature)
      if proposed >= min_gamma and entropy > stop_threshold:
          break
      if proposed >= gamma and entropy >= extend_threshold:
          break
  ```
  Line `171` guards high-entropy early stop with `proposed >= min_gamma`, but line `173` checks only `proposed >= gamma and entropy >= extend_threshold` without requiring `proposed >= min_gamma`. Whenever `gamma < min_gamma`, line `173` fires at `proposed == gamma` before `min_gamma` is reached, bypassing both the `min_gamma` floor and line `171`'s guard.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 7/7 |

- **Test file**: `repro/test_bugMC-12_dynamic_gamma_bounds.py`
- **Method**: Level 0 (`Public API` only; no source modifications, no failpoints, no state injection). Measured trials: 1/1 on `(gamma=1, min_gamma=2, max_gamma=3)`, 1/1 on default `gamma=4` with `(min_gamma=5, max_gamma=8)`, and 5/5 across seeds `1..5` on `(gamma=1, min_gamma=4, max_gamma=6)` with `entropy_stop_threshold=100.0` (total 7/7; negative controls excluded from the table).
- **Exact command**:
  ```bash
  set -o pipefail && OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 timeout -k 10s 2m labs/llm-system/engine/.venv/bin/python repro/test_bugMC-12_dynamic_gamma_bounds.py < /dev/null 2>&1 | tee confirmation/MC-12/repro.log
  ```
- **Decisive verbatim output**:
  ```text
  Ran 4 tests in 1.829s

  OK
  [CASE 1 - CE exact] gamma=1 min_gamma=2 max_gamma=3 max_new=3 -> mean_draft_len=1.00 total_draft=1 target_calls=2 parity=True
  [CASE 2 - default gamma=4] min_gamma=5 max_gamma=8 max_new=31 -> mean_draft_len=4.00 target_calls=7 mean_toks_per_target=4.43 parity=True
  [CASE 2 - control gamma=5] min_gamma=5 max_gamma=8 max_new=31 -> mean_draft_len=5.00 target_calls=6 mean_toks_per_target=5.17 parity=True
  [CASE 3 - seed=1] bug(gamma=1): mean_draft_len=1.00 target_calls=11 mean_tok/step=1.91 | ctrl(gamma=4): mean_draft_len=4.00 target_calls=5 mean_tok/step=4.20
  [CASE 3 - seed=2] bug(gamma=1): mean_draft_len=1.00 target_calls=11 mean_tok/step=1.91 | ctrl(gamma=4): mean_draft_len=4.00 target_calls=5 mean_tok/step=4.20
  [CASE 3 - seed=3] bug(gamma=1): mean_draft_len=1.00 target_calls=11 mean_tok/step=1.91 | ctrl(gamma=4): mean_draft_len=4.00 target_calls=5 mean_tok/step=4.20
  [CASE 3 - seed=4] bug(gamma=1): mean_draft_len=1.00 target_calls=11 mean_tok/step=1.91 | ctrl(gamma=4): mean_draft_len=4.00 target_calls=5 mean_tok/step=4.20
  [CASE 3 - seed=5] bug(gamma=1): mean_draft_len=1.00 target_calls=11 mean_tok/step=1.91 | ctrl(gamma=4): mean_draft_len=4.00 target_calls=5 mean_tok/step=4.20
  [CASE 3 - SUMMARY] Public API reproduced=5/5
  [CASE 4 - gamma=6 > max_gamma=3] accepted without ValueError: mean_draft_len=3.00 target_calls=4
  ```
- **Observed vs. expected**:
  - Case 1 (`gamma=1, min_gamma=2, max_gamma=3, max_new=3`): observed `total_draft=1`, `mean_draft_len=1.00 < min_gamma (2)`; expected either `ValueError` on invalid `gamma < min_gamma` or drafting `2` tokens (`mean_draft_len=2.00`).
  - Case 2 (default `gamma=4, min_gamma=5, max_gamma=8, max_new=31`): observed `mean_draft_len=4.00 < min_gamma (5)` and `target_calls=7` (`mean_toks_per_target=4.43`); expected `mean_draft_len=5.00` and `target_calls=6` (`mean_toks_per_target=5.17`).
  - Case 3 (`gamma=1, min_gamma=4, max_gamma=6, max_new=21`, `entropy_stop_threshold=100.0`): observed `mean_draft_len=1.00`, `target_calls=11` (`mean_tok/step=1.91`) across all 5 seeds; expected `mean_draft_len=4.00`, `target_calls=5` (`mean_tok/step=4.20`).
  - Case 4 (`gamma=6 > max_gamma=3`): accepted without `ValueError`; drafting caps at `max_gamma=3` while `effective_max_gamma` allocates for `6`.
- **Controls**:
  - In Case 2 (`gamma=5`) and Case 3 (`gamma=4`), placing `gamma` inside `[min_gamma, max_gamma]` restores `mean_draft_len == min_gamma` (`5.00` and `4.00`) and lowers `target_calls` to `6` and `5`, respectively.
  - Re-running the same script against the uninstrumented upstream source (`INFER_ENGINE_SRC=labs/llm-system/engine/src`) produced identical results (`4 tests OK`, `reproduced=5/5`).

### Suggested fix

Validate or clamp `gamma` relative to `[min_gamma, max_gamma]` when `dynamic_gamma=True`, align `effective_max_gamma` with `step_cap`, and guard the non-extend break with `proposed >= min_gamma`:

1. At `src/infer_engine/speculative.py:78-83`, either reject out-of-range configurations when `dynamic_gamma=True`:
   ```python
   if dynamic_gamma and not (min_gamma <= gamma <= max_gamma):
       raise ValueError("When dynamic_gamma=True, gamma must satisfy min_gamma <= gamma <= max_gamma")
   ```
   or, if callers are expected to omit `gamma` while tuning `[min_gamma, max_gamma]`, clamp `base_gamma = min(max(gamma, min_gamma), max_gamma)` and set `effective_max_gamma = max_gamma if dynamic_gamma else gamma`.
2. At `src/infer_engine/speculative.py:173-174`, guard the break defensively with `proposed >= max(min_gamma, base_gamma)`:
   ```python
   if proposed >= max(min_gamma, base_gamma) and entropy >= extend_threshold:
       break
   ```

Not tested in-tree because the shared checkout is read-only.

## Bug 13: Missing `seq_id` Uniqueness Check in `add_request` / `add_group_request` Causes Active KV Collision and Block Leaks

**Conditions** · Occurs only when callers reuse an active sequence identifier or submit overlapping group identifier ranges

**Location**: `src/infer_engine/scheduler.py:171-247`

### Impact

Callers using `ContinuousBatchingEngine.add_request` or `add_group_request` can enqueue concurrent active requests that share a `seq_id` (or overlap a pending group's `[base_seq_id, base_seq_id + n)` range). Instead of being rejected at submission time, colliding requests silently alias the same `BlockManager.page_tables[seq_id]` and `seq_lens[seq_id]` entries, causing permanent and unrecoverable failures:

- **Silent wrong outputs (corrupted KV attention)**: In normal execution without prefix caching, both requests append KV tokens into the same page table; the second request attends over the first request's KV cache from its first step, and both requests attend over concatenated cross-request KV on subsequent decode steps, returning silently corrupted `generated_ids`.
- **Permanent physical KV block leaks**: Under `preemption_mode="swap"`, swapping a preempted sequence back in via `swap_in_sequence` overwrites `page_tables[seq_id]` without releasing the colliding running sequence's blocks, leaving physical blocks with `refcount == 1` and no owner even after `run_until_complete()` finishes. In `add_group_request`, a collision on a later sibling (`idx >= 1`) raises `ValueError` mid-fork after earlier siblings have already incremented refcounts and populated `page_tables[child_id]`, orphaning those forked children outside all queues, permanently leaking their blocks, and leaving the leader wedged (`assert remaining > 0` on subsequent `step()` calls).
- **Mid-step scheduler crashes**: With `RadixPrefixCache` enabled, admitting a second colliding request hits `AssertionError` in `attach_prefix_blocks`, and two colliding requests finishing in the same step crash with `KeyError` when the first frees `page_tables[seq_id]` before the second inserts its prefix blocks.
- **Conditional consequence (untested path)**: If token-budget limits schedule only one of two colliding running requests in a step, Phase 5's `scheduled_ids = {req.seq_id for req, _, _ in scheduled}` check silently drops the unscheduled colliding request from `self.running`.

### Trigger scenario

All triggers use only public APIs on `ContinuousBatchingEngine` with standard `MiniLLM` + `PagedKVCache` configuration:

1. **Silent KV corruption (`add_request` duplicate `seq_id`)**:
   1. Create `ContinuousBatchingEngine(model, paged_kv, max_num_batched_tokens=64, max_running_seqs=8)`.
   2. Enqueue `SequenceRequest(seq_id=0, prompt_ids=prompt_a, max_new_tokens=4)` and `SequenceRequest(seq_id=0, prompt_ids=prompt_b, max_new_tokens=4)` via `add_request`.
   3. Call `engine.run_until_complete()`. Both requests complete without error but emit wrong tokens compared to `greedy_generate_no_cache`.
2. **Prefix-cache `AssertionError`**:
   1. Enable `RadixPrefixCache(kv.manager, eviction_policy="lru")` and warm the cache with a prompt sharing prefix `[1, 5, 9, 13]`.
   2. Enqueue two requests with `seq_id=1` that both match that cached prefix, then call `engine.step()`.
3. **Permanent physical block leak via `swap_in_sequence`**:
   1. Create `PagedKVCache(..., num_blocks=5, block_size=4)` and `ContinuousBatchingEngine(..., max_running_seqs=2, preemption_mode="swap")`.
   2. Enqueue `req_hold(seq_id=10, len=12, max_new=2)`, `req_a(seq_id=0, len=8, max_new=3)`, and `req_b(seq_id=0, len=4, max_new=5)`.
   3. Call `engine.run_until_complete()`. On step 2, `req_hold` preempts `req_a` to `self.swapped` and `req_b` is admitted under `page_tables[0]`. On step 3, `req_a` swaps back in and overwrites `page_tables[0]`, permanently leaking `req_b`'s block.
4. **Partial group fork `ValueError` + orphaned children & leaked blocks**:
   1. Call `engine.add_group_request(prompt_ids=prompt_a, n=3, max_new_tokens=4, temperature=0.0, base_seq_id=0)` (assigns leader `0`, children `1, 2`).
   2. Either call `engine.add_request(SequenceRequest(seq_id=2, prompt_ids=prompt_b, max_new_tokens=4))` or `engine.add_group_request(prompt_ids=prompt_b, n=3, max_new_tokens=4, temperature=0.0, base_seq_id=2)`.
   3. Call `engine.step()`. Leader `0` forks child `1` into `page_tables[1]`, then crashes on `fork_sequence(0, 2)`.
5. **Same-step finish `KeyError`**:
   1. Enable `RadixPrefixCache(kv.manager)` and enqueue two requests with `seq_id=0` and `max_new_tokens=1`.
   2. Call `engine.step()`. The first finishes and deletes `page_tables[0]`; the second crashes in the same loop reading `page_tables[0]`.

### Root cause

In `src/infer_engine/scheduler.py` (uninstrumented `HEAD` lines `171-247`; instrumented checkout lines `176-284`):

- `_validate_request` (`scheduler.py:171-183`) validates prompt length, output budget, sampling/confidence parameters, context length, and total KV pool capacity, but never checks whether `req.seq_id` is already in use across active queues (`self.waiting`, waiting leaders' `group_children`, `self.running`, `self.swapped`) or `self.manager.page_tables`.
- `add_request` (`scheduler.py:185-189`) updates `self._next_seq_id = max(self._next_seq_id, req.seq_id + 1)` — which only protects *subsequent* `add_group_request(..., base_seq_id=None)` calls — and unconditionally appends `req` to `self.waiting`.
- `add_group_request` (`scheduler.py:191-247`) accepts an explicit `base_seq_id` and generates `start_id + idx` for `idx in range(n)` without checking whether any generated ID collides with active requests, pending `group_children`, or `page_tables`.

Downstream, `BlockManager` and `ContinuousBatchingEngine.step` rely on active `seq_id` uniqueness without unified protection:

- `step()` Phase 4 (`scheduler.py:561` → `paged_kv.py:132-167`) calls `allocate_slots_with_cow(req.seq_id, len(new_tokens))`, which appends into any existing `page_tables[seq_id]` and extends `seq_lens[seq_id]`; `DecoderLayer.forward_paged` (`model.py:512-513`) then gathers the combined KV for both colliding requests.
- `step()` Phase 3 (`scheduler.py:531` → `paged_kv.py:113`) calls `attach_prefix_blocks`, which fails with `assert seq_id not in self.page_tables`.
- `step()` Phase 2 (`scheduler.py:505` → `paged_kv.py:349`) calls `swap_in_sequence`, which unconditionally assigns `self.manager.page_tables[seq_id] = new_blocks`, overwriting and leaking any active blocks held under that `seq_id`.
- `step()` Phase 5 (`scheduler.py:625-647` → `paged_kv.py:124-125`) clears `req.group_children = []` and forks siblings sequentially; when a colliding sibling raises `ValueError: Destination sequence <id> already exists` in `fork_sequence`, earlier siblings already reside in `page_tables` while `self.running = still_running` (`scheduler.py:668`) is never reached, permanently orphaning them and leaking their blocks.
- `step()` Phase 5 (`scheduler.py:619-622, 432`) frees `page_tables[seq_id]` when the first colliding request finishes, causing `KeyError` when the second colliding request accesses `self.manager.page_tables[req.seq_id]` in the same step.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugCR-D-10_seq_id_collision.py`
- **Method**: Level 0 (`Public API`), no source modification, no timing hooks, no state injection.
- **Exact command**:
```bash
timeout -k 10s 60s env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 \
  PYTHONPATH=confirmation/shared-worktree/src \
  labs/llm-system/engine/.venv/bin/python \
  repro/test_bugCR-D-10_seq_id_collision.py < /dev/null
```
- **Decisive verbatim output** (line numbers in tracebacks reflect the instrumented `shared-worktree` checkout; full log at Bug 13.log (`repro/CR-D-10.log`)):
```text
test_00_control_unique_seq_ids (__main__.TestSeqIdCollisionCR_D_10.test_00_control_unique_seq_ids)
Control: distinct seq_ids produce exact greedy parity and conserve all blocks. ... ok
test_01_duplicate_add_request_kv_corruption (__main__.TestSeqIdCollisionCR_D_10.test_01_duplicate_add_request_kv_corruption) ... FAIL
test_02_duplicate_add_request_prefix_cache_assertion_error (__main__.TestSeqIdCollisionCR_D_10.test_02_duplicate_add_request_prefix_cache_assertion_error) ... FAIL
test_03_duplicate_add_request_swap_in_block_leak (__main__.TestSeqIdCollisionCR_D_10.test_03_duplicate_add_request_swap_in_block_leak) ... FAIL
test_04_group_request_child_collision_partial_fork_leak (__main__.TestSeqIdCollisionCR_D_10.test_04_group_request_child_collision_partial_fork_leak) ... FAIL
test_05_duplicate_add_request_same_step_finish_keyerror (__main__.TestSeqIdCollisionCR_D_10.test_05_duplicate_add_request_same_step_finish_keyerror) ... ERROR
test_06_overlapping_base_seq_id_between_two_groups_leak (__main__.TestSeqIdCollisionCR_D_10.test_06_overlapping_base_seq_id_between_two_groups_leak) ... FAIL

[S1] req_a.generated_ids=[197, 205, 164, 164] vs ref_a=[197, 221, 47, 248]
[S1] req_b.generated_ids=[174, 155, 164, 164] vs ref_b=[193, 224, 54, 133]

  File ".../scheduler.py", line 727, in step
    self.manager.attach_prefix_blocks(req.seq_id, matched_blocks, matched_len)
  File ".../paged_kv.py", line 117, in attach_prefix_blocks
    assert seq_id not in self.page_tables
AssertionError

AssertionError: 4 != 5 : Permanent physical block leak after swap_in_sequence overwrite: 1 blocks leaked
[S3] total_preemptions=1, num_free_blocks=4/5, leaked_blocks=1, refcounts=[0, 0, 0, 1, 0], page_tables={}

[S4] step() raised: ValueError: Destination sequence 2 already exists
[S4] after crash: page_tables={0: [0, 1], 2: [2, 3], 1: [0, 1]}, orphaned_page_table_seq_ids=[1], running=[0, 2], refcounts_nonzero=[(0, 2), (1, 2), (2, 1), (3, 1)]

  File ".../scheduler.py", line 914, in step
    req.prompt_ids, self.manager.page_tables[req.seq_id]
KeyError: 0

[S6] overlapping groups caught=ValueError: Destination sequence 2 already exists, page_tables={0: [0, 1], 2: [2, 3], 1: [0, 1]}, orphaned_page_table_seq_ids=[1], running=[0, 2]
```
- **Observed vs expected**: Duplicate active `seq_id`s are accepted silently and produce corrupted outputs (`[197, 205, 164, 164]` / `[174, 155, 164, 164]` vs ground truth `[197, 221, 47, 248]` / `[193, 224, 54, 133]`), permanent physical block leaks (`num_free_blocks=4/5` with `page_tables={}` after `run_until_complete()`), orphaned forked page-table entries (`seq_id=1`), and internal `AssertionError` / `ValueError` / `KeyError` crashes inside `step()`. Expected behavior: `add_request` and `add_group_request` reject any `seq_id` already active in the engine with `ValueError` before enqueuing or mutating `_next_seq_id` / `_next_group_id`.
- **Control**: `test_00_control_unique_seq_ids` runs the identical model, prompts, and engine configuration with distinct `seq_id`s (`0` and `1`) and passes 100% greedy parity with `num_free_blocks == num_blocks` and `check_invariants()` passing.
- **Batch verification**: Executed 5 consecutive trials (`TRIGGERED=5/5`).

### Suggested fix

Add an active-ID helper on `ContinuousBatchingEngine` (e.g., `_active_seq_ids()` collecting `seq_id`s from `self.waiting` including each waiting request's `group_children`, `self.running`, `self.swapped`, and `self.manager.page_tables.keys()`), and validate uniqueness in `_validate_request` (or before enqueueing in `add_request` and `add_group_request`) before mutating `self._next_seq_id`, `self._next_group_id`, or `self.waiting`:

- In `add_request`: raise `ValueError(f"Sequence {req.seq_id} is already active")` if `req.seq_id` is in `_active_seq_ids()` (and reject non-empty `req.group_children` duplicates if any).
- In `add_group_request`: validate all candidate IDs `[start_id + idx for idx in range(n)]` against `_active_seq_ids()` and `_validate_request` before advancing `self._next_seq_id` / `self._next_group_id` or appending the leader to `self.waiting`.
- As defense-in-depth in `PagedKVCache.swap_in_sequence` (`paged_kv.py:339-350`), assert or raise `ValueError` if `seq_id in self.manager.page_tables` before allocating blocks so an overwritten mapping can never silently leak physical blocks.

This fix was **not applied or tested** because confirmation runs on the read-only shared worktree.

## Bug 14: Negative `num_new_tokens` Silently Shrinks `BlockManager.seq_lens` Without Freeing Blocks

**Conditions** · Affects direct memory-cache callers only; the continuous batching scheduler always passes non-negative token counts

**Location**: `src/infer_engine/paged_kv.py:149-166`, `src/infer_engine/paged_kv.py:179-194` (working tree with trace hooks: `170-196`, `211-226`)

### Impact

Direct public callers of `PagedKVCache.allocate_slots_with_cow`, `BlockManager.allocate_slots_with_cow`, or `BlockManager.allocate_slots` that pass a negative `num_new_tokens` receive an empty slot list with no exception, while `BlockManager.seq_lens[seq_id]` is permanently decremented (potentially below zero) without releasing any physical blocks in `page_tables[seq_id]`. `BlockManager.check_invariants()` still passes and does not detect the corruption.

Observed downstream harm on affected sequences until `free_sequence` is called:
- **Capacity-check contradiction and unexpected `MemoryError`**: `BlockManager.blocks_needed_for_append` and `can_append` return `0` / `True` for both the negative call and a subsequent 1-token append on a forked sequence (because `blocks_needed_for_append` checks `refcounts[table[-1]]` on the orphaned tail block instead of the shared earlier block), yet `PagedKVCache.allocate_slots_with_cow(seq_id, 1)` raises `MemoryError: KV cache out of physical blocks.`
- **Silent KV overwrite and wrong model predictions**: A subsequent 1-token append maps into an already-occupied slot in an earlier block (leaving the old tail block orphaned), causing `MiniLLM.forward_paged` (via `PagedKVCache.gather_sequence_kv`) to produce incorrect next-token logits (`173` instead of reference `197`).
- **Negative `seq_lens` corruption and `IndexError`**: When `seq_lens[seq_id]` becomes negative (e.g., `-1` or `-9`), `PagedKVCache.gather_sequence_kv` evaluates Python negative slicing `k[:, :, :seq_len, :]` (`[:-1]`) and returns 7 tokens including uninitialized tail slots; `PagedKVCache.build_decode_block_tables` emits negative `context_lens` (`[-1]`); `BlockManager.internal_fragmentation_ratio()` exceeds `1.0` (`1.125`); and subsequent `allocate_slots*` calls either silently index `page_tables[seq_id][-1]` via negative indexing or crash with `IndexError: list index out of range`.

Scope note: Callers going exclusively through `ContinuousBatchingEngine` are currently unaffected because its sole internal call site (`src/infer_engine/scheduler.py:561`, working tree `817`) passes `len(new_tokens)`, which is always non-negative. `BlockManager.allocate_slots` has no internal callers in `ContinuousBatchingEngine` and is only exposed for direct callers.

### Trigger scenario

Configuration: Any `PagedKVCache` or `BlockManager` instance (e.g., `block_size=4`, `num_blocks=3` or `8`, CPU FP32).

1. Allocate 5 tokens for sequence `0` via `kv.allocate_slots_with_cow(0, 5)` (or `bm.allocate_slots(0, 5)`). This allocates 2 physical blocks: `page_tables[0] == [0, 1]`, `seq_lens[0] == 5`.
2. (For the `can_append`/`MemoryError` contradiction) Fork `kv.fork_sequence(0, 1)` and append 1 token to sequence `1` via `kv.allocate_slots_with_cow(1, 1)` so block `0` has `refcount == 2`, block `1` has `refcount == 1`, block `2` is owned by sequence `1`, and `num_free_blocks == 0`.
3. Query `bm.blocks_needed_for_append(0, -3)` and `bm.can_append(0, -3)` — both succeed and return `0` / `True`.
4. Call `kv.allocate_slots_with_cow(0, -3)` (or `bm.allocate_slots(0, -3)`): returns `[]` without error, shrinks `seq_lens[0]` from `5` to `2`, and leaves `page_tables[0] == [0, 1]` unchanged.
5. Call any downstream consumer or subsequent allocation:
   - `kv.allocate_slots_with_cow(0, 1)` raises `MemoryError` despite `can_append(0, 1) == True` (with `num_free_blocks == 0`), or overwrites slot `(0, 2)` and corrupts `MiniLLM.forward_paged` logits (with spare blocks).
   - Passing `-6` (or `-9`) drives `seq_lens[0]` negative (`-1` or `-9`), corrupting `gather_sequence_kv`, `build_decode_block_tables`, `internal_fragmentation_ratio`, and causing negative list indexing or `IndexError` on the next `allocate_slots*` call.

### Root cause

In `src/infer_engine/paged_kv.py`, `BlockManager.blocks_needed_for_append` (`HEAD:90-106`, working tree `94-110`) explicitly returns `0` when `num_new_tokens <= 0`, causing `can_append` (`HEAD:108-109`, working tree `112-113`) to return `True`. However, neither `BlockManager.allocate_slots_with_cow` (`HEAD:132-167`, working tree `144-199`), `BlockManager.allocate_slots` (`HEAD:169-195`, working tree `201-227`), nor `PagedKVCache.allocate_slots_with_cow` (`HEAD:271-278`, working tree `310-325`) validates `num_new_tokens >= 0`.

When `num_new_tokens < 0`:
- `for i in range(num_new_tokens):` (`HEAD:149` and `HEAD:179`; working tree `170` and `211`) executes zero iterations, so no blocks are allocated or freed and `slots` remains `[]`.
- Unconditionally after the loop, `self.seq_lens[seq_id] = cur_len + num_new_tokens` (`HEAD:166` and `HEAD:194`; working tree `196` and `226`) subtracts `abs(num_new_tokens)` from `self.seq_lens[seq_id]`, breaking the invariant `len(page_tables[seq_id]) == ceil(seq_lens[seq_id] / block_size)` and allowing negative `seq_lens[seq_id]`.
- `BlockManager.check_invariants()` (`HEAD:50-65`, working tree `54-69`) only verifies `free_blocks` and `refcounts`, never checking `seq_lens` consistency against `page_tables`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 4/4 |

- **Test file**: `repro/test_bugCR-D-11_negative_num_new_tokens.py` (4 defect cases `test_01`–`test_04` reproduced out of 4; `test_05` is a separate control)
- **Method**: Level 0 (`Public API`), no source modification
- **Command**:
  ```bash
  timeout -k 10s 2m labs/llm-system/engine/.venv/bin/python -u repro/test_bugCR-D-11_negative_num_new_tokens.py < /dev/null 2>&1 | tee confirmation/CR-D-11/repro.log
  ```
- **Decisive verbatim output**:
  ```text
  [case1] after allocate_slots_with_cow(0, -3): returned=[], seq_lens[0]=2, page_tables[0]=[0, 1], free=0
  [case1] subsequent blocks_needed_for_append(0, 1)=0, can_append(0, 1)=True
  [case1] allocate_slots_with_cow(0, 1) raised MemoryError: KV cache out of physical blocks.
  [case2] decode_slots after -3 shrink: [(0, 2)] (expected (1, 1)), seq_lens[0]=3, page_tables[0]=[0, 1]
  [case2] forward_paged pred=173 vs ground_truth ref=197
  [case3] gather_sequence_kv shape with seq_lens=-1: (1, 2, 7, 32) (expected error or 5)
  [case3] build_decode_block_tables context_lens: [-1]
  [case3] internal_fragmentation_ratio with seq_lens=-1: 1.125
  [case3] allocate_slots_with_cow(0, 1) from seq_lens=-1 returned: [(1, 3)], seq_lens=0
  [case3] allocate_slots_with_cow(0, 1) from seq_lens=-9 raised IndexError: list index out of range
  [case4] allocate_slots(0, -3): returned=[], seq_lens[0]=2, page_tables[0]=[0, 1]
  [case4] subsequent allocate_slots(0, 1): [(0, 2)], seq_lens[0]=3
  [case4] allocate_slots(0, 1) from seq_lens=-9 raised IndexError: list index out of range
  ```
- **Observed vs expected**: Calling `allocate_slots_with_cow(seq_id, num_new_tokens)` or `allocate_slots(seq_id, num_new_tokens)` with `num_new_tokens < 0` should immediately raise `ValueError("num_new_tokens must be non-negative")` without mutating `seq_lens` or `page_tables`. Instead, it silently shrinks `seq_lens` (even to negative values), leaves blocks orphaned, and breaks `can_append`, `gather_sequence_kv`, `build_decode_block_tables`, `internal_fragmentation_ratio`, `MiniLLM.forward_paged`, and subsequent allocations.
- **Control** (`test_05_scheduler_caller_guard_and_zero_control`): Passing `num_new_tokens == 0` to both `kv.allocate_slots_with_cow(0, 0)` and `bm.allocate_slots(0, 0)` returns `[]` while preserving `seq_lens[0] == 5` and `gather_sequence_kv` shape `(1, 2, 5, 32)`. `ContinuousBatchingEngine.add_request` rejects empty prompts and `max_new_tokens <= 0` with `ValueError`.

### Suggested fix

Validate `num_new_tokens >= 0` at entry to `BlockManager.allocate_slots_with_cow`, `BlockManager.allocate_slots`, and `BlockManager.blocks_needed_for_append` (consistent with `BlockManager.__init__` and `BlockManager.fork_sequence` raising `ValueError` on invalid arguments):

```python
if num_new_tokens < 0:
    raise ValueError(f"num_new_tokens must be non-negative, got {num_new_tokens}")
```

Optionally also assert in `BlockManager.check_invariants()` that for every `seq_id, table` in `self.page_tables.items()`, `seq_len = self.seq_lens[seq_id]` satisfies `seq_len >= 0` and `len(table) == (seq_len + self.block_size - 1) // self.block_size`.

Status of fix: **Not tested** (shared source worktree is read-only).

## Bug 15: Failed Phase 3 Admission Repeatedly Mutates `RadixPrefixCache` Hit Counters and Distorts LFU Eviction

**Conditions** · Requires prefix caching with stalled waiting requests; output tokens remain unaffected

**Location**: `src/infer_engine/scheduler.py:523-535`, `src/infer_engine/prefix_cache.py:50-75`

### Impact

When a waiting request cannot be admitted during Phase 3 of `ContinuousBatchingEngine.step()` due to insufficient free KV blocks, every failed admission step permanently mutates `RadixPrefixCache` metadata (`RadixNode.hit_count`, `RadixNode.last_access_step`, `total_lookup_blocks`, and `total_hit_blocks`).

Observed live consequences for real callers:
- **Wrong LFU eviction victim and cache misses on hot prefixes**: Under `eviction_policy="lfu"`, a cold prefix referenced by a single stalled waiting request accumulates phantom `hit_count` increments on every failed step until it outranks a genuinely hot prefix. On the next eviction, `RadixPrefixCache.evict()` evicts the hot prefix instead of the cold prefix, causing subsequent real requests sharing the hot prefix to suffer a full prefix cache miss (`req.prefix_hit_tokens == 0` instead of `16`) and recompute all prompt tokens (`17` prefill tokens instead of `1`).
- **Wrong LRU eviction victim before waiter admission**: Under `eviction_policy="lru"` with `scheduling_policy="sjf"`, failed admission attempts refresh the cold prefix's `last_access_step` past a more recently used prefix while the waiter has never been admitted, causing an arriving shorter request to evict the fresher prefix.
- **Permanently skewed public cache telemetry**: `RadixPrefixCache.total_lookup_blocks`, `total_hit_blocks`, and `hit_rate` are permanently distorted (artificially inflated from `0.7143` to `0.9091` for a stalled cache-hitting waiter, or depressed from `0.5000` to `0.0833` for a stalled cache-missing waiter).

The corrupted counters and evicted state do not self-heal; no downstream mechanism resets, decays, or reconciles them.

### Trigger scenario

Configuration: `PagedKVCache(num_blocks=3, block_size=16)`, `RadixPrefixCache(kv.manager, eviction_policy="lfu")`, `ContinuousBatchingEngine(model, kv, max_num_batched_tokens=64, max_running_seqs=4, prefix_cache=pc)` (CPU FP32 `MiniLLM(TINY_TEST_CONFIG)`).

1. Complete 4 requests sharing 16-token hot prefix `H` (`H.hit_count` reaches `7`), then 1 request with 16-token cold prefix `C` (`C.hit_count == 1`). Two blocks are cached (`H`, `C`), leaving 1 free block.
2. Enqueue `R` (prompt `H + [70]`, `max_new_tokens=15`) and `W` (prompt `C + [71]`, `max_new_tokens=1`), then call `engine.run_until_complete()`.
3. On step 1, `R` is admitted, pins `H` (`rc=2`), and reserves the 1 free block. Phase 3 then inspects `W` (`len(running) < max_running_seqs` and `token_budget > 0`), calls `prefix_cache.match_prefix(W.all_tokens)` (incrementing `C.hit_count` and lookup/hit counters), pins `C`, fails `_ensure_free_blocks`, rolls back only `BlockManager` refcounts via `free_sequence(W.seq_id)`, and leaves `W` waiting.
4. Across all 15 decode steps while `R` holds the remaining block (`num_free_blocks == 0`), Phase 3 retries `W` on every step, inflating `C.hit_count` by `+15` (final `C.hit_count == 18` after `W` eventually runs, versus `H.hit_count == 9` across 5 real requests).
5. Enqueue an unrelated request `N` needing 2 blocks (forcing 1 eviction). `RadixPrefixCache.evict(1)` evicts `H` (`hit_count=9`) and retains `C` (`hit_count=18`).
6. Enqueue a real follow-up request `Q` sharing hot prefix `H`: `Q` observes `prefix_hit_tokens == 0` and recomputes all 17 prompt tokens.

### Root cause

In `ContinuousBatchingEngine.step()` Phase 3 (`src/infer_engine/scheduler.py:523-535` in commit `f050d38`; `719-765` in `shared-worktree`), the scheduler calls `self.prefix_cache.match_prefix(all_toks)` before verifying via `_ensure_free_blocks(reserved_blocks + needed_blocks)` that the waiting request can actually be admitted:

- `RadixPrefixCache.match_prefix()` (`src/infer_engine/prefix_cache.py:50-75` in `f050d38`; `52-77` in `shared-worktree`) unconditionally mutates `self._step`, `self.total_lookup_blocks`, `self.total_hit_blocks`, and every matched node's `child.last_access_step` and `child.hit_count`.
- When `_ensure_free_blocks()` returns `False`, Phase 3 rolls back only physical block refcounts (`self.manager.free_sequence(req.seq_id)` at `src/infer_engine/scheduler.py:534`) and breaks out of the loop, leaving `req` at the head of `self.waiting` with `req.num_computed_tokens == 0`.
- None of the `RadixPrefixCache` node counters or lookup/hit totals are deferred until admission commit or rolled back on admission failure, so `RadixPrefixCache.evict()` (`src/infer_engine/prefix_cache.py:127-146`, victim selection at lines `134-138`) and `RadixPrefixCache.hit_rate` (`src/infer_engine/prefix_cache.py:153-157`) consume the phantom mutations directly.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- Test file: `repro/test_bugCR-D-14_failed_admit_lfu_eviction.py`
- Source modification: None (ran against unmodified runtime logic in read-only `shared-worktree` with `tla_trace` inactive).
- Exact command:
```bash
timeout -k 10s 120s env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 labs/llm-system/engine/.venv/bin/python repro/test_bugCR-D-14_failed_admit_lfu_eviction.py < /dev/null 2>&1 | tee confirmation/CR-D-14/repro.log; exit ${PIPESTATUS[0]}
```

Decisive verbatim output (full log at `confirmation/CR-D-14/repro.log`):
```text
Ran 3 tests in 0.944s

OK

=== CR-D-14 Cache-Miss Waiter Telemetry Distortion ===
While miss-waiter M has never been admitted: total_lookup_blocks=24, total_hit_blocks=2, hit_rate=0.0833 (expected lookups=4, hits=2, hit_rate=0.5000)

=== CR-D-14 LFU Reproduction (Level 0 Public API) ===
[BUGGY  (concurrent W)] before R+W: H.hit_count=7, C.hit_count=1
[BUGGY  (concurrent W)] after  R+W: H.hit_count=9 (5 real reqs), C.hit_count=18 (2 real reqs), lookups=22, hits=20, hit_rate=0.9091
[BUGGY  (concurrent W)] after eviction by N: hot_survived=False, cold_survived=True -> Q.prefix_hit_tokens=0, Q_prefill_tokens=17
[CONTROL (serial R,W) ] after  R+W: H.hit_count=9 (5 real reqs), C.hit_count=3 (2 real reqs), lookups=7, hits=5, hit_rate=0.7143
[CONTROL (serial R,W) ] after eviction by N: hot_survived=True, cold_survived=False -> Q.prefix_hit_tokens=16, Q_prefill_tokens=1

=== CR-D-14 LRU + SJF Reproduction (Waiter Never Admitted Yet) ===
After R finishes (W still waiting, never admitted): H.last_access_step=7, C.last_access_step=11
After N triggers LRU eviction: hot_survived=False, cold_survived=True
```

Observed vs expected:
- **Observed (concurrent waiter)**: After 15 failed Phase 3 admissions, `C.hit_count` reaches `18` (vs `H.hit_count == 9`), `hit_rate` inflates to `0.9091`, LFU evicts `H` (`hot_survived=False, cold_survived=True`), and follow-up request `Q` gets `prefix_hit_tokens=0` and recomputes `17` prefill tokens. Under `lru` + `sjf`, `C.last_access_step` is refreshed to `11` (`> H`'s `7`) before `W` is ever admitted, evicting `H`. Under a stalled cache-miss waiter `M`, `hit_rate` drops from `0.5000` to `0.0833`.
- **Control (serial `R` then `W`, 0 failed admissions)**: `H.hit_count == 9`, `C.hit_count == 3`, `hit_rate == 0.7143`, LFU retains `H` (`hot_survived=True, cold_survived=False`), and `Q` gets `prefix_hit_tokens=16` with only `1` prefill token.

### Suggested fix

Separate read-only prefix probing from counter commit (not yet tested; `shared-worktree` is read-only):
1. Add a `record_stats: bool = True` parameter (or a dedicated read-only `peek_prefix(token_ids)` + `commit_prefix_hit(token_ids, matched_len)` pair) on `RadixPrefixCache.match_prefix()`.
2. In `ContinuousBatchingEngine.step()` Phase 3 (`src/infer_engine/scheduler.py:523-540`), probe with `record_stats=False` before `_ensure_free_blocks()`, and commit `hit_count`, `last_access_step`, `total_lookup_blocks`, and `total_hit_blocks` only after admission succeeds (after `_ensure_free_blocks()` returns `True` and the request is popped from `self.waiting`).

## Bug 16: `BlockManager` Safety Guards Use `assert` (Stripped Under `python -O`) and `check_invariants()` Misses Orphaned Blocks and `seq_lens` Desync

**Conditions** · Guard stripping requires optimized Python execution without assertions; missed invariant checks occur even under normal execution

**Location**: `src/infer_engine/paged_kv.py:50-65, 72, 78, 83, 113-114`

### Impact

1. **Silent KV corruption, wrong generated tokens, and permanent block leaks under `python -O`**:
   - When running `ContinuousBatchingEngine` with `RadixPrefixCache` under `python -O`, admitting a request whose `seq_id` is already active silently overwrites `page_tables[seq_id]` and `seq_lens[seq_id]` instead of failing fast. Both the active and newly admitted requests return corrupted `generated_ids` that diverge from greedy reference outputs (`[145, 25, 76, 70, 70, 70]` and `[12, 84, 91, 54, 221, 127]` vs reference `[145, 2, 94, 70, 70, 70]`), and physical blocks are permanently leaked (`13/16` free after all sequences finish and `prefix_cache.clear()`, with `[0, 1, 2]` stuck at refcounts `[2, 2, 1]`, permanently pinning the prefix-cache entry).
   - On the direct `BlockManager` / `PagedKVCache` public API under `python -O`:
     - Double-free via `dec_ref(bid)` drives `refcounts[bid]` negative (`-1`) instead of raising.
     - Calling `inc_ref(bid)` on a free block followed by `dec_ref(bid)` inserts `bid` into `free_blocks` twice; two subsequent independent sequences (`seq 0` and `seq 1`) then receive the exact same physical block ID with `rc == 1`, and writing `seq 1`'s KV silently overwrites `seq 0`'s KV (`gather_sequence_kv(0, 0)` reads `9.0 / 8.0` instead of `1.0 / 2.0`).
     - Calling `attach_prefix_blocks` with a misaligned `prefix_len` (`10` tokens on 1 block of size `4`) silently succeeds, causing `gather_sequence_kv` to truncate to `4` tokens and a subsequent `allocate_slots_with_cow` to crash with `IndexError: list index out of range`.
   - Under `python -O`, `BlockManager.check_invariants()` itself becomes a silent no-op because every check inside it is an `assert`.
2. **Silent false-pass of `BlockManager.check_invariants()` even under normal `python` (without `-O`)**:
   - Even with `__debug__ == True`, `check_invariants()` returns `None` (passes) when physical blocks are permanently orphaned (`refcounts[0] == 1`, `page_tables == {}`, `seq_lens == {}`, no prefix cache) or when `seq_lens` is desynchronized from `page_tables` (`len(page_tables[0]) == 2` while `seq_lens[0] == 0`, causing `blocks_needed_for_append(0, 4)` to report `0` and `internal_fragmentation_ratio()` to report `1.0`). None of these states self-heal downstream.

### Trigger scenario

#### Scenario A — End-to-end `ContinuousBatchingEngine` + `RadixPrefixCache` under `python -O`
1. Run Python with `-O` (`__debug__ == False`).
2. Create `PagedKVCache(num_blocks=16, block_size=8, ...)` with `RadixPrefixCache(kv.manager, eviction_policy="lru")` and `ContinuousBatchingEngine(model, kv, max_num_batched_tokens=64, prefix_cache=pc)`.
3. Submit `req_a = SequenceRequest(seq_id=0, prompt_ids=prompt, max_new_tokens=6)` (`len(prompt) == 19`) and call `engine.step()` once so `req_a` finishes prefill (inserting 2 full blocks into `pc`) while continuing decode (`0 in kv.manager.page_tables` with 3 blocks).
4. Submit `req_b = SequenceRequest(seq_id=0, prompt_ids=prompt, max_new_tokens=6)` via `engine.add_request(req_b)` (`_validate_request` does not reject duplicate `seq_id`).
5. Call `engine.run_until_complete()`, `pc.clear()`, and `kv.manager.check_invariants()`. Phase 3 calls `attach_prefix_blocks(0, matched_blocks, matched_len)` with its `assert` stripped, overwriting `req_a`'s live `page_tables[0]` and `seq_lens[0]`.

#### Scenario B — Direct `BlockManager` / `PagedKVCache` public APIs under `python -O`
1. **Double-free**: `bid = bm.alloc_block(); bm.dec_ref(bid); bm.dec_ref(bid)` → `bm.refcounts[bid] == -1`.
2. **Free-block `inc_ref` → duplicate `free_blocks` → KV aliasing**: `bid = kv.manager.alloc_block(); kv.manager.dec_ref(bid); kv.manager.inc_ref(bid); kv.manager.dec_ref(bid)`. Allocate `seq 0` and `seq 1` via `kv.allocate_slots_with_cow(0, 4)` and `kv.allocate_slots_with_cow(1, 4)`; write `1.0/2.0` to `seq 0` and `9.0/8.0` to `seq 1` via `kv.write_layer_kv`; read `seq 0` via `kv.gather_sequence_kv(0, 0)`.
3. **Misaligned prefix attach**: `b0 = kv.manager.alloc_block(); kv.manager.attach_prefix_blocks(7, [b0], 10)` on `block_size=4`, then call `kv.gather_sequence_kv(0, 7)` and `kv.allocate_slots_with_cow(7, 1)`.

#### Scenario C — `check_invariants()` misses orphaned blocks and `seq_lens` desync under normal `python` (no `-O`)
1. **Orphaned block via `swap_in_sequence` overwrite**: `kv.allocate_slots_with_cow(0, 4)`, `rec = kv.swap_out_sequence(0)`, `kv.allocate_slots_with_cow(0, 4)`, `kv.swap_in_sequence(0, rec)`, `kv.manager.free_sequence(0)`, then `kv.manager.check_invariants()`.
2. **Orphaned block via `swap_in_sequence` mid-copy exception**: call `kv.swap_in_sequence(0, bad_rec)` where layer 1 fails `index_copy_` (`RuntimeError`), leaving `new_blocks` allocated with `rc == 1` and `page_tables == {}`, then call `kv.manager.check_invariants()`.
3. **`seq_lens` desync via `allocate_slots_with_cow` mid-loop `MemoryError`**: on `num_blocks=2, block_size=4`, call `kv.allocate_slots_with_cow(0, 10)` (allocates 2 blocks into `page_tables[0]` then raises `MemoryError` on the 3rd before updating `seq_lens[0]`), then call `kv.manager.check_invariants()`.

### Root cause

In `src/infer_engine/paged_kv.py` (line numbers below refer to pre-instrumentation commit `f050d38`; worktree adds +4 lines):

- **`assert` used as runtime safety guards**:
  - `BlockManager.alloc_block` (`paged_kv.py:72`, worktree `:76`): `assert self.refcounts[bid] == 0`.
  - `BlockManager.inc_ref` (`paged_kv.py:78`, worktree `:82`): `assert self.refcounts[bid] > 0, f"Cannot inc_ref unallocated block {bid}"`.
  - `BlockManager.dec_ref` (`paged_kv.py:83`, worktree `:87`): `assert self.refcounts[bid] > 0, f"Double-free on block {bid}"`.
  - `BlockManager.attach_prefix_blocks` (`paged_kv.py:113-114`, worktree `:117-118`): `assert seq_id not in self.page_tables` and `assert prefix_len == len(shared_blocks) * self.block_size` (unlike the adjacent `fork_sequence` at lines 122-125, which raises `KeyError`/`ValueError`).
  - `BlockManager.check_invariants` (`paged_kv.py:53-65`, worktree `:57-69`): every invariant check is written as a bare `assert`.
  - Under `python -O`, CPython compiles away all `assert` statements, removing these guards completely. Meanwhile `ContinuousBatchingEngine._validate_request` (`src/infer_engine/scheduler.py:171-183`, worktree `:176-188`) does not reject duplicate active `seq_id`s, leaving `attach_prefix_blocks`'s `assert` as the sole barrier on prefix-cache hits.
- **Incomplete invariants in `BlockManager.check_invariants()`** (`paged_kv.py:50-65`, worktree `:54-69`):
  - `check_invariants()` only validates `len(set(self.free_blocks)) == len(self.free_blocks)`, `rc >= 0`, `rc == 0 <=> bid in free_set`, and `used_count + len(free_blocks) == num_blocks`.
  - It never inspects `self.page_tables` or `self.seq_lens`, never checks `set(self.page_tables) == set(self.seq_lens)` or `len(self.page_tables[s]) == math.ceil(self.seq_lens[s] / self.block_size)`, and never sums physical-block references across `self.page_tables` (and optional external prefix-cache holders) to detect orphaned blocks (`rc > 0` with no owner) or refcount/owner mismatches.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 3/3 |

- **Test path**: `repro/test_bugCR-D-16_block_manager_asserts_and_invariants.py`
- **Method**: Level 0 (`Public API`, zero source edits, zero state injection)
- **Exact command**:
```bash
OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONPATH=confirmation/shared-worktree/src timeout -k 10s 120s labs/llm-system/engine/.venv/bin/python repro/test_bugCR-D-16_block_manager_asserts_and_invariants.py < /dev/null 2>&1 | tee confirmation/CR-D-16/repro.log
```
- **Decisive verbatim output**:
```text
test_1_engine_duplicate_seq_id_under_python_O_vs_control (__main__.TestCR_D_16.test_1_engine_duplicate_seq_id_under_python_O_vs_control) ... ok
test_2_block_manager_guards_stripped_under_python_O (__main__.TestCR_D_16.test_2_block_manager_guards_stripped_under_python_O) ... ok
test_3_check_invariants_misses_orphaned_blocks_and_seq_lens_desync_normal_python (__main__.TestCR_D_16.test_3_check_invariants_misses_orphaned_blocks_and_seq_lens_desync_normal_python) ... ok

----------------------------------------------------------------------
Ran 3 tests in 18.978s

OK

--- [Test 1 Under python -O] ---
DEBUG_FLAG=False
COMPLETED=True
REF=[145, 2, 94, 70, 70, 70]
REQ_A_GEN=[145, 25, 76, 70, 70, 70]
REQ_B_GEN=[12, 84, 91, 54, 221, 127]
REQ_A_MATCHES_REF=False
REQ_B_MATCHES_REF=False
FREE_AFTER_CLEAR=13/16
PAGE_TABLES={}
PREFIX_ROOT_CHILDREN=1
ORPHANED_BLOCKS=[0, 1, 2]
ORPHANED_RCS=[2, 2, 1]

--- [Test 2a Under python -O] ---
DEBUG_FLAG=False
DOUBLE_FREE_ALLOWED=True
BID=0
RC=-1
FREE_BLOCKS=[3, 2, 1, 0]

--- [Test 2b Under python -O] ---
DEBUG_FLAG=False
DUP_IN_FREE_BLOCKS_COUNT=2
SEQ0_BID=0
SEQ1_BID=0
ALIASED=True
ALIASED_RC=1
SEQ0_K_EXPECTED=1.0
SEQ0_K_OBSERVED=9.0
SEQ0_V_EXPECTED=2.0
SEQ0_V_OBSERVED=8.0

--- [Test 2c Under python -O] ---
DEBUG_FLAG=False
ATTACH_ALLOWED=True
TABLE_LEN_BEFORE=1
SEQ_LEN=10
GATHER_LEN=4
FOLLOWUP_ALLOC_EXC=IndexError:list index out of range
TABLE_LEN_AFTER=2

--- [Test 3a Orphaned block via swap_in overwrite (normal python, __debug__=True)] ---
page_tables={}, seq_lens={}, free=3/4, refcounts=[1, 0, 0, 0], orphans=[0]
check_invariants() PASSED silently despite 1 permanently orphaned block!

--- [Test 3b Orphaned block via swap_in copy failure (normal python, __debug__=True)] ---
page_tables={}, seq_lens={}, free=3/4, refcounts=[1, 0, 0, 0], orphans=[0]
check_invariants() PASSED silently despite leaked swap-in block!

--- [Test 3c seq_lens desync via allocate_slots_with_cow OOM (normal python, __debug__=True)] ---
page_tables={0: [0, 1]}, seq_lens={0: 0}, len(table)=2 != ceil(seq_len/bs)=0, free=0/2, blocks_needed_for_append(0, 4)=0, internal_fragmentation_ratio=1.0
check_invariants() PASSED silently despite len(page_tables[0])=2 vs ceil(seq_lens[0]/4)=0!
```
- **Observed vs expected**:
  - Expected: `inc_ref`, `dec_ref`, `alloc_block`, and `attach_prefix_blocks` reject invalid refcount/attachment transitions regardless of `-O`; `check_invariants()` rejects orphaned blocks, refcount-vs-owner mismatches, and `len(page_tables[s]) != ceil(seq_lens[s] / block_size)` both with and without `-O`.
  - Observed: Under `-O`, all four guards vanish (producing wrong tokens, permanent block leaks, negative refcounts, duplicate `free_blocks` with live KV aliasing, and `IndexError`). Under normal Python (`__debug__ == True`), `check_invariants()` passes silently on both permanently orphaned blocks (`free=3/4, page_tables={}, refcounts=[1, 0, 0, 0]`) and desynchronized `page_tables`/`seq_lens` (`len(table)=2` vs `ceil(0/4)=0`).
- **Controls (normal `python` without `-O` in Tests 1 and 2a–2c)**:
  - Test 1 Control: `DEBUG_FLAG=True` → `EXC=AssertionError:` (fails fast before corrupting `page_tables[0]`).
  - Test 2a Control: `EXC=AssertionError:Double-free on block 0`.
  - Test 2b Control: `EXC=AssertionError:Cannot inc_ref unallocated block 0`.
  - Test 2c Control: `EXC=AssertionError:`.

### Suggested fix

Not tested in the shared read-only worktree.

1. Replace all safety `assert`s in `BlockManager` (`alloc_block`, `inc_ref`, `dec_ref`, `attach_prefix_blocks`, and `check_invariants`) with explicit `if ...: raise ValueError(...)` / `RuntimeError(...)` checks (matching `BlockManager.fork_sequence` at `paged_kv.py:122-125`).
2. Strengthen `BlockManager.check_invariants(self, external_refs: dict[int, int] | None = None)` (using explicit `if ...: raise AssertionError(...)` or `RuntimeError(...)` so it still runs under `-O`) to additionally verify:
   - `set(self.page_tables.keys()) == set(self.seq_lens.keys())`;
   - For every `seq_id, table` in `self.page_tables.items()`: `seq_len = self.seq_lens[seq_id] >= 0`, `len(table) == (seq_len + self.block_size - 1) // self.block_size` (and `0` when `seq_len == 0`), and every `bid in table` satisfies `0 <= bid < self.num_blocks`;
   - Compute `expected_rc[bid] = sum(table.count(bid) for table in self.page_tables.values()) + (external_refs.get(bid, 0) if external_refs else 0)` and verify `self.refcounts[bid] == expected_rc[bid]` for every `bid` (where callers holding a `RadixPrefixCache` pass its block-reference counts, or `RadixPrefixCache` exposes a `block_ref_counts()` helper / registers with `BlockManager`).
3. Optionally reject duplicate active `seq_id`s in `ContinuousBatchingEngine._validate_request` (`scheduler.py:171-183`) so caller reuse of an in-flight `seq_id` fails immediately at admission time regardless of prefix-cache hits.

## Bug 17: `speculative_generate` Allocates `draft_kv` With `target_model` Dtype, Crashing on Mixed-Dtype Target/Draft Pairs

**Conditions** · Target and draft model pairs with matching data types are unaffected

**Location**: `src/infer_engine/speculative.py:85-86`, `src/infer_engine/speculative.py:98-106`, `src/infer_engine/model.py:371-379`

### Impact

Calling `speculative_generate(target_model, draft_model, prompt_ids, max_new_tokens, ...)` with any mixed-dtype `(target_model, draft_model)` pair on the same device (for example, a `torch.bfloat16` target model paired with a `torch.float32` draft model, or vice versa) immediately aborts during prompt prefill with an unhandled PyTorch `RuntimeError` inside `F.scaled_dot_product_attention`. The call fails before producing any tokens and never recovers. Both greedy decoding (`temperature == 0.0`) and rejection sampling (`temperature > 0.0`), as well as both single-token (`q_len == 1`) and multi-token (`q_len > 1`) prompts, are affected.

### Trigger scenario

1. Instantiate two `MiniLLM` models on the same device (e.g., `cpu`) with different parameter dtypes — for example, `target_model` cast to `torch.bfloat16` and `draft_model` kept in default `torch.float32` (or `target_model` in `torch.float32` and `draft_model` in `torch.bfloat16`).
2. Call `speculative_generate(target_model, draft_model, prompt_ids=[1, 2, 3, 4], max_new_tokens=4, gamma=2, temperature=0.0)`.
3. During prompt prefill, `target_model.forward_dense` succeeds, and then `draft_model.forward_dense(prompt_tensor, draft_kv, start_pos=0)` immediately raises `RuntimeError: Expected query, key, and value to have the same dtype`.

### Root cause

In `src/infer_engine/speculative.py:85-86` (uninstrumented `HEAD` `f050d38`; lines `86-87` in the instrumented shared worktree), `speculative_generate` reads only `target_model`'s dtype:

```python
device = next(target_model.parameters()).device
dtype = next(target_model.parameters()).dtype
```

Although `draft_kv` is allocated using `draft_model.cfg.num_layers`, `draft_model.cfg.num_kv_heads`, and `draft_model.cfg.head_dim`, it reuses `target_model`'s `dtype` at `src/infer_engine/speculative.py:98-106` (`99-107` in the instrumented worktree).

When `draft_model.forward_dense` runs (`src/infer_engine/speculative.py:117` in `HEAD` / `:123` instrumented -> `src/infer_engine/model.py:592` -> `DecoderLayer.forward_dense` at `src/infer_engine/model.py:391-410`):
1. `q`, `k`, and `v` are computed in `draft_model`'s parameter dtype (and `apply_rope` at `src/infer_engine/model.py:132-144` casts rotated outputs back to `orig_dtype`).
2. `StaticKVCache.update` (`src/infer_engine/model.py:206-216`) assigns `k_new` and `v_new` into `self.k[layer_idx]` and `self.v[layer_idx]`, silently casting them to `draft_kv`'s allocated dtype (`target_model`'s dtype), and returns `k_all, v_all` in `target_model`'s dtype.
3. `DecoderLayer._sdpa` (`src/infer_engine/model.py:371-379`) invokes `F.scaled_dot_product_attention(q, k, v, ...)` with `q` in `draft_model`'s dtype and `k`/`v` in `target_model`'s dtype, triggering PyTorch's strict dtype-equality check (`RuntimeError`).

Downstream speculative verification already converts both `d_logits` and `t_logits_all` to FP32 via `.float()`, and neither input validation (`src/infer_engine/speculative.py:76-79`) nor the docstring restricts `target_model` and `draft_model` to share the same dtype.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugCR-D-17_mixed_dtype_draft_kv.py`
- **Method**: Level 0 (`Public API`) — pure public calls to `MiniLLM` and `speculative_generate`; no source modification, state injection, or timing hooks.
- **Exact command**:
```bash
OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONUNBUFFERED=1 timeout -k 10s 2m labs/llm-system/engine/.venv/bin/python repro/test_bugCR-D-17_mixed_dtype_draft_kv.py < /dev/null 2>&1 | tee repro/CR-D-17.log
```
- **Decisive verbatim output** (full log in Bug 17.log (`repro/CR-D-17.log`)):
```text
PyTorch: 2.5.1+cpu (device=cpu)
=== Controls (same-dtype target/draft pairs) ===
control_fp32_fp32: PASSED (generated_ids=[27, 164, 164, 164], target_calls=4)
control_bf16_bf16: PASSED (generated_ids=[27, 164, 164, 164], target_calls=4)

=== Reproduction batch (Level 0: Public API, mixed-dtype pairs) ===
[Trial 1/5] triggered=True
case1_bf16_target_fp32_draft_multi_tok: CRASHED with RuntimeError: Expected query, key, and value to have the same dtype, but got query.dtype: float key.dtype: c10::BFloat16 and value.dtype: c10::BFloat16 instead.
...
  File "confirmation/shared-worktree/src/infer_engine/speculative.py", line 123, in speculative_generate
    _ = draft_model.forward_dense(prompt_tensor, draft_kv, start_pos=0)
...
  File "confirmation/shared-worktree/src/infer_engine/model.py", line 374, in _sdpa
    return F.scaled_dot_product_attention(q, k, v, is_causal=True, enable_gqa=use_gqa)
RuntimeError: Expected query, key, and value to have the same dtype, but got query.dtype: float key.dtype: c10::BFloat16 and value.dtype: c10::BFloat16 instead.

[Trial 2/5] triggered=True
case2_bf16_target_fp32_draft_single_tok: CRASHED with RuntimeError: Expected query, key, and value to have the same dtype, but got query.dtype: float key.dtype: c10::BFloat16 and value.dtype: c10::BFloat16 instead.
...
  File "confirmation/shared-worktree/src/infer_engine/model.py", line 372, in _sdpa
    return F.scaled_dot_product_attention(q, k, v, is_causal=False, enable_gqa=use_gqa)
RuntimeError: Expected query, key, and value to have the same dtype, but got query.dtype: float key.dtype: c10::BFloat16 and value.dtype: c10::BFloat16 instead.

[Trial 3/5] triggered=True
case3_fp32_target_bf16_draft_multi_tok: CRASHED with RuntimeError: Expected query, key, and value to have the same dtype, but got query.dtype: c10::BFloat16 key.dtype: float and value.dtype: float instead.
[Trial 4/5] triggered=True
case4_fp32_target_bf16_draft_single_tok: CRASHED with RuntimeError: Expected query, key, and value to have the same dtype, but got query.dtype: c10::BFloat16 key.dtype: float and value.dtype: float instead.
[Trial 5/5] triggered=True
case5_bf16_target_fp32_draft_sampling: CRASHED with RuntimeError: Expected query, key, and value to have the same dtype, but got query.dtype: float key.dtype: c10::BFloat16 and value.dtype: c10::BFloat16 instead.

SUMMARY: Public API mixed-dtype crash reproduced in 5/5 trials.
```
- **Observed vs. expected**: Mixed-dtype pairs (`bf16` target + `fp32` draft, `fp32` target + `bf16` draft, across multi-token/single-token prompts and greedy/sampling modes) crash immediately in `F.scaled_dot_product_attention` (`model.py:372` and `model.py:374`). Expected behavior is that `draft_kv` matches `draft_model`'s dtype so `speculative_generate` runs cleanly and returns `max_new_tokens` generated tokens.
- **Controls**: Same-dtype pairs (`control_fp32_fp32` and `control_bf16_bf16`) both pass on the exact same CPU environment, confirming both dtypes are individually supported by `MiniLLM` and `speculative_generate`.

### Suggested fix

Derive `draft_dtype` from `draft_model` parameters independently of `target_model` when allocating `draft_kv` in `src/infer_engine/speculative.py`:

```python
target_dtype = next(target_model.parameters()).dtype
draft_dtype = next(draft_model.parameters()).dtype
```

and pass `dtype=target_dtype` to `target_kv` and `dtype=draft_dtype` to `draft_kv` (and optionally validate that `next(draft_model.parameters()).device == device` with a clear `ValueError` if cross-device pairs are not supported). **Not tested** (the confirmation worktree is read-only).

## Bug 18: Stochastic Speculative Rejection Sampling and `_token_entropy` Have Zero-Support, Clamp-Bias, NaN-Overflow, and Low-Temperature Flaws

**Conditions** · Zero-probability acceptance requires a rare zero uniform draw; tail clamp bias was verified algebraically on model logits

**Location**: `src/infer_engine/speculative.py:53-56`, `src/infer_engine/speculative.py:125`, `src/infer_engine/speculative.py:162`, `src/infer_engine/speculative.py:201-208`, `src/infer_engine/speculative.py:220` (uninstrumented `HEAD` `f050d38`; corresponding lines in the instrumented working tree are `54-57`, `133`, `200`, `289-296`, and `335`)

### Impact

Callers invoking `speculative_generate(..., temperature > 0.0)` experience four distinct failures that break lossless rejection sampling and entropy-adaptive dynamic gamma:

1. **Permanent zero-support output corruption (observed live)**: When the target probability of a drafted token underflows to exact `0.0` at low positive temperature (e.g. `temperature=0.005`) and `u = torch.rand(())` draws `0.0` (probability `2^-24` in float32), `u <= accept_prob` (`0.0 <= 0.0`) accepts the impossible token. The zero-probability token is permanently emitted into `SpeculativeResult.generated_ids` and conditions all subsequent tokens; nothing downstream corrects it.
2. **Silent wrong-token acceptance on NaN overflow and crash on tiny positive temperatures (observed live)**: When `temperature > 0.0` is small enough that verification target logits overflow float32 `FLT_MAX` (`~3.4028e38`) while prefill and draft logits remain finite (e.g. `temperature=7.492527e-39`), `p_t` becomes all `NaN` and Python's `min(1.0, float('nan'))` silently evaluates to `1.0`, accepting arbitrary wrong draft tokens with `accept_rate=1.0` and no exception (`5/5` seeds). At slightly smaller positive temperatures (e.g. `temperature=1e-40`), prefill `F.softmax` produces `NaN` and crashes `torch.multinomial` with `RuntimeError`.
3. **Collapsed dynamic gamma drafting for all `0 < temperature < 1` (observed live)**: `_token_entropy` divides logits by `max(temperature, 1.0)` instead of the active sampling temperature, computing `T=1.0` entropy regardless of how sharp the actual `0 < temperature < 1` sampling distribution is. On low-entropy spans (e.g. `temperature=0.01`, true entropy `<= 0.0079`), `dynamic_gamma=True` prematurely stops every round at `min_gamma=1`, shrinking `mean_draft_len` from `5.0` to `1.0` and inflating `target_forward_calls` from `3` to `7` (2.33x overhead).
4. **Tail acceptance-ratio downward bias (conditional / verified algebraically on real model logits)**: Clamping `p_d[cand]` with `min=1e-12` biases `accept_prob` downward whenever a float32 tail token with `0 < p_d[cand] < 1e-12` is drafted (e.g. reducing `accept_prob` from `1.0` to `9.66e-8` even when `target_model == draft_model`). Unconditional draw probability for such tail tokens is small (`~7.65e-12` at `T=0.1` on `MiniLLM`), so this sub-defect is conditionally active rather than frequently triggered unconditionally.

### Trigger scenario

All live triggers use unmodified `MiniLLM(TINY_TEST_CONFIG)` instances on CPU (`float32`) through the public `speculative_generate` API:

1. **Zero-support acceptance**:
   - Instantiate `target = MiniLLM(TINY_TEST_CONFIG, seed=7)` and `draft = MiniLLM(TINY_TEST_CONFIG, seed=99)`.
   - Call `speculative_generate(target, draft, [1, 5, 9, 13, 17, 21, 25, 29], max_new_tokens=6, gamma=5, temperature=0.005, seed=1753191)`.
   - At verification step `i = 0`, `p_t` is completely finite (`p_t[174] = 1.0`, `p_t[16] = 0.0`), draft proposes `cand = 16`, and RNG draw #6 yields `u == 0.0`, satisfying `0.0 <= 0.0`.
2. **Silent NaN acceptance and crash**:
   - With the same `target` (`seed=7`) and `draft` (`seed=99`) and `prompt = [2, 6, 10, 14]`, call `speculative_generate(target, draft, prompt, max_new_tokens=2, gamma=1, temperature=7.492527e-39, seed=s)` for any seed `s` (tested `42..46`). Prefill (`max=2.348`) and draft (`max=2.244`) stay below `FLT_MAX * T`, while target verify (`max=2.751`) overflows to `+inf`, producing `p_t = NaN` and `accept_prob = min(1.0, nan) = 1.0`.
   - Call `speculative_generate(target, draft, [1, 5, 9, 13, 17, 21, 25, 29], max_new_tokens=4, gamma=2, temperature=1e-40, seed=42)` to trigger the immediate `RuntimeError` crash in `torch.multinomial`.
3. **Low-temperature `_token_entropy` gating distortion**:
   - Call `speculative_generate(target, target, [1, 5, 9, 13, 17, 21, 25, 29], max_new_tokens=12, gamma=4, temperature=0.01, seed=42, dynamic_gamma=True, min_gamma=1, max_gamma=8)`.
   - Every draft step's true sampling entropy is `<= 0.007867` (`< extend_threshold=0.1`), yet `_token_entropy` computes `H(T=1.0) >= 4.939` (`> stop_threshold=0.672`), forcing early stop at `min_gamma=1` every round.

### Root cause

In `src/infer_engine/speculative.py:54-57` (`HEAD` L53-56) and `src/infer_engine/speculative.py:289-296` (`HEAD` L201-208):

- **Inclusive comparison (`u <= accept_prob`)**: `torch.rand((), device=device, generator=gen)` samples from `[0.0, 1.0)` (closed at `0.0`). Using `<=` instead of `<` makes `0.0 <= 0.0` evaluate to `True` whenever `p_t[cand] == 0.0` and `u == 0.0`.
- **Unshifted division by `temperature` + Python `min(1.0, nan)`**: Lines `125`, `162`, `201`, and `220` (`HEAD`) compute `F.softmax(logits / temperature, dim=-1)` without first subtracting `logits.max()`. When `max(logits) / temperature > FLT_MAX`, `logits / temperature` becomes `+inf` and `F.softmax` computes `+inf - (+inf) = NaN`. At line `203` (`HEAD`), `(p_t[cand] / torch.clamp(p_d[cand], min=1e-12)).item()` is `float('nan')`, and Python's `min(1.0, float('nan'))` returns its first argument `1.0` because `nan < 1.0` is `False`, silently accepting the draft token and skipping `sample_residual_distribution`.
- **Temperature clamping in `_token_entropy`**: Line `55` (`HEAD`) computes `F.softmax(logits_f32 / max(temperature, 1.0), dim=-1)`. Using `max(temperature, 1.0)` as a guard for greedy `temperature <= 0.0` also clamps every valid low temperature `0 < temperature < 1` up to `1.0`, disconnecting the entropy gate from the actual draft sampling distribution `F.softmax(d_logits / temperature, dim=-1)`.
- **Unnecessary denominator clamp (`min=1e-12`)**: Line `203` (`HEAD`) clamps `p_d[cand]` up to `1e-12` even though `cand` was drawn from `torch.multinomial(d_prob, 1)` (guaranteeing `p_d[cand] > 0`). For float32 tail probabilities `0 < p_d[cand] < 1e-12`, the ratio `p_t[cand] / 1e-12` strictly understates `p_t[cand] / p_d[cand]`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 8/8 |

(Public API trials measured on affected code: Case 1 zero-support acceptance `1/1`, Case 2a silent NaN acceptance `5/5`, Case 2b `T=1e-40` crash `1/1`, Case 3 low-temperature `dynamic_gamma` collapse `1/1`; Case 4 tail-ratio clamp bias is an algebraic check on real `MiniLLM` tail logits and is not counted in the table above.)

- **Test file**: `repro/test_bugCR-D-18_speculative_sampling.py`
- **Source modification**: None (unmodified `shared-worktree`, pure Level 0 Public API).
- **Exact command**:
```bash
timeout -k 10s 60s env PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 labs/llm-system/engine/.venv/bin/python repro/test_bugCR-D-18_speculative_sampling.py < /dev/null 2>&1 | tee repro/CR-D-18.log
```
- **Decisive verbatim output lines** (full log in Bug 18.log (`repro/CR-D-18.log`)):
```text
=== [Case 1 | Level 0 Public API] Zero-support acceptance via `u <= accept_prob` ===
seed=1753191 draw[6] (accept uniform u_0) = 0.0
greedy reference       : generated_ids=[164, 174, 136, 115, 199, 29], total_accepted=0
control (seed=1753192): generated_ids=[164, 174, 136, 115, 199, 29], total_accepted=0
trigger (seed=1753191): generated_ids=[164, 16, 226, 205, 136, 115], total_accepted=1
step 0 probs at T=0.005: cand0=16, p_d0[cand0]=0.994099, p_t0[cand0]=0.0, target_best=174 (p_t0[best]=1.000000), p_t0_finite=True
Case 1 REPRODUCED: True

=== [Case 2a | Level 0 Public API] Overflow to NaN + silent `min(1.0, nan) == 1.0` ===
prompt=[2, 6, 10, 14], tp_max=2.347986, ds_max=2.243948, tv_max=2.751163, T=7.492527e-39
target verify p_t[d_best=192]=nan, min(1.0, float('nan'))=1.0
greedy expected (T=0.0): generated_ids=[37, 70], accept_rate=0.0
  seed=42, T=7.492527e-39: generated_ids=[37, 192], accept_rate=1.0, total_accepted=1 (silent wrong-token accept=True)
  seed=43, T=7.492527e-39: generated_ids=[37, 192], accept_rate=1.0, total_accepted=1 (silent wrong-token accept=True)
  seed=44, T=7.492527e-39: generated_ids=[37, 192], accept_rate=1.0, total_accepted=1 (silent wrong-token accept=True)
  seed=45, T=7.492527e-39: generated_ids=[37, 192], accept_rate=1.0, total_accepted=1 (silent wrong-token accept=True)
  seed=46, T=7.492527e-39: generated_ids=[37, 192], accept_rate=1.0, total_accepted=1 (silent wrong-token accept=True)
Case 2a REPRODUCED: 5/5

=== [Case 2b | Level 0 Public API] Crash at T=1e-40 ===
T=1e-40 raised RuntimeError: probability tensor contains either `inf`, `nan` or element < 0
Case 2b REPRODUCED: True

=== [Case 3 | Level 0 Public API] `_token_entropy` clamps `max(temperature, 1.0)` ===
T=0.01: max(true_H)=0.007867 (< extend_threshold=0.1), min(_token_entropy)=4.939259 (> stop_threshold=0.672)
_token_entropy invariance check: T=0.1 -> 5.097430, T=0.5 -> 5.097430, T=1.0 -> 5.097430 (true_H(0.1)=1.174492, true_H(0.5)=4.040927)
buggy    dynamic_gamma=True (default thresholds): mean_draft_len=1.000, target_forward_calls=7, total_draft=6, accept_rate=1.000
expected dynamic_gamma=True (low-entropy span)  : mean_draft_len=5.000, target_forward_calls=3, total_draft=10, accept_rate=1.000
Case 3 REPRODUCED: True

=== [Case 4 | Component / Tail Check] `clamp(p_d[cand], min=1e-12)` downward bias ===
MiniLLM(seed=7) at T=0.1: 102/256 tokens have 0 < p_d < 1e-12 (sum_tail=7.653e-12)
Identical target==draft tail token cand=4: p_t=p_d=9.658e-20 -> exact accept_prob=1.000000, clamped accept_prob=9.657975e-08
```
- **Observed vs. expected and controls**:
  - Case 1: Observed `generated_ids=[164, 16, 226, 205, 136, 115]` (`total_accepted=1`, zero-probability token `16` accepted); expected rejection and target sampling (`[164, 174, 136, 115, 199, 29]`). Negative control `seed=1753192` (`u > 0.0`) produces `[164, 174, 136, 115, 199, 29]`, `total_accepted=0`.
  - Case 2a: Observed `[37, 192]` with `accept_rate=1.0` across all 5 seeds; expected `[37, 70]` with `accept_rate=0.0` (matching target distribution at `T -> 0+`).
  - Case 2b: Observed uncaught `RuntimeError`; expected finite one-hot softmax sampling.
  - Case 3: Observed `mean_draft_len=1.000`, `target_forward_calls=7`; expected (control with unblocked extension) `mean_draft_len=5.000`, `target_forward_calls=3`.

### Suggested fix

1. Add a shared temperature-safe softmax helper in `src/infer_engine/speculative.py` and use it at `HEAD` lines `55`, `125`, `162`, `201`, and `220`:
   - Subtract `logits.max(dim=-1, keepdim=True).values` *before* dividing by `temperature` (in float64 or guarding `temperature <= torch.finfo(torch.float32).tiny` so ultra-small temperatures like `1e-300` cannot underflow `temperature` to `0.0` and produce `0.0 / 0.0 = NaN`, falling back cleanly to one-hot argmax / uniform over tied maxima).
2. Replace the rejection check (`HEAD` L203-205) with a division-free, clamp-free, NaN-safe strict comparison:
   - Assert/verify finiteness of `p_t` (never pass `nan` to Python `min(1.0, ...)`).
   - Compute `pt_c = float(p_t[cand].item())` and `pd_c = float(p_d[cand].item())`; accept iff `pt_c > 0.0 and (pt_c >= pd_c or u * pd_c < pt_c)` (using float64 Python floats and strict `<`, eliminating both `u == 0.0 <= 0.0` zero-support acceptance and `min=1e-12` tail clamp bias).
3. Fix `_token_entropy` (`HEAD` L55) to use `eff_temp = temperature if temperature > 0.0 else 1.0` (matching `src/infer_engine/scheduler.py:391`) with the max-shifted softmax helper.

*Testing status*: Not applied or tested in-tree (read-only shared worktree). In standalone Python verification, max-shifted float32 softmax remained finite with `sum=1.0` and `argmax_p=1.0` at `T=7.492527e-39` and `T=1e-40`, while `T=1e-300` confirmed the need for the `finfo.tiny` / float64 guard noted above.

## Bug 19: `MoEFFN` `routing_mode="uniform"` Uses Batch-Local Token Offsets, Breaking Greedy Speculative Parity

**Conditions** · Affects only sparse mixture-of-experts models explicitly switched to synthetic uniform routing mode

**Location**: `src/infer_engine/model.py:293-303`

### Impact

When a Sparse MoE `MiniLLM` is configured with the public API `set_moe_routing_mode("uniform")`, callers of `speculative_generate` (`temperature=0.0`) receive different generated tokens than both single-token autoregressive KV-cached decoding (`StaticKVCache` / `ConcatKVCache`) and full-sequence no-cache recomputation. Even self-speculative decoding (`target_model is draft_model`) produces wrong tokens, changes output when `gamma` changes, and drops acceptance rate far below `1.0` (observed `0.5333` for `gamma=4` and `0.5000` for `gamma=1` on `seed=19`, and `0.21–0.30` across 10 seeds).

The same batch-local routing also breaks parity across other public execution paths on the same model:
- Autoregressive `StaticKVCache` decoding diverges from full-sequence no-cache decoding.
- `ContinuousBatchingEngine` diverges under chunked prefill (`max_num_batched_tokens=7` vs `64`).
- `ContinuousBatchingEngine` suffers cross-request interference: co-scheduling another prompt ahead of a request shifts its flattened batch offset and alters its generated tokens from token 0.

The corrupted tokens and diverged KV entries are permanent and returned directly to callers in `SpeculativeResult.generated_ids` and `SequenceRequest.generated_ids`; no downstream guard detects or recovers from the mismatch.

### Trigger scenario

1. Construct a Sparse MoE `MiniLLM` with `num_experts >= 2` and `num_experts_per_tok < num_experts` (e.g., `TINY_MOE_TEST_CONFIG`: 4 experts, top-2) on CPU in FP32 eval mode.
2. Enable uniform routing via the public method `model.set_moe_routing_mode("uniform")`.
3. Run greedy decoding (`temperature=0.0`, `max_new_tokens=12`) on the same prompt via:
   - Single-token autoregressive decoding (`MiniLLM.forward_dense` with `StaticKVCache`),
   - Full-sequence no-cache recomputation (`MiniLLM.forward_dense` with `kv_cache=None`),
   - `speculative_generate(model, model, prompt, max_new_tokens=12, gamma=4, temperature=0.0)`.
4. Optionally run the same prompt through `ContinuousBatchingEngine` with `max_num_batched_tokens=64` vs `7`, or run a second prompt solo vs batched after the first prompt.

### Root cause

In `src/infer_engine/model.py:271-303`, `MoEFFN.forward(self, x)` flattens `x` to `[num_tokens, hidden_size]` and, under `routing_mode == "uniform"`, assigns expert indices purely from the batch-local flattened token offset `base = torch.arange(num_tokens)`:

```python
elif self.routing_mode == "uniform":
    # Simulate balanced global-LBL routing spread evenly across all experts.
    base = torch.arange(num_tokens, device=x_flat.device, dtype=torch.long)
    cols = [(base * self.top_k + slot) % self.num_experts for slot in range(self.top_k)]
    topk_idx = torch.stack(cols, dim=-1)
```

Because `base` depends on each token's position inside the current forward batch rather than an execution-path-invariant key (such as sequence position):
- During 1-token autoregressive decoding (`num_tokens == 1`), `base` is always `[0]`, so every decoded token routes strictly to experts `0..top_k-1` (degenerating to `"skewed"` mode).
- During `speculative_generate` verification (`src/infer_engine/speculative.py:247-252`), `verify_ids = [generated[-1]] + draft_tokens` has length `1 + k_steps >= 2`, so token `i >= 1` receives `base = i` and routes to shifted experts `(i * top_k + slot) % num_experts`. That produces different logits (`max_abs_logit_diff = 2.996077` at offset 1 on `seed=19`) and writes diverged hidden states into `target_kv` for subsequent layers (`l > 0`).
- During full-sequence no-cache recomputation, token at sequence index `p` gets `base = p`, matching neither single-token KV decode (`base = 0`) nor multi-token speculative verification (`base = i`).
- During `ContinuousBatchingEngine.step` (`src/infer_engine/scheduler.py:808-877`), `forward_paged` flattens all active tokens across scheduled sequences into one `[total_tokens, hidden_size]` tensor, so chunk boundaries and earlier co-scheduled requests shift `base` and change expert selection for downstream tokens.

Neither `MiniLLM.set_moe_routing_mode` (`src/infer_engine/model.py:559-563`), `speculative_generate`, nor `ContinuousBatchingEngine` guards against `routing_mode == "uniform"`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

- **Test file**: `repro/test_bugCR-D-19_moe_uniform_routing_parity.py`
- **Method**: Level 0 (`Public API`), zero source modifications.
- **Exact command**:
```bash
PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 timeout -k 10s 2m labs/llm-system/engine/.venv/bin/python repro/test_bugCR-D-19_moe_uniform_routing_parity.py < /dev/null 2>&1 | tee repro/CR-D-19.log
```
- **Decisive verbatim output**:
```text
--- routing_mode = 'uniform' ---
  no_cache            : [78, 240, 82, 96, 82, 181, 94, 11, 166, 94, 0, 11]
  ar_static_kv        : [78, 201, 219, 82, 82, 82, 82, 82, 151, 104, 151, 104]
  spec_self (gamma=4) : [78, 201, 65, 11, 82, 0, 11, 235, 240, 136, 11, 94] (accept_rate=0.5333)
  spec_self (gamma=1) : [78, 201, 65, 11, 235, 11, 11, 235, 151, 151, 216, 0] (accept_rate=0.5000)
  spec_diff (gamma=4) : [78, 201, 219, 82, 82, 82, 82, 82, 151, 104, 151, 104] (accept_rate=0.0000)
  verify[1] vs AR[1]  : max_abs_logit_diff=2.996077, ar_tok=219, ver_tok=65
  paged_full          : [78, 201, 219, 82, 82, 82, 82, 82, 151, 104, 151, 104]
  paged_chunked (7)   : [82, 122, 122, 122, 82, 82, 82, 2, 138, 21, 79, 78]
  paged_solo_b        : [193, 224, 214, 62, 68, 156, 255, 68, 156, 229, 68, 68]
  paged_batched_b     : [62, 12, 106, 62, 69, 65, 65, 65, 65, 65, 65, 65]
  spec_self_g4 == ar_static : False
  spec_self_g4 == no_cache  : False
  spec_diff_g4 == ar_static : True
  ar_static    == no_cache  : False
  paged_chunk  == paged_full: False
  paged_batch  == paged_solo: False
...
SUMMARY (uniform): spec!=ar 10/10, spec!=no_cache 9/10, chunk!=full 10/10, batched!=solo 10/10
BUG REPRODUCED: routing_mode='uniform' breaks greedy speculative parity and batch/chunk invariance.
```
- **Observed vs expected**:
  - Expected: Per `src/infer_engine/model.py:6` and `src/infer_engine/speculative.py:5-8`, greedy FP32 outputs match 100% across no-cache, `StaticKVCache`, `speculative_generate` (any `gamma`, with self-speculative `accept_rate == 1.0`), chunked prefill, and batched paged execution, and `verify[1]` logits match 1-token autoregressive decode within FP32 tolerance (`< 1e-5`).
  - Observed: Under `routing_mode="uniform"`, `verify[1]` diverges from 1-token autoregressive decode by `2.996077` (`ar_tok=219` vs `ver_tok=65`), greedy `speculative_generate` diverges from autoregressive decoding in `10/10` trials (and from no-cache in `9/10` trials), self-speculative `accept_rate` drops to `0.21–0.53`, chunked prefill diverges in `10/10` trials, and co-scheduled batching alters an unrelated request's output in `10/10` trials.
- **Controls** (same script, `routing_mode="learned"` and `routing_mode="skewed"`):
  - Both controls passed 100% parity across `no_cache`, `ar_static_kv`, `spec_self(gamma=4)`, `spec_self(gamma=1)`, `spec_diff(gamma=4)`, `paged_full`, `paged_chunked(7)`, and `paged_solo_b == paged_batched_b`, with self-speculative `accept_rate=1.0000` and `max_abs_logit_diff=0.000001`.

### Suggested fix

Pass per-token integer sequence positions (`positions`, already computed in `MiniLLM.forward_dense`, `forward_decode_static`, and `forward_paged`) into `DecoderLayer._ffn` / `MoEFFN.forward(x, positions=...)` and compute `base = positions` for `routing_mode="uniform"` instead of `torch.arange(num_tokens)`. This makes expert assignment invariant across no-cache recomputation, single-token KV decode, speculative verification, chunked prefill, prefix cache hits, and continuous batching, while also cycling across all experts during sequential single-token decode. (Note: `tests/test_infer_engine.py:791-800` tests `mean_active_experts_ratio()` with shape `(8, 1)` at `start_pos=0`; either supply distinct positions/sequence tokens in that test, mix in exact integer `input_ids` alongside `positions`, or—if batch-local round-robin is strictly intended for single-step bandwidth microbenchmarks—explicitly reject `routing_mode == "uniform"` with `ValueError` in `speculative_generate`, `ContinuousBatchingEngine`, and KV-cached multi-step decode.)

Not tested (read-only shared worktree).

## Bug 20: `_compute_step_outputs` Advances Seeded Per-Sequence PRNG on Non-Emitting Chunks, Breaking Chunked-Prefill and Group Seed Parity

**Conditions** · Affects seeded stochastic runs under chunked prefill or recompute preemption; greedy decoding is unaffected

**Location**: `src/infer_engine/scheduler.py:339-348`, `src/infer_engine/scheduler.py:650-662`

### Impact

Callers using seeded stochastic sampling (`temperature > 0.0`, `seed != None`) receive silently diverged token sequences (`SequenceRequest.generated_ids` and corresponding `token_logprobs`) whenever a request undergoes at least one non-emitting chunk. Specifically:

1. **Chunked prefill parity breaks**: Submitting the same seeded prompt under `max_num_batched_tokens < len(prompt_ids)` (or whenever concurrent traffic consumes part of `token_budget` and splits prefill) produces a completely different token stream than full prefill, for both `top_p < 1.0` and `top_p == 1.0`.
2. **Shared-prefill group symmetry breaks**: Under `add_group_request(..., seeds=[s, s, ...])` with chunked prefill, the leader (`group.requests[0]`) diverges from all sibling children (`group.requests[1:]`) even though all members share the same prompt, temperature, `top_p`, and seed (while children match each other and the full-prefill reference).
3. **Recompute preemption parity breaks**: Under `preemption_mode="recompute"`, a seeded request that is preempted and replayed across multiple chunks (`len(all_tokens) > max_num_batched_tokens`, or budget-split replay) diverges permanently starting at the very first token emitted after replay, whereas `preemption_mode="swap"` and non-preempted runs match.

The divergence is permanent for the remainder of the request's generation; no downstream mechanism restores or compensates the shifted PRNG state. Greedy decoding (`temperature == 0.0`) is unaffected because `torch.argmax` does not touch `torch.Generator`.

### Trigger scenario

All three paths trigger deterministically on CPU through the public API (`ContinuousBatchingEngine`, `SequenceRequest`, `add_request`, `add_group_request`, `step`, `run_until_complete`):

1. **Chunked prefill**:
   1. Construct `ContinuousBatchingEngine(model, kv, max_num_batched_tokens=8)`.
   2. Enqueue a `SequenceRequest` with `len(prompt_ids) = 19`, `max_new_tokens = 8`, `temperature = 0.8`, `top_p = 0.9` (or `1.0`), `seed = 1234`.
   3. Call `run_until_complete()`. Steps 1 and 2 process non-emitting prompt chunks (`8` and `8` tokens, `num_computed_tokens < 19`), advancing `_generators[0]` twice before step 3 emits token 0.
2. **Shared-prefill group with chunked prefill**:
   1. Construct `ContinuousBatchingEngine(model, kv, max_num_batched_tokens=8)`.
   2. Call `add_group_request(prompt_ids=prompt, n=3, max_new_tokens=8, temperature=0.8, top_p=0.9, seeds=[1234, 1234, 1234])` where `len(prompt) = 19`.
   3. Call `run_until_complete()`. Only the leader executes the two non-emitting prefill chunks and advances its generator twice; on prefill completion, the two children are forked with freshly seeded generators and match full prefill while the leader diverges.
3. **Recompute preemption replay (unchunked initial prefill)**:
   1. Construct `ContinuousBatchingEngine(model, kv, max_num_batched_tokens=14, max_running_seqs=3, preemption_mode="recompute")` with `num_blocks = 6`, `block_size = 8`.
   2. Stagger three seeded requests (`len(prompt_ids) = 12 <= 14`, `max_new_tokens = 10`, `temperature = 0.8`, `top_p = 0.9`, `seeds = [101, 202, 303]`) over steps 1–3 so every request completes initial prefill in a single emitting chunk.
   3. Call `run_until_complete()`. Memory pressure preempts `seq_id=2` after 3 emitted tokens (`total_len = 15 > 14`); its recompute replay runs in 2 chunks (`14` + `1`), advancing its PRNG once on the non-emitting first replay chunk and diverging from token index 3 onward.

### Root cause

In `src/infer_engine/scheduler.py` (clean snapshot `HEAD` `f050d38b` line numbers; identical logic at lines `400-409` and `973-986` in the instrumented checkout):

- `ContinuousBatchingEngine._get_generator` (`src/infer_engine/scheduler.py:249-257`) caches a per-sequence `torch.Generator` in `self._generators[req.seq_id]` seeded with `req.seed`. `_preempt_one` does not clear it, and it persists until the sequence finishes or aborts.
- `ContinuousBatchingEngine.step()` Phase 4 (`src/infer_engine/scheduler.py:597-599`) passes the entire `scheduled` list (both emitting and non-emitting chunks) to `self._compute_step_outputs(last_logits, scheduled, device)`.
- `ContinuousBatchingEngine._compute_step_outputs` (`src/infer_engine/scheduler.py:339-348`) calls `_sample_single_from_log_probs(log_probs[idx], req.temperature, req.top_p, self._get_generator(req, device))` unconditionally for every entry in `scheduled` whenever `not all_greedy`. For any request with `temperature > 0.0`, `_sample_single_from_log_probs` (`src/infer_engine/scheduler.py:103-121`) invokes `torch.multinomial(..., num_samples=1, generator=generator)`, mutating the generator's PRNG state.
- Only later in Phase 5 (`src/infer_engine/scheduler.py:650-662`) does `step()` check `if req.num_computed_tokens == req.total_len:` before calling `_emit_and_maybe_abort`. For intermediate prefill chunks and intermediate recompute-replay chunks (`req.num_computed_tokens < req.total_len`), the sampled `next_tok` is discarded, but the extra PRNG consumption is never prevented or rolled back.
- For `SequenceGroup` (`src/infer_engine/scheduler.py:625-647`), children are never present in `scheduled` during the leader's intermediate prefill chunks, so each child's generator is initialized fresh at `req.seed` when prefill finishes, whereas the leader's generator has already been stepped once per non-emitting prefill chunk.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 4/4 |

- **Test file**: `repro/test_bugCR-D-20_prng_advance_non_emitting_chunks.py`
- **Method**: Level 0 (`Public API`), no source modifications, no timing hooks, no state injection.
- **Exact command**:
```bash
timeout -k 10s 2m env PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 labs/llm-system/engine/.venv/bin/python repro/test_bugCR-D-20_prng_advance_non_emitting_chunks.py < /dev/null 2>&1 | tee confirmation/CR-D-20/repro.log
```
- **Decisive verbatim output** (from `confirmation/CR-D-20/repro.log`):
```text
=== Scenario 1: Chunked prefill vs full prefill (seeded stochastic) ===
[Control] Greedy full  (budget=64): [145, 2, 94, 70, 70, 70, 164, 146]
[Control] Greedy chunk (budget=8) : [145, 2, 94, 70, 70, 70, 164, 146]
top_p=0.9 full  (budget=64, 0 non-emitting chunks): [198, 115, 240, 126, 223, 242, 92, 62]
top_p=0.9 chunk (budget=8,  2 non-emitting chunks): [127, 208, 245, 16, 219, 3, 54, 115]
top_p=0.9 parity_broken=True
top_p=1.0 full  (budget=64, 0 non-emitting chunks): [80, 0, 167, 24, 87, 191, 129, 72]
top_p=1.0 chunk (budget=8,  2 non-emitting chunks): [71, 255, 253, 16, 190, 72, 191, 97]
top_p=1.0 parity_broken=True

=== Scenario 2: add_group_request with chunked prefill & identical seeds ===
[Control] Group full (budget=64) leader=[198, 115, 240, 126, 223, 242, 92, 62]
[Control] Group full (budget=64) child1=[198, 115, 240, 126, 223, 242, 92, 62]
[Control] Group full (budget=64) child2=[198, 115, 240, 126, 223, 242, 92, 62]
Group chunk (budget=8) leader=[127, 208, 245, 16, 219, 3, 54, 115]
Group chunk (budget=8) child1=[198, 115, 240, 126, 223, 242, 92, 62]
Group chunk (budget=8) child2=[198, 115, 240, 126, 223, 242, 92, 62]
children_match_full_ref=True, leader_diverges_from_children=True

=== Scenario 3: Recompute preemption replay vs swap & non-preempted ===
[Control] Greedy recompute preemptions=1, parity_ok=True
[Control] Seeded swap preemptions=1, parity_ok=True
Seeded recompute total_preemptions=1
  seq_id=0 preempt_count=0 match_ref=True got=[191, 136, 70, 207, 133, 201, 239, 31, 91, 140] ref=[191, 136, 70, 207, 133, 201, 239, 31, 91, 140]
  seq_id=1 preempt_count=0 match_ref=True got=[101, 84, 243, 186, 82, 18, 205, 164, 180, 9] ref=[101, 84, 243, 186, 82, 18, 205, 164, 180, 9]
  seq_id=2 preempt_count=1 match_ref=False got=[195, 158, 184, 145, 255, 159, 196, 170, 158, 161] ref=[195, 158, 184, 80, 214, 91, 74, 26, 30, 178]
recompute_diverged_seq_ids=[2]

OVERALL_BUG_REPRODUCED=True
```
- **Observed vs expected**:
  - Scenario 1: Expected `chunk == full` (`[198, 115, 240, 126, 223, 242, 92, 62]` for `top_p=0.9`, `[80, 0, 167, 24, 87, 191, 129, 72]` for `top_p=1.0`); observed diverged sequences `[127, 208, 245, 16, 219, 3, 54, 115]` and `[71, 255, 253, 16, 190, 72, 191, 97]`.
  - Scenario 2: Expected `leader == child1 == child2 == [198, 115, 240, 126, 223, 242, 92, 62]`; observed `child1 == child2 == [198, ...]` while `leader` emitted `[127, 208, 245, 16, 219, 3, 54, 115]`.
  - Scenario 3: Expected `seq_id=2` after recompute preemption to match `ref=[195, 158, 184, 80, 214, 91, 74, 26, 30, 178]`; observed exact match for the 3 pre-preemption tokens `[195, 158, 184]` followed by divergence `[145, 255, 159, 196, 170, 158, 161]` immediately after the 1 non-emitting replay chunk.
- **Negative controls (separate from affected-code trials)**:
  - Greedy chunked prefill (`budget=8`) matched greedy full prefill (`budget=64`).
  - Full-prefill `add_group_request` (`budget=64`, identical seeds) matched across leader and both children.
  - Greedy recompute preemption and seeded `preemption_mode="swap"` matched the non-preempted reference across all three sequences.
  - A 3-trial repeat run of the reproduction script produced `TRIALS_REPRODUCED=3/3` (4/4 including the logged run).

### Suggested fix

Only invoke `_sample_single_from_log_probs` (and `_get_generator`) for entries in `scheduled` that will actually emit a token in Phase 5 — i.e., entries satisfying `past_len + len(new_tokens) == req.total_len` (note that for forked children passed from Phase 5 with `child_sched = [(child, [], req.num_computed_tokens)]`, `past_len + len(new_tokens) == len(prompt_ids) == child.total_len` also holds).

Concretely, in `ContinuousBatchingEngine._compute_step_outputs` (`src/infer_engine/scheduler.py:339-348`), gate sampling per entry on `past_len + len(new_tokens) == req.total_len`, returning a dummy scalar tensor (e.g. `torch.zeros((), device=device, dtype=torch.long)`) for non-emitting chunks — or filter `last_logits` / `scheduled` down to emitting indices before calling `_compute_step_outputs` (matching the `[num_emit, vocab_size]` design in `PHASE3_ROADMAP.md:92`) and scatter results back in Phase 5.

**Not tested**: The shared checkout is read-only; no source patch was applied or tested in-tree.

## Bug 21: `_validate_request` Fails to Reject `temperature=float("nan")`, Silently Sampling at `T=1.0`

**Conditions** · Triggered only when callers submit a not-a-number temperature to batch request entry points

**Location**: `src/infer_engine/scheduler.py:176`

### Impact

When a caller submits a request with `temperature=float("nan")` through `ContinuousBatchingEngine.add_request` or `ContinuousBatchingEngine.add_group_request`, the engine silently accepts the invalid parameter instead of raising `ValueError`. During decoding, no error or warning occurs; the request completes normally with `finish_reason="max_tokens"`, returning stochastically sampled tokens and token-level telemetry (`token_logprobs`, `token_entropies`, `token_topk_logprobs`) computed as if `temperature=1.0` had been requested. Because `NaN` is replaced with `1.0` before entering PyTorch tensor math, downstream execution never catches or recovers from the invalid input, permanently returning silent `T=1.0` results to the caller.

### Trigger scenario

1. Create a `MiniLLM`, a `PagedKVCache`, and a `ContinuousBatchingEngine(model, kv)` (default CPU or GPU configuration).
2. Submit a request with `temperature=float("nan")` via either public entry point:
   - `engine.add_request(SequenceRequest(seq_id=0, prompt_ids=[1, 2, 3, 4, 5, 6], max_new_tokens=8, temperature=float("nan"), top_p=1.0, seed=100, record_token_metrics=True))` (same with `top_p=0.9`), or
   - `engine.add_group_request([1, 2, 3, 4, 5, 6], n=2, max_new_tokens=8, temperature=float("nan"), top_p=1.0, seeds=[200, 201], record_token_metrics=True)`.
3. Run `engine.run_until_complete()`.
4. Compare the resulting `generated_ids`, `finish_reason`, `token_logprobs`, and `token_entropies` against an identical request run with `temperature=1.0` (and against greedy `temperature=0.0`).

### Root cause

In `ContinuousBatchingEngine._validate_request` (`src/infer_engine/scheduler.py:181-182`; `src/infer_engine/scheduler.py:176-177` in clean `HEAD` commit `f050d38`), `temperature` is validated with a negative inequality:

```python
if req.temperature < 0.0 or not (0.0 < req.top_p <= 1.0):
    raise ValueError("temperature must be >= 0 and top_p in (0, 1]")
```

Because IEEE 754 ordered comparisons with `NaN` always return `False`, `float("nan") < 0.0` evaluates to `False` and bypasses validation — even though `float("nan") >= 0.0` is also `False` and violates the stated contract. (By contrast, `top_p=float("nan")` is rejected on the same line because `not (0.0 < req.top_p <= 1.0)` negates the `False` range check.)

Once admitted, three downstream checks in `src/infer_engine/scheduler.py` compound the bypass:

1. In `_compute_step_outputs` (`src/infer_engine/scheduler.py:323` in `HEAD` / `src/infer_engine/scheduler.py:384`): `all_greedy = all(req.temperature <= 0.0 for req, _, _ in scheduled)` evaluates to `False`, routing the step into the sampling path.
2. In `_compute_step_outputs` (`src/infer_engine/scheduler.py:329-334` in `HEAD` / `src/infer_engine/scheduler.py:390-395`): `[req.temperature if req.temperature > 0.0 else 1.0 for req, _, _ in scheduled]` evaluates `float("nan") > 0.0` as `False` and substitutes `1.0` into `temps`, producing finite `T=1.0` `log_probs` so PyTorch never sees `NaN`.
3. In `_sample_single_from_log_probs` (`src/infer_engine/scheduler.py:109-120` in `HEAD` / `src/infer_engine/scheduler.py:110-121`): `if temperature <= 0.0:` evaluates to `False`, so the function calls `torch.multinomial(...)` and stochastically samples from the `T=1.0` distribution.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test file**: `repro/test_bugCR-D-21_nan_temperature.py`
- **Method**: Level 0 (`Public API`), unmodified source in `shared-worktree` (no timing hooks, state injection, or source patches).
- **Exact command**:
```bash
timeout -k 10s 60s env OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=confirmation/shared-worktree/src \
  labs/llm-system/engine/.venv/bin/python \
  repro/test_bugCR-D-21_nan_temperature.py < /dev/null 2>&1 \
  | tee repro/CR-D-21.log; exit ${PIPESTATUS[0]}
```
- **Decisive verbatim output** (exit code `0`):
```text
[CONTROL-PASS] temperature=-0.1 rejected with ValueError: temperature must be >= 0 and top_p in (0, 1]
[CONTROL-PASS] top_p=NaN rejected with ValueError: temperature must be >= 0 and top_p in (0, 1]
[BASELINE] greedy (T=0.0) tokens=[164, 47, 212, 134, 164, 226, 134, 199]
[TRIAL 1] add_request(T=nan, top_p=1.0, seed=100): accepted=True finish_reason=max_tokens tokens=[37, 134, 125, 213, 232, 92, 186, 158] matches_T1=True matches_T1_metrics=True differs_from_greedy=True
[TRIAL 2] add_request(T=nan, top_p=1.0, seed=101): accepted=True finish_reason=max_tokens tokens=[77, 136, 34, 133, 117, 10, 27, 145] matches_T1=True matches_T1_metrics=True differs_from_greedy=True
[TRIAL 3] add_request(T=nan, top_p=1.0, seed=102): accepted=True finish_reason=max_tokens tokens=[246, 65, 112, 177, 134, 86, 16, 164] matches_T1=True matches_T1_metrics=True differs_from_greedy=True
[TRIAL 4] add_request(T=nan, top_p=0.9, seed=103): accepted=True finish_reason=max_tokens tokens=[116, 38, 155, 89, 15, 27, 91, 63] matches_T1=True matches_T1_metrics=True differs_from_greedy=True
[TRIAL 5] add_request(T=nan, top_p=0.9, seed=104): accepted=True finish_reason=max_tokens tokens=[40, 239, 227, 94, 166, 89, 112, 61] matches_T1=True matches_T1_metrics=True differs_from_greedy=True
[STOCHASTICITY] distinct T=nan outputs across seeds (top_p=1.0): True
[GROUP] add_group_request(n=2, T=nan, seeds=[200, 201]): accepted=True leader_tokens=[56, 0, 224, 53, 23, 164, 34, 164] child_tokens=[234, 215, 57, 82, 212, 216, 169, 186] matches_T1_group=True leader_child_diverge=True
[SUMMARY] Public API add_request reproduced=5/5 add_group_request_reproduced=True
BUG REPRODUCED: temperature=float('nan') bypassed _validate_request and silently sampled at T=1.0
```
- **Observed vs. expected**:
  - **Observed**: Both `add_request` (5/5 trials across `top_p=1.0` and `top_p=0.9`) and `add_group_request` (`n=2`, leader and forked child) accept `temperature=float("nan")`, complete with `finish_reason="max_tokens"`, produce tokens and token metrics identical to `temperature=1.0`, differ from greedy (`T=0.0`), and vary across seeds.
  - **Expected**: Both `add_request` and `add_group_request` reject `temperature=float("nan")` in `_validate_request` with `ValueError("temperature must be >= 0 and top_p in (0, 1]")`, matching the rejection of `temperature=-0.1` and `top_p=float("nan")`.
- **Negative controls** (reported separately from the trial count above): In the same run, `add_request` with `temperature=-0.1` and with `top_p=float("nan")` both raised `ValueError: temperature must be >= 0 and top_p in (0, 1]`.

### Suggested fix

Import `math` in `src/infer_engine/scheduler.py` and reject non-finite or negative `temperature` in `ContinuousBatchingEngine._validate_request` (also rejecting `+inf`, which currently bypasses `< 0.0` as well):

```python
if not (math.isfinite(req.temperature) and req.temperature >= 0.0) or not (0.0 < req.top_p <= 1.0):
    raise ValueError("temperature must be finite and >= 0, and top_p in (0, 1]")
```

(At minimum, `not (req.temperature >= 0.0)` rejects `NaN`, while `math.isfinite(req.temperature) and req.temperature >= 0.0` rejects both `NaN` and `+inf`.) This fix was not tested in-tree because `shared-worktree` is a read-only checkout.

## Bug 22: `speculative_generate` Lacks Input Validation for Negative `temperature` and Mismatched `vocab_size`

**Conditions** · Triggered only by invalid temperature values or target and draft models with different vocabulary sizes

**Location**: `src/infer_engine/speculative.py:76-79,122`

### Impact

Callers invoking `speculative_generate` with invalid sampling temperatures or incompatible target/draft vocabularies do not receive an upfront `ValueError`:

- **Negative `temperature` (e.g., `-0.5`) or `-inf`**: silently falls back to deterministic greedy decoding and returns a normal `SpeculativeResult`, hiding caller configuration bugs and violating the documented `temperature == 0` (greedy) / `temperature > 0` (sampling) contract.
- **`+inf` `temperature`**: silently runs uniform random sampling across the vocabulary instead of raising `ValueError`.
- **`NaN` `temperature`**: allocates both `StaticKVCache` instances and executes full prompt prefill on both `target_model` and `draft_model` before crashing late in `torch.multinomial` with `RuntimeError`.
- **Mismatched `target_model.cfg.vocab_size != draft_model.cfg.vocab_size`**: allocates KV caches and runs prefill/drafting before either crashing mid-generation with a tensor shape mismatch `RuntimeError` inside `sample_residual_distribution` (sampling mode) or an `IndexError` inside `nn.Embedding` (`embed_tokens`), or silently returning generated IDs across incompatible vocabularies when emitted token IDs happen to remain below `min(target_vocab, draft_vocab)` (which also invalidates rejection-sampling losslessness in sampling mode because `p_target` and `p_draft` normalize over different supports).

The defect is permanent for the call: no outer wrapper or downstream mechanism corrects or rejects these inputs.

### Trigger scenario

Using standard `MiniLLM` instances constructed from `ModelConfig` on CPU (or any device), call the public function `infer_engine.speculative.speculative_generate`:

1. **Negative / infinite `temperature`**: call `speculative_generate(target_v64, draft_v64, [1, 2, 3, 4], max_new_tokens=6, gamma=2, temperature=-0.5)` (or `float("-inf")`, `float("inf")`).
2. **`NaN` `temperature`**: call `speculative_generate(target_v64, draft_v64, [1, 2, 3, 4], max_new_tokens=6, gamma=2, temperature=float("nan"))`.
3. **Mismatched `vocab_size` (sampling shape mismatch)**: construct `target_v32` (`vocab_size=32`) and `draft_v64` (`vocab_size=64`) and call `speculative_generate(target_v32, draft_v64, [1, 2, 3, 4], max_new_tokens=8, gamma=4, temperature=0.8, seed=28)`.
4. **Mismatched `vocab_size` (embedding OOB or silent completion)**: construct models with `vocab_size=64` vs `32` (or `32` vs `128`) and call `speculative_generate(..., temperature=0.0)`.

### Root cause

In `src/infer_engine/speculative.py:77-80` (`HEAD` lines 76–79), entry validation checks only prompt emptiness, `max_new_tokens`, and gamma bounds:

```python
    if not prompt_ids or max_new_tokens < 1:
        raise ValueError("prompt_ids must be non-empty and max_new_tokens >= 1")
    if gamma < 1 or min_gamma < 1 or max_gamma < min_gamma:
        raise ValueError("Invalid gamma / min_gamma / max_gamma configuration")
```

It omits validation that `math.isfinite(temperature) and temperature >= 0.0` and that `target_model.cfg.vocab_size == draft_model.cfg.vocab_size`. Downstream:

- Sampling branches at `HEAD` lines 122, 154, 193, 217 (instrumented checkout lines 130, 194, 281, 332) test `if temperature <= 0.0:`. Negative finite values and `-inf` satisfy `<= 0.0` and silently select greedy `argmax`; `nan` and `+inf` fail `<= 0.0` and enter the `logits / temperature` softmax path, causing `nan` to crash later at `torch.multinomial` (`HEAD` line 126 / instrumented line 134) after both prefills complete, and `+inf` to divide logits to zero and sample uniformly.
- Because `target_model.cfg.vocab_size` and `draft_model.cfg.vocab_size` are never compared, both `MiniLLM` instances (`embed_tokens = nn.Embedding(cfg.vocab_size, cfg.hidden_size)` and `lm_head = nn.Linear(cfg.hidden_size, cfg.vocab_size, bias=False)` in `src/infer_engine/model.py:534-537`) execute prefill and drafting with incompatible logit dimensions. On the first rejected draft token in sampling mode, `sample_residual_distribution` (`src/infer_engine/speculative.py:48`) computes `p_target - p_draft` and fails with a tensor size mismatch `RuntimeError`. Whenever either model emits a token ID `>=` the other model's `vocab_size`, `MiniLLM.forward_dense` (`src/infer_engine/model.py:586`) fails late in `self.embed_tokens(input_ids)` with `IndexError`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 8/8 |

- **Test path**: `repro/test_bugCR-D-22_speculative_input_validation.py`
- **Escalation level**: Level 0 (`Public API`)
- **Source modifications**: None (ran read-only against the target checkout)
- **Exact command**:
```bash
timeout -k 10s 2m env PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 \
  PYTHONPATH=confirmation/shared-worktree/src \
  labs/llm-system/engine/.venv/bin/python \
  repro/test_bugCR-D-22_speculative_input_validation.py < /dev/null
```

**Decisive verbatim output** (full log in `confirmation/CR-D-22/repro.log`):

```text
=== CASE 1A: speculative_generate(..., temperature=-0.5) ===
TRIGGERED (silent greedy fallback instead of ValueError): generated_ids=[11, 30, 21, 49, 61, 14], matches_greedy=True, target_calls=6, draft_calls=10

=== CASE 1B: speculative_generate(..., temperature=float('-inf')) ===
TRIGGERED (silent greedy fallback for -inf): generated_ids=[11, 30, 21, 49, 61, 14], matches_greedy=True

=== CASE 1C: speculative_generate(..., temperature=float('inf')) ===
TRIGGERED (silent uniform sampling for +inf): generated_ids=[25, 5, 15, 42, 8, 35], target_calls=3

=== CASE 2: speculative_generate(..., temperature=float('nan')) ===
TRIGGERED (late RuntimeError after prefill instead of upfront ValueError): RuntimeError: probability tensor contains either `inf`, `nan` or element < 0
    File "confirmation/shared-worktree/src/infer_engine/speculative.py", line 134, in speculative_generate
      first_tok = int(torch.multinomial(probs, num_samples=1, generator=gen).item())
  RuntimeError: probability tensor contains either `inf`, `nan` or element < 0

=== CASE 3A: mismatched vocab_size (target=32, draft=64, temperature=0.8) -> sample_residual_distribution ===
TRIGGERED (seed=28, late tensor shape mismatch inside sample_residual_distribution): RuntimeError: The size of tensor a (32) must match the size of tensor b (64) at non-singleton dimension 0
    File "confirmation/shared-worktree/src/infer_engine/speculative.py", line 296, in speculative_generate
      bonus_token = sample_residual_distribution(p_t, p_d, generator=gen)
    File "confirmation/shared-worktree/src/infer_engine/speculative.py", line 48, in sample_residual_distribution
      diff = torch.clamp(p_target - p_draft, min=0.0)
  RuntimeError: The size of tensor a (32) must match the size of tensor b (64) at non-singleton dimension 0

=== CASE 3B: mismatched vocab_size (target=64, draft=32, temperature=0.0) -> embed_tokens IndexError ===
TRIGGERED (model_seed=100, late IndexError inside draft_model.embed_tokens): IndexError: index out of range in self

=== CASE 3C: mismatched vocab_size (target=32, draft=128, temperature=0.0) -> target embed_tokens IndexError ===
TRIGGERED (model_seed=200, late IndexError inside target_model.embed_tokens): IndexError: index out of range in self

=== CASE 3D: mismatched vocab_size silently succeeding (temperature=0.0) ===
TRIGGERED (model_seed=313, mismatched vocab_size 64 vs 32 silently succeeded): generated_ids=[8, 11, 20, 8]

SUMMARY: 8/8 missing-validation failure modes reproduced (Level 0 Public API).
```

- **Observed vs expected**: All 8 invalid-input cases bypassed entry validation (silently returning `SpeculativeResult` or failing late inside `torch.multinomial`, `sample_residual_distribution`, or `embed_tokens` after KV allocation and prefill/drafting). Expected behavior is raising `ValueError` immediately at `speculative_generate` entry before allocating KV caches or executing model forward passes.
- **Control**: Calling the sibling public API `ContinuousBatchingEngine.add_request` with `temperature=-0.5` in the same run raised `ValueError` immediately:
  ```text
  === CONTROL: ContinuousBatchingEngine.add_request(temperature=-0.5) ===
  EXPECTED_CONTROL: ValueError raised upfront: temperature must be >= 0 and top_p in (0, 1]
  ```

### Suggested fix

Add upfront input validation in `speculative_generate` right after the existing gamma check (`src/infer_engine/speculative.py:77-80`, `HEAD` lines 76–79):

```python
    if not math.isfinite(temperature) or temperature < 0.0:
        raise ValueError("temperature must be finite and >= 0")
    if target_model.cfg.vocab_size != draft_model.cfg.vocab_size:
        raise ValueError(
            "target_model and draft_model must have matching vocab_size "
            f"({target_model.cfg.vocab_size} != {draft_model.cfg.vocab_size})"
        )
```

(Importing `math` at module top level.) Add unit tests in `tests/test_infer_engine.py` asserting `ValueError` for negative, `NaN`, and `±inf` temperatures as well as mismatched `vocab_size`.

- **Tested**: Not tested (target checkout is a read-only shared worktree).

