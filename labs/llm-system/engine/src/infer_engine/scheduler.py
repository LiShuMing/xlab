"""M2.3, M3.2, M3.4 & M3.5: Continuous Batching, Telemetry, Group Rollout & CoT Scheduling.

Models a vLLM-style iteration-level serving loop upgraded for Reasoning & RLVR workloads:
  - Queues: Waiting -> Running <-> Swapped -> Finished
  - Token budget (`max_num_batched_tokens`) with Chunked Prefill & pluggable scheduling policies
    (`fifo`, `sjf`, `decode_priority`) for Mixed Short/Long CoT workloads
  - Native sampling (`temperature`, `top_p`, `seed`) + GPU-fused `logprob` / `entropy` /
    `topk_conf` telemetry with single host transfer and generation-time confidence early abort
  - Immediate RadixPrefixCache insertion on `is_prefill_done`, true tail-block COW, and
    `add_group_request` / `SequenceGroup` shared-prefill parallel Pass@k & GRPO rollout
"""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field

import torch
import torch.nn.functional as F

from infer_engine.device import synchronize
from infer_engine.model import MiniLLM, PagedSequenceBatchItem
from infer_engine.paged_kv import PagedKVCache, SwapRecord
from infer_engine.prefix_cache import RadixPrefixCache


@dataclass
class SequenceRequest:
    """State of one inference request flowing through the continuous-batching engine."""

    seq_id: int
    prompt_ids: list[int]
    max_new_tokens: int
    arrival_step: int = 0
    # M3.2: Native sampling & GPU-fused telemetry + generation-time confidence early abort
    temperature: float = 0.0
    top_p: float = 1.0
    seed: int | None = None
    eos_token_id: int | None = None
    record_token_metrics: bool = False
    conf_top_k: int = 5
    min_step_conf_threshold: float | None = None
    conf_window_size: int = 16
    aborted_reason: str | None = None
    finish_reason: str | None = None

    generated_ids: list[int] = field(default_factory=list)
    token_logprobs: list[float] = field(default_factory=list)
    token_entropies: list[float] = field(default_factory=list)
    token_topk_logprobs: list[float] = field(default_factory=list)

    # Number of tokens (prompt + generated) whose KV has already been computed & stored
    num_computed_tokens: int = 0
    # Timing metrics recorded in wall-clock ms
    arrival_time_s: float = 0.0
    first_token_time_s: float = 0.0
    finish_time_s: float = 0.0
    itl_ms: list[float] = field(default_factory=list)
    last_token_time_s: float = 0.0
    preempt_count: int = 0
    prefix_hit_tokens: int = 0
    # M3.4: Immediate RadixCache guard & shared-prefill group children
    prefix_cached: bool = False
    group_id: int | None = None
    group_children: list[SequenceRequest] = field(default_factory=list, repr=False)

    @property
    def all_tokens(self) -> list[int]:
        return self.prompt_ids + self.generated_ids

    @property
    def total_len(self) -> int:
        return len(self.prompt_ids) + len(self.generated_ids)

    @property
    def is_prefill_done(self) -> bool:
        return self.num_computed_tokens >= len(self.prompt_ids)

    @property
    def remaining_tokens(self) -> int:
        if self.is_finished:
            return 0
        total_forward_tokens = len(self.prompt_ids) + self.max_new_tokens - 1
        return max(0, total_forward_tokens - self.num_computed_tokens)

    @property
    def is_finished(self) -> bool:
        return (
            self.aborted_reason is not None
            or self.finish_reason is not None
            or len(self.generated_ids) >= self.max_new_tokens
        )


@dataclass
class SequenceGroup:
    """Group of `n` rollout requests sharing a single prompt prefill via COW `fork_sequence`."""

    group_id: int
    prompt_ids: list[int]
    requests: list[SequenceRequest]


def _sample_single_from_log_probs(
    log_probs_1d: torch.Tensor,
    temperature: float,
    top_p: float,
    generator: torch.Generator | None,
) -> torch.Tensor:
    """Sample a single scalar token index on device from 1-D `log_probs`."""
    if temperature <= 0.0:
        return torch.argmax(log_probs_1d, dim=-1)
    probs = log_probs_1d.exp()
    if 0.0 < top_p < 1.0:
        sorted_probs, sorted_idx = torch.sort(probs, descending=True)
        cumsum = torch.cumsum(sorted_probs, dim=-1)
        remove = (cumsum - sorted_probs) >= top_p
        sorted_probs = sorted_probs.masked_fill(remove, 0.0)
        denom = sorted_probs.sum().clamp_min(1e-12)
        pick = torch.multinomial(sorted_probs / denom, num_samples=1, generator=generator)
        return sorted_idx.gather(0, pick).squeeze(0)
    return torch.multinomial(probs, num_samples=1, generator=generator).squeeze(0)


class ContinuousBatchingEngine:
    """Single-GPU mini-vLLM engine with Paged KV, COW Fork, Telemetry & CoT Scheduling."""

    def __init__(
        self,
        model: MiniLLM,
        paged_kv: PagedKVCache,
        *,
        max_num_batched_tokens: int = 256,
        max_running_seqs: int = 32,
        preemption_mode: str = "recompute",
        prefix_cache: RadixPrefixCache | None = None,
        scheduling_policy: str = "fifo",
    ) -> None:
        if preemption_mode not in ("recompute", "swap"):
            raise ValueError(f"Unsupported preemption_mode: {preemption_mode}")
        if scheduling_policy not in ("fifo", "sjf", "decode_priority"):
            raise ValueError(f"Unsupported scheduling_policy: {scheduling_policy}")
        if max_num_batched_tokens < 1 or max_running_seqs < 1:
            raise ValueError("Token and sequence budgets must be positive")
        self.model = model
        self.paged_kv = paged_kv
        self.manager = paged_kv.manager
        self.max_num_batched_tokens = max_num_batched_tokens
        self.max_running_seqs = max_running_seqs
        self.preemption_mode = preemption_mode
        self.prefix_cache = prefix_cache
        self.scheduling_policy = scheduling_policy

        self.waiting: deque[SequenceRequest] = deque()
        self.running: list[SequenceRequest] = []
        self.swapped: deque[tuple[SequenceRequest, SwapRecord]] = deque()
        self.finished: list[SequenceRequest] = []
        self._generators: dict[int, torch.Generator] = {}
        self._next_seq_id = 0
        self._next_group_id = 0

        self.step_count = 0
        self.total_preemptions = 0
        self.total_swap_out_ms = 0.0
        self.total_swap_in_ms = 0.0
        self.total_recomputed_tokens = 0
        self.total_prefill_tokens = 0
        self.total_generated_tokens = 0
        self.total_aborted_low_conf = 0
        self.peak_used_blocks = 0
        self.step_latencies_ms: list[float] = []

    def _active_seq_ids(self) -> set[int]:
        """Collect all sequence IDs currently tracked across queues, pending groups, and KV tables."""
        active: set[int] = set(self.manager.page_tables.keys())
        for req in self.waiting:
            active.add(req.seq_id)
            for child in req.group_children:
                active.add(child.seq_id)
        for req in self.running:
            active.add(req.seq_id)
            for child in req.group_children:
                active.add(child.seq_id)
        for req, _ in self.swapped:
            active.add(req.seq_id)
            for child in req.group_children:
                active.add(child.seq_id)
        return active

    def _req_seq_slots(self, req: SequenceRequest) -> int:
        """Return running sequence slots needed by `req` and any co-forked group children."""
        return min(1 + len(req.group_children), self.max_running_seqs)

    def _in_flight_seq_slots(self) -> int:
        return sum(self._req_seq_slots(r) for r in self.running)

    def _validate_request(
        self, req: SequenceRequest, *, active_ids: set[int] | None = None
    ) -> None:
        if not req.prompt_ids or req.max_new_tokens < 1:
            raise ValueError("Requests require a nonempty prompt and a positive output budget")
        if req.conf_top_k < 1 or req.conf_window_size < 1:
            raise ValueError("conf_top_k and conf_window_size must be positive")
        if not (math.isfinite(req.temperature) and req.temperature >= 0.0) or not (
            0.0 < req.top_p <= 1.0
        ):
            raise ValueError("temperature must be finite and >= 0, and top_p in (0, 1]")
        # The last output token is returned to the caller without being cached.
        max_cached_tokens = len(req.prompt_ids) + req.max_new_tokens - 1
        if max_cached_tokens > self.model.cfg.max_seq_len:
            raise ValueError(f"Sequence {req.seq_id} exceeds the model context length")
        if max_cached_tokens > self.manager.num_blocks * self.manager.block_size:
            raise MemoryError(f"Sequence {req.seq_id} exceeds the entire KV block pool")
        existing = self._active_seq_ids() if active_ids is None else active_ids
        if req.seq_id in existing:
            raise ValueError(f"Sequence {req.seq_id} is already active")
        seen_children: set[int] = {req.seq_id}
        for child in req.group_children:
            if child.seq_id in existing or child.seq_id in seen_children:
                raise ValueError(f"Sequence {child.seq_id} is already active")
            seen_children.add(child.seq_id)

    def add_request(self, req: SequenceRequest) -> None:
        self._validate_request(req)
        req.arrival_time_s = time.perf_counter()
        max_id = max([req.seq_id, *(c.seq_id for c in req.group_children)])
        self._next_seq_id = max(self._next_seq_id, max_id + 1)
        self.waiting.append(req)

    def add_group_request(
        self,
        prompt_ids: list[int],
        n: int,
        max_new_tokens: int,
        *,
        temperature: float = 0.7,
        top_p: float = 1.0,
        seeds: list[int] | None = None,
        eos_token_id: int | None = None,
        record_token_metrics: bool = False,
        conf_top_k: int = 5,
        min_step_conf_threshold: float | None = None,
        conf_window_size: int = 16,
        base_seq_id: int | None = None,
    ) -> SequenceGroup:
        """Enqueue a shared-prefill group of `n` rollouts (Pass@k / GRPO).

        Only the leader request executes prompt prefill; at the exact step prefill finishes,
        sibling requests fork its page table via COW `fork_sequence` (respecting
        `max_running_seqs`), sharing prompt KV blocks with zero redundant prefill compute.
        """
        if n < 1:
            raise ValueError("Group size n must be >= 1")
        if seeds is not None and len(seeds) != n:
            raise ValueError("seeds length must equal group size n")
        start_id = self._next_seq_id if base_seq_id is None else base_seq_id
        gid = self._next_group_id
        now = time.perf_counter()
        active_ids = self._active_seq_ids()

        reqs: list[SequenceRequest] = []
        for idx in range(n):
            req_seed = None if seeds is None else seeds[idx]
            req = SequenceRequest(
                seq_id=start_id + idx,
                prompt_ids=list(prompt_ids),
                max_new_tokens=max_new_tokens,
                temperature=temperature,
                top_p=top_p,
                seed=req_seed,
                eos_token_id=eos_token_id,
                record_token_metrics=record_token_metrics,
                conf_top_k=conf_top_k,
                min_step_conf_threshold=min_step_conf_threshold,
                conf_window_size=conf_window_size,
                arrival_time_s=now,
                group_id=gid,
            )
            self._validate_request(req, active_ids=active_ids)
            active_ids.add(req.seq_id)
            reqs.append(req)

        self._next_seq_id = max(self._next_seq_id, start_id + n)
        self._next_group_id += 1
        leader = reqs[0]
        leader.group_children = reqs[1:]
        self.waiting.append(leader)
        return SequenceGroup(group_id=gid, prompt_ids=list(prompt_ids), requests=reqs)

    def _get_generator(self, req: SequenceRequest, device: torch.device) -> torch.Generator | None:
        if req.seed is None:
            return None
        gen = self._generators.get(req.seq_id)
        if gen is None or gen.device != device:
            gen = torch.Generator(device=device)
            gen.manual_seed(req.seed)
            self._generators[req.seq_id] = gen
        return gen

    def _ensure_free_blocks(self, needed: int) -> bool:
        """Try to secure `needed` free GPU blocks, evicting unpinned prefix cache only if sufficient."""
        if self.manager.num_free_blocks >= needed:
            return True
        if self.prefix_cache is not None:
            deficit = needed - self.manager.num_free_blocks
            # Avoid destructive partial eviction when even full cache eviction cannot satisfy `needed`.
            if self.prefix_cache.num_evictable_blocks() < deficit:
                return False
            self.prefix_cache.evict(deficit)
        return self.manager.num_free_blocks >= needed

    def _preempt_one(self, victim: SequenceRequest) -> None:
        """Preempt a running sequence via Recompute or CPU Swap."""
        victim.preempt_count += 1
        self.total_preemptions += 1
        if self.preemption_mode == "swap":
            t0 = time.perf_counter()
            rec = self.paged_kv.swap_out_sequence(victim.seq_id)
            synchronize(self.paged_kv.device)
            self.total_swap_out_ms += (time.perf_counter() - t0) * 1000.0
            self.swapped.append((victim, rec))
        else:
            self.total_recomputed_tokens += victim.num_computed_tokens
            self.manager.free_sequence(victim.seq_id)
            victim.num_computed_tokens = 0
            self.waiting.appendleft(victim)

    def _order_running_for_step(self) -> None:
        """Reorder `self.running` according to `scheduling_policy` before token allocation."""
        if self.scheduling_policy == "sjf":
            self.running.sort(key=lambda r: (r.remaining_tokens, r.seq_id))
        elif self.scheduling_policy == "decode_priority":
            # Schedule active decode sequences ahead of continuing chunked prefills.
            self.running.sort(key=lambda r: (0 if r.is_prefill_done else 1, r.seq_id))

    def _pick_waiting_index(self) -> int:
        if self.scheduling_policy == "sjf":
            best_idx = 0
            best_key = (self.waiting[0].remaining_tokens, self.waiting[0].seq_id)
            for idx in range(1, len(self.waiting)):
                cand = self.waiting[idx]
                key = (cand.remaining_tokens, cand.seq_id)
                if key < best_key:
                    best_key = key
                    best_idx = idx
            return best_idx
        return 0

    def _pop_waiting_at(self, idx: int) -> SequenceRequest:
        if idx == 0:
            return self.waiting.popleft()
        item = self.waiting[idx]
        del self.waiting[idx]
        return item

    def _blocks_needed_for_running(
        self,
        req: SequenceRequest,
        chunk_len: int,
        planned_cow_dec: dict[int, int],
    ) -> tuple[int, int | None]:
        """Return `(blocks_needed, cow_tail_bid)` accounting for planned Phase-4 COW decrements."""
        if chunk_len <= 0:
            return 0, None
        cur_len = self.manager.seq_lens.get(req.seq_id, 0)
        table = self.manager.page_tables.get(req.seq_id, [])
        cur_blocks = len(table)
        tail_bid: int | None = (
            table[-1] if (cur_len % self.manager.block_size != 0 and cur_blocks > 0) else None
        )
        adj = planned_cow_dec.get(tail_bid, 0) if tail_bid is not None else 0
        needed = self.manager.blocks_needed_for_append(
            req.seq_id, chunk_len, tail_refcount_adjustment=adj
        )
        cow_tail = (
            tail_bid
            if (tail_bid is not None and (self.manager.refcounts[tail_bid] - adj) > 1)
            else None
        )
        return needed, cow_tail

    def _recompute_scheduled_reservations(
        self,
        scheduled: list[tuple[SequenceRequest, list[int], int]],
    ) -> tuple[int, dict[int, int]]:
        """Recompute `(reserved_blocks, planned_cow_dec)` after preemption mutates refcounts."""
        reserved = 0
        planned_cow_dec: dict[int, int] = {}
        for s_req, s_toks, _ in scheduled:
            need, cow_bid = self._blocks_needed_for_running(s_req, len(s_toks), planned_cow_dec)
            reserved += need
            if cow_bid is not None:
                planned_cow_dec[cow_bid] = planned_cow_dec.get(cow_bid, 0) + 1
        return reserved, planned_cow_dec

    def _compute_step_outputs(
        self,
        last_logits: torch.Tensor,
        scheduled: list[tuple[SequenceRequest, list[int], int]],
        device: torch.device,
    ) -> tuple[list[int], list[float] | None, list[float] | None, list[float] | None]:
        """Compute next tokens and optional fused GPU telemetry with one host sync.

        Non-emitting intermediate chunks (`past_len + len(new_tokens) < req.total_len`)
        never sample or advance per-sequence PRNG state.
        """
        will_emit = [
            past_len + len(new_tokens) == req.total_len for req, new_tokens, past_len in scheduled
        ]
        if not any(will_emit):
            return [0] * len(scheduled), None, None, None

        needs_telemetry = any(
            emit and (req.record_token_metrics or req.min_step_conf_threshold is not None)
            for emit, (req, _, _) in zip(will_emit, scheduled, strict=True)
        )
        all_greedy = all(
            (not emit) or req.temperature <= 0.0
            for emit, (req, _, _) in zip(will_emit, scheduled, strict=True)
        )

        if not needs_telemetry and all_greedy:
            next_tokens = torch.argmax(last_logits, dim=-1).tolist()
            return next_tokens, None, None, None

        temps = torch.tensor(
            [req.temperature if req.temperature > 0.0 else 1.0 for req, _, _ in scheduled],
            device=device,
            dtype=torch.float32,
        ).unsqueeze(-1)
        logits_f32 = last_logits.float()
        shifted = logits_f32 - logits_f32.max(dim=-1, keepdim=True).values
        log_probs = F.log_softmax(shifted / temps, dim=-1)

        if all_greedy:
            next_tokens_gpu = torch.argmax(last_logits, dim=-1)
        else:
            picked = [
                (
                    _sample_single_from_log_probs(
                        log_probs[idx],
                        req.temperature,
                        req.top_p,
                        self._get_generator(req, device),
                    )
                    if will_emit[idx]
                    else torch.zeros((), device=device, dtype=torch.long)
                )
                for idx, (req, _, _) in enumerate(scheduled)
            ]
            next_tokens_gpu = torch.stack(picked)

        if not needs_telemetry:
            return next_tokens_gpu.tolist(), None, None, None

        selected_lp = log_probs.gather(-1, next_tokens_gpu.unsqueeze(-1)).squeeze(-1)
        entropies = -(log_probs.exp() * log_probs).sum(-1)
        vocab = log_probs.shape[-1]
        k_values = [min(req.conf_top_k, vocab) for req, _, _ in scheduled]
        if len(set(k_values)) == 1:
            topk_mean_lp = log_probs.topk(k_values[0], dim=-1).values.mean(-1)
        else:
            top_all = log_probs.topk(max(k_values), dim=-1).values
            topk_mean_lp = torch.stack(
                [top_all[i, : k_values[i]].mean() for i in range(len(k_values))]
            )

        # Single batched GPU->CPU transfer for tokens + all three telemetry vectors.
        packed = torch.stack(
            [next_tokens_gpu.float(), selected_lp, entropies, topk_mean_lp], dim=0
        ).tolist()
        next_tokens = [int(v) for v in packed[0]]
        return next_tokens, packed[1], packed[2], packed[3]

    def _finalize_finished_request(self, req: SequenceRequest) -> None:
        """Cache deferred prefix blocks (if non-aborted), free KV blocks, and record completion."""
        if self.prefix_cache is not None and not req.prefix_cached and req.aborted_reason is None:
            self.prefix_cache.insert_sequence_blocks(
                req.prompt_ids, self.manager.page_tables[req.seq_id], seq_id=req.seq_id
            )
            req.prefix_cached = True
        self.manager.free_sequence(req.seq_id)
        self._generators.pop(req.seq_id, None)
        self.finished.append(req)

    def _emit_and_maybe_abort(
        self,
        req: SequenceRequest,
        next_tok: int,
        now_s: float,
        sel_lp: float | None,
        ent: float | None,
        topk_lp: float | None,
        *,
        defer_free: bool = False,
    ) -> bool:
        """Append emitted token + metrics; returns True if request finished or aborted."""
        req.generated_ids.append(int(next_tok))
        self.total_generated_tokens += 1
        if len(req.generated_ids) == 1:
            req.first_token_time_s = now_s
            req.last_token_time_s = now_s
        else:
            req.itl_ms.append((now_s - req.last_token_time_s) * 1000.0)
            req.last_token_time_s = now_s

        if (req.record_token_metrics or req.min_step_conf_threshold is not None) and (
            sel_lp is not None and ent is not None and topk_lp is not None
        ):
            req.token_logprobs.append(float(sel_lp))
            req.token_entropies.append(float(ent))
            req.token_topk_logprobs.append(float(topk_lp))

        if req.eos_token_id is not None and int(next_tok) == req.eos_token_id:
            req.finish_reason = "eos"
        elif len(req.generated_ids) >= req.max_new_tokens:
            req.finish_reason = "max_tokens"

        # Generation-time low-confidence early abort (M3.2): free KV immediately, skip prefix cache.
        if (
            req.min_step_conf_threshold is not None
            and not req.is_finished
            and len(req.token_topk_logprobs) > 0
            and len(req.token_topk_logprobs) % req.conf_window_size == 0
        ):
            window = req.token_topk_logprobs[-req.conf_window_size :]
            if (sum(window) / len(window)) < req.min_step_conf_threshold:
                req.aborted_reason = "low_confidence"
                req.finish_reason = "low_confidence"
                req.finish_time_s = now_s
                self.total_aborted_low_conf += 1
                if not defer_free:
                    self._finalize_finished_request(req)
                return True

        if req.is_finished:
            req.finish_time_s = now_s
            if not defer_free:
                self._finalize_finished_request(req)
            return True
        return False

    @torch.no_grad()
    def step(self) -> int:
        """Execute one continuous-batching iteration. Returns total tokens processed."""
        self.step_count += 1
        token_budget = self.max_num_batched_tokens
        reserved_blocks = 0
        planned_cow_dec: dict[int, int] = {}
        preempted_in_phase1 = False
        scheduled: list[tuple[SequenceRequest, list[int], int]] = []  # (req, new_tokens, past_len)

        # 1. Schedule already-running sequences first (decode or continuing chunked prefill).
        self._order_running_for_step()
        i = 0
        while i < len(self.running) and token_budget > 0:
            req = self.running[i]
            all_toks = req.all_tokens
            remaining = len(all_toks) - req.num_computed_tokens
            if remaining <= 0:
                raise RuntimeError(
                    f"Running sequence seq_id={req.seq_id} has no remaining tokens to compute"
                )
            chunk_len = min(remaining, token_budget)

            needed_blocks, cow_tail_bid = self._blocks_needed_for_running(
                req, chunk_len, planned_cow_dec
            )
            while not self._ensure_free_blocks(reserved_blocks + needed_blocks):
                # Preempt lowest-priority running request (tail under current policy) for progress.
                if len(self.running) <= 1:
                    raise MemoryError(
                        f"Single sequence seq_id={req.seq_id} exceeds entire KV block pool!"
                    )
                victim = self.running.pop()
                if any(s_req.seq_id == victim.seq_id for s_req, _, _ in scheduled):
                    new_sched = []
                    for s_req, s_toks, s_past in scheduled:
                        if s_req.seq_id == victim.seq_id:
                            token_budget += len(s_toks)
                        else:
                            new_sched.append((s_req, s_toks, s_past))
                    scheduled = new_sched
                self._preempt_one(victim)
                preempted_in_phase1 = True
                # Refresh scheduled COW reservations and current demand after refcounts drop.
                reserved_blocks, planned_cow_dec = self._recompute_scheduled_reservations(scheduled)
                if i >= len(self.running):
                    break
                needed_blocks, cow_tail_bid = self._blocks_needed_for_running(
                    req, chunk_len, planned_cow_dec
                )
            if i >= len(self.running):
                break

            past_len = req.num_computed_tokens
            new_tokens = all_toks[past_len : past_len + chunk_len]
            scheduled.append((req, new_tokens, past_len))
            reserved_blocks += needed_blocks
            if cow_tail_bid is not None:
                planned_cow_dec[cow_tail_bid] = planned_cow_dec.get(cow_tail_bid, 0) + 1
            token_budget -= chunk_len
            i += 1

        # Skip swap-in and new admissions on steps that performed Phase-1 preemption to prevent
        # same-step recompute thrashing and respect memory pressure.
        if not preempted_in_phase1:
            # 2. Swap back in preempted sequences if blocks and slots allow (priority over waiting).
            while self.swapped and token_budget > 0:
                req, rec = self.swapped[0]
                if self._in_flight_seq_slots() + self._req_seq_slots(req) > self.max_running_seqs:
                    break
                blocks_for_swap = len(rec.layers_kv[0][0])
                all_toks = req.all_tokens
                remaining = len(all_toks) - req.num_computed_tokens
                chunk_len = min(remaining, token_budget)
                cur_cap_tokens = blocks_for_swap * self.manager.block_size
                extra_blocks = max(
                    0,
                    (
                        req.num_computed_tokens
                        + chunk_len
                        - cur_cap_tokens
                        + self.manager.block_size
                        - 1
                    )
                    // self.manager.block_size,
                )
                if not self._ensure_free_blocks(reserved_blocks + blocks_for_swap + extra_blocks):
                    break
                t0 = time.perf_counter()
                self.paged_kv.swap_in_sequence(req.seq_id, rec)
                synchronize(self.paged_kv.device)
                self.total_swap_in_ms += (time.perf_counter() - t0) * 1000.0
                self.swapped.popleft()
                self.running.append(req)
                past_len = req.num_computed_tokens
                new_tokens = all_toks[past_len : past_len + chunk_len]
                scheduled.append((req, new_tokens, past_len))
                reserved_blocks += extra_blocks
                token_budget -= chunk_len

            # 3. Admit waiting requests (blocked while swapped sequences are pending).
            while not self.swapped and self.waiting and token_budget > 0:
                wait_idx = self._pick_waiting_index()
                req = self.waiting[wait_idx]
                if self._in_flight_seq_slots() + self._req_seq_slots(req) > self.max_running_seqs:
                    break
                all_toks = req.all_tokens

                matched_blocks: list[int] = []
                matched_len = 0
                probed_prefix = self.prefix_cache is not None and req.num_computed_tokens == 0
                if probed_prefix and self.prefix_cache is not None:
                    matched_blocks, matched_len = self.prefix_cache.match_prefix(
                        all_toks, record_stats=False
                    )

                remaining = len(all_toks) - matched_len
                chunk_len = min(remaining, token_budget)
                chunk_blocks = (chunk_len + self.manager.block_size - 1) // self.manager.block_size
                # Require full replay blocks for previously recompute-preempted requests while
                # other sequences are running so they do not alternate-step thrash on partial chunks.
                admit_blocks = (
                    (remaining + self.manager.block_size - 1) // self.manager.block_size
                    if (req.preempt_count > 0 and self.running)
                    else chunk_blocks
                )
                # Reserve matched pages before eviction can reclaim them.
                if matched_blocks:
                    self.manager.attach_prefix_blocks(req.seq_id, matched_blocks, matched_len)
                if not self._ensure_free_blocks(reserved_blocks + admit_blocks):
                    if matched_blocks:
                        self.manager.free_sequence(req.seq_id)
                    break

                self._pop_waiting_at(wait_idx)
                if probed_prefix and self.prefix_cache is not None:
                    self.prefix_cache.record_prefix_match(all_toks, len(matched_blocks))
                if matched_blocks:
                    req.num_computed_tokens = matched_len
                    req.prefix_hit_tokens = matched_len

                self.running.append(req)
                past_len = req.num_computed_tokens
                new_tokens = all_toks[past_len : past_len + chunk_len]
                scheduled.append((req, new_tokens, past_len))
                reserved_blocks += chunk_blocks
                token_budget -= chunk_len

        if not scheduled:
            return 0

        # 4. Build flattened token batch & allocate physical KV slots (with tail-block COW).
        flat_input_ids: list[int] = []
        flat_positions: list[int] = []
        flat_block_ids: list[int] = []
        flat_block_offsets: list[int] = []
        batch_items: list[PagedSequenceBatchItem] = []

        cursor = 0
        for req, new_tokens, past_len in scheduled:
            slots = self.paged_kv.allocate_slots_with_cow(req.seq_id, len(new_tokens))
            if past_len < len(req.prompt_ids):
                prompt_part = min(len(new_tokens), len(req.prompt_ids) - past_len)
                self.total_prefill_tokens += prompt_part
            flat_input_ids.extend(new_tokens)
            flat_positions.extend(range(past_len, past_len + len(new_tokens)))
            for bid, off in slots:
                flat_block_ids.append(bid)
                flat_block_offsets.append(off)
            batch_items.append(
                PagedSequenceBatchItem(
                    seq_id=req.seq_id,
                    start_token_idx=cursor,
                    num_new_tokens=len(new_tokens),
                    past_len=past_len,
                )
            )
            cursor += len(new_tokens)

        self.peak_used_blocks = max(self.peak_used_blocks, self.manager.num_used_blocks)

        device = self.paged_kv.device
        last_indices = [item.start_token_idx + item.num_new_tokens - 1 for item in batch_items]
        synchronize(device)
        t_step0 = time.perf_counter()
        last_logits = self.model.forward_paged(
            input_ids_flat=torch.tensor(flat_input_ids, device=device, dtype=torch.long),
            positions_flat=torch.tensor(flat_positions, device=device, dtype=torch.long),
            paged_kv=self.paged_kv,
            block_ids=torch.tensor(flat_block_ids, device=device, dtype=torch.long),
            block_offsets=torch.tensor(flat_block_offsets, device=device, dtype=torch.long),
            batch_items=batch_items,
            last_token_indices=last_indices,
        )
        next_tokens, sel_lps, entropies, topk_lps = self._compute_step_outputs(
            last_logits, scheduled, device
        )
        synchronize(device)
        now_s = time.perf_counter()
        self.step_latencies_ms.append((now_s - t_step0) * 1000.0)

        # 5. Advance sequence states, insert full prefix blocks immediately on prefill completion,
        # fork shared-prefill group children (within `max_running_seqs`), and release finished reqs.
        still_running: list[SequenceRequest] = []
        scheduled_ids = {req.seq_id for req, _, _ in scheduled}
        unscheduled_running_count = sum(1 for r in self.running if r.seq_id not in scheduled_ids)
        for idx, ((req, new_tokens, _), next_tok) in enumerate(
            zip(scheduled, next_tokens, strict=True)
        ):
            req.num_computed_tokens += len(new_tokens)

            # M3.4: Insert completed prompt blocks into RadixPrefixCache immediately on prefill done
            # (deferred for confidence-pruned requests so low-confidence aborts do not pollute cache).
            if (
                req.is_prefill_done
                and not req.prefix_cached
                and self.prefix_cache is not None
                and req.min_step_conf_threshold is None
            ):
                self.prefix_cache.insert_sequence_blocks(
                    req.prompt_ids, self.manager.page_tables[req.seq_id], seq_id=req.seq_id
                )
                req.prefix_cached = True

            # M3.4: Fork shared-prefill group children the instant leader prefill finishes.
            if req.is_prefill_done and req.group_children:
                children = req.group_children
                req.group_children = []
                # Emit leader first with deferred KV release so children can fork if leader
                # finishes on token 1 while exact remaining running slots are known.
                leader_done = False
                if req.num_computed_tokens == req.total_len:
                    leader_done = self._emit_and_maybe_abort(
                        req,
                        next_tok,
                        now_s,
                        None if sel_lps is None else sel_lps[idx],
                        None if entropies is None else entropies[idx],
                        None if topk_lps is None else topk_lps[idx],
                        defer_free=True,
                    )
                    if not leader_done:
                        still_running.append(req)
                else:
                    still_running.append(req)

                remaining_scheduled = len(scheduled) - 1 - idx
                avail_slots = max(
                    0,
                    self.max_running_seqs
                    - (len(still_running) + remaining_scheduled + unscheduled_running_count),
                )
                if all(child.max_new_tokens == 1 for child in children):
                    fork_limit = len(children)
                else:
                    fork_limit = avail_slots
                to_fork = children[:fork_limit]
                overflow = children[fork_limit:]

                if to_fork:
                    child_logits = last_logits[idx].unsqueeze(0).expand(len(to_fork), -1)
                    child_sched = [(child, [], req.num_computed_tokens) for child in to_fork]
                    c_toks, c_lps, c_ents, c_topks = self._compute_step_outputs(
                        child_logits, child_sched, device
                    )
                    for c_idx, child in enumerate(to_fork):
                        self.paged_kv.fork_sequence(req.seq_id, child.seq_id)
                        child.num_computed_tokens = req.num_computed_tokens
                        child.prefix_hit_tokens = len(req.prompt_ids)
                        child.prefix_cached = req.prefix_cached
                        c_done = self._emit_and_maybe_abort(
                            child,
                            c_toks[c_idx],
                            now_s,
                            None if c_lps is None else c_lps[c_idx],
                            None if c_ents is None else c_ents[c_idx],
                            None if c_topks is None else c_topks[c_idx],
                        )
                        if not c_done:
                            still_running.append(child)

                if overflow:
                    overflow_leader = overflow[0]
                    overflow_leader.group_children = overflow[1:]
                    self.waiting.appendleft(overflow_leader)

                if leader_done:
                    self._finalize_finished_request(req)
                continue

            # Recompute can replay already-emitted tokens as well as the prompt.
            if req.num_computed_tokens == req.total_len:
                done = self._emit_and_maybe_abort(
                    req,
                    next_tok,
                    now_s,
                    None if sel_lps is None else sel_lps[idx],
                    None if entropies is None else entropies[idx],
                    None if topk_lps is None else topk_lps[idx],
                )
                if not done:
                    still_running.append(req)
            else:
                still_running.append(req)

        # Keep any running requests that were not scheduled this step due to token budget.
        for req in self.running:
            if req.seq_id not in scheduled_ids:
                still_running.append(req)
        self.running = still_running
        self.peak_used_blocks = max(self.peak_used_blocks, self.manager.num_used_blocks)
        return cursor

    def run_until_complete(self) -> list[SequenceRequest]:
        """Drain all waiting, running, and swapped requests until finished."""
        while self.waiting or self.running or self.swapped:
            if not self.step():
                raise RuntimeError("Scheduler has pending requests but cannot make progress")
        return self.finished
