"""M2.1 - M3.5 GPU benchmark suite for labs/infer-engine (Apple Silicon MPS & NVIDIA CUDA).

Phase 2 Benchmarks:
  - M2.1: Concat KV vs Static KV decode latency (QWEN_0_6B_CONFIG, BF16)
  - M2.2: Static KV vs Paged KV fragmentation & max concurrent capacity on fixed KV budget
  - M2.3a: Chunked Prefill (`max_num_batched_tokens=64`) vs Un-chunked (`2048`) P99 ITL & TTFT
  - M2.3b: Preemption under tight KV pool — Recompute vs CPU Swap
  - M2.4a: Radix Prefix Cache (No Cache vs LRU vs LFU) under shared system prompt + scan burst
  - M2.4b: Speculative Decoding on 0.6B Draft + 4B Target

Phase 3 Benchmarks (Reasoning & RLVR):
  - M3.1: Entropy-Adaptive Dynamic Gamma vs Fixed Gamma under 80/20 entropy CoT & low-accept regimes
  - M3.2: Generation-time Confidence Early-Abort Pruning (32 rollouts, 50% low-confidence branches)
  - M3.3: Static Decode Runner (CUDA Graph / Static MPS) + 4-layer Shallow Draft vs 24-layer Draft
  - M3.4: GRPO / Pass@k Group Rollout (8 prompts x n=16) — Independent vs SequenceGroup + COW Fork
  - M3.5a: Zero-Copy PagedAttention Decode Kernel (Metal MSL / Triton) vs Gather+SDPA (B=1, 8, 16)
  - M3.5b: Mixed Short/Long CoT Scheduling (FIFO vs SJF vs Decode-Priority)
  - M3.5c: Sparse MoE FFN Bandwidth Phase Transition (B=1, 4, 16, 64; Uniform vs Skewed routing)
"""

from __future__ import annotations

import datetime as dt
import json
import os
import random
import statistics
import time
from pathlib import Path
from typing import Any

import torch
from infer_engine.cuda_graph import CUDAGraphDecodeRunner
from infer_engine.device import empty_cache, probe_device_env, resolve_device, synchronize
from infer_engine.model import (
    QWEN_0_6B_CONFIG,
    QWEN_4B_CONFIG,
    QWEN_MOE_BENCH_CONFIG,
    QWEN_SHALLOW_DRAFT_CONFIG,
    ConcatKVCache,
    MiniLLM,
    PagedSequenceBatchItem,
    StaticKVCache,
)
from infer_engine.paged_attention import (
    has_paged_attention_kernel,
    paged_attention_decode,
    paged_attention_decode_reference,
)
from infer_engine.paged_kv import BlockManager, PagedKVCache
from infer_engine.prefix_cache import RadixPrefixCache
from infer_engine.scheduler import ContinuousBatchingEngine, SequenceRequest
from infer_engine.speculative import speculative_generate

LAB_ROOT = Path(__file__).resolve().parent.parent


def percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, int(p * (len(s) - 1)))
    return s[idx]


def _parity_info(ref_ids: list[int], generated: list[int]) -> dict[str, bool | int | None]:
    first_mismatch = next(
        (i for i, (a, b) in enumerate(zip(ref_ids, generated, strict=False), 1) if a != b),
        None,
    )
    if first_mismatch is None and len(ref_ids) != len(generated):
        first_mismatch = min(len(ref_ids), len(generated)) + 1
    return {"parity_ok": first_mismatch is None, "first_mismatch_token": first_mismatch}


@torch.no_grad()
def bench_m21_concat_vs_static(model: MiniLLM) -> dict[str, Any]:
    """M2.1: Compare Concat KV vs Static KV over 128 decode steps (prompt=256)."""
    device = next(model.parameters()).device
    dtype = next(model.parameters()).dtype
    rng = torch.Generator(device=device).manual_seed(42)
    prompt = torch.randint(0, model.cfg.vocab_size, (1, 256), device=device, generator=rng)
    gen_steps = 128

    def run_once(kind: str) -> tuple[float, float, list[float]]:
        if kind == "concat":
            kv = ConcatKVCache(model.cfg.num_layers)
        else:
            kv = StaticKVCache(
                model.cfg.num_layers,
                1,
                model.cfg.num_kv_heads,
                512,
                model.cfg.head_dim,
                device=device,
                dtype=dtype,
            )
        synchronize(device)
        t0 = time.perf_counter()
        logits = model.forward_dense(prompt, kv, start_pos=0)
        tok = torch.argmax(logits[:, -1:], dim=-1)
        synchronize(device)
        ttft_ms = (time.perf_counter() - t0) * 1000.0

        itls: list[float] = []
        pos = 256
        for _ in range(gen_steps - 1):
            ts = time.perf_counter()
            logits = model.forward_dense(tok, kv, start_pos=pos)
            tok = torch.argmax(logits[:, -1:], dim=-1)
            synchronize(device)
            itls.append((time.perf_counter() - ts) * 1000.0)
            pos += 1
        total_ms = (time.perf_counter() - t0) * 1000.0
        return ttft_ms, total_ms, itls

    run_once("concat")
    run_once("static")

    c_ttft, c_total, c_itls = run_once("concat")
    s_ttft, s_total, s_itls = run_once("static")
    return {
        "prompt_len": 256,
        "gen_tokens": gen_steps,
        "concat": {
            "ttft_ms": round(c_ttft, 2),
            "total_ms": round(c_total, 2),
            "median_itl_ms": round(statistics.median(c_itls), 3),
            "p99_itl_ms": round(percentile(c_itls, 0.99), 3),
            "tok_per_s": round(gen_steps / (c_total / 1000.0), 1),
        },
        "static": {
            "ttft_ms": round(s_ttft, 2),
            "total_ms": round(s_total, 2),
            "median_itl_ms": round(statistics.median(s_itls), 3),
            "p99_itl_ms": round(percentile(s_itls, 0.99), 3),
            "tok_per_s": round(gen_steps / (s_total / 1000.0), 1),
        },
        "itl_speedup": round(statistics.median(c_itls) / statistics.median(s_itls), 2),
    }


def bench_m22_fragmentation() -> dict[str, Any]:
    """M2.2: Quantify Static (max_len=1024) vs Paged (block_size=16) KV fragmentation & concurrency."""
    rng = random.Random(42)
    seq_lens = [rng.choice([48, 72, 110, 160, 210, 320, 512, 760]) for _ in range(64)]
    max_model_len = 1024
    kv_token_budget = 8192

    static_max_seqs = kv_token_budget // max_model_len
    static_used_tokens = sum(seq_lens[:static_max_seqs])
    static_reserved_tokens = static_max_seqs * max_model_len
    static_waste_pct = (
        (static_reserved_tokens - static_used_tokens) / static_reserved_tokens * 100.0
    )

    mgr = BlockManager(num_blocks=kv_token_budget // 16, block_size=16)
    paged_admitted = 0
    for sid, slen in enumerate(seq_lens):
        if mgr.blocks_needed_for_append(sid, slen) <= mgr.num_free_blocks:
            mgr.allocate_slots(sid, slen)
            paged_admitted += 1
        else:
            break
    paged_waste_pct = mgr.internal_fragmentation_ratio() * 100.0
    mgr.check_invariants()

    return {
        "kv_token_budget": kv_token_budget,
        "max_model_len": max_model_len,
        "block_size": 16,
        "static_max_concurrent_seqs": static_max_seqs,
        "static_waste_pct": round(static_waste_pct, 1),
        "paged_max_concurrent_seqs": paged_admitted,
        "paged_waste_pct": round(paged_waste_pct, 2),
        "concurrency_gain": round(paged_admitted / max(1, static_max_seqs), 2),
    }


def bench_m23_chunked_prefill(model: MiniLLM) -> dict[str, Any]:
    """M2.3a: Decode P99 ITL under long-prefill injection — Un-chunked vs Chunked Prefill."""
    device = next(model.parameters()).device
    dtype = next(model.parameters()).dtype
    rng = random.Random(101)
    short_prompts = [
        [rng.randint(1, model.cfg.vocab_size - 1) for _ in range(32)] for _ in range(6)
    ]
    long_prompts = [
        [rng.randint(1, model.cfg.vocab_size - 1) for _ in range(384)] for _ in range(2)
    ]
    results: dict[str, Any] = {}

    for label, budget in (("unchunked_2048", 2048), ("chunked_64", 64)):
        kv = PagedKVCache(
            model.cfg.num_layers,
            num_blocks=256,
            num_kv_heads=model.cfg.num_kv_heads,
            block_size=16,
            head_dim=model.cfg.head_dim,
            device=device,
            dtype=dtype,
        )
        engine = ContinuousBatchingEngine(
            model, kv, max_num_batched_tokens=budget, max_running_seqs=12
        )

        for sid, prompt in enumerate(short_prompts):
            engine.add_request(SequenceRequest(seq_id=sid, prompt_ids=prompt, max_new_tokens=20))

        for _ in range(4):
            engine.step()
        for sid, prompt in enumerate(long_prompts, start=len(short_prompts)):
            engine.add_request(SequenceRequest(seq_id=sid, prompt_ids=prompt, max_new_tokens=6))

        t0 = time.perf_counter()
        finished = engine.run_until_complete()
        wall_ms = (time.perf_counter() - t0) * 1000.0
        kv.manager.check_invariants()

        decode_itls = [v for r in finished if r.seq_id < 6 for v in r.itl_ms]
        long_ttfts = [
            (r.first_token_time_s - r.arrival_time_s) * 1000.0 for r in finished if r.seq_id >= 6
        ]
        results[label] = {
            "token_budget": budget,
            "decode_median_itl_ms": round(statistics.median(decode_itls), 2),
            "decode_p99_itl_ms": round(percentile(decode_itls, 0.99), 2),
            "decode_max_itl_ms": round(max(decode_itls), 2),
            "long_prefill_ttft_ms": round(statistics.mean(long_ttfts), 2),
            "total_steps": engine.step_count,
            "total_wall_ms": round(wall_ms, 1),
        }
    return results


def bench_m23_preemption_recompute_vs_swap(model: MiniLLM) -> dict[str, Any]:
    """M2.3b: Compare Recompute vs CPU Swap under a tight KV block pool."""
    device = next(model.parameters()).device
    dtype = next(model.parameters()).dtype
    rng = random.Random(202)
    prompts = [[rng.randint(1, model.cfg.vocab_size - 1) for _ in range(112)] for _ in range(6)]
    out: dict[str, Any] = {}

    for mode in ("recompute", "swap"):
        kv = PagedKVCache(
            model.cfg.num_layers,
            num_blocks=24,
            num_kv_heads=model.cfg.num_kv_heads,
            block_size=16,
            head_dim=model.cfg.head_dim,
            device=device,
            dtype=dtype,
        )
        engine = ContinuousBatchingEngine(
            model,
            kv,
            max_num_batched_tokens=256,
            max_running_seqs=6,
            preemption_mode=mode,
        )
        for sid, p in enumerate(prompts):
            engine.add_request(SequenceRequest(seq_id=sid, prompt_ids=p, max_new_tokens=24))

        t0 = time.perf_counter()
        engine.run_until_complete()
        wall_ms = (time.perf_counter() - t0) * 1000.0
        kv.manager.check_invariants()

        out[mode] = {
            "total_wall_ms": round(wall_ms, 1),
            "preemptions": engine.total_preemptions,
            "recomputed_tokens": engine.total_recomputed_tokens,
            "swap_out_ms": round(engine.total_swap_out_ms, 2),
            "swap_in_ms": round(engine.total_swap_in_ms, 2),
            "total_steps": engine.step_count,
        }
    return out


def bench_m24_prefix_cache(model: MiniLLM) -> dict[str, Any]:
    """M2.4a: No-Cache vs Radix LRU vs Radix LFU on shared system prompt + one-hit scan workload."""
    device = next(model.parameters()).device
    dtype = next(model.parameters()).dtype
    rng = random.Random(303)

    sys_prompt = [rng.randint(1, model.cfg.vocab_size - 1) for _ in range(192)]
    workload: list[tuple[str, list[int]]] = []
    for _ in range(3):
        workload.append(("hot", sys_prompt + [rng.randint(1, 500) for _ in range(16)]))
    for _ in range(3):
        workload.append(("scan", [rng.randint(501, 1500) for _ in range(128)]))
    for _ in range(4):
        workload.append(("hot", sys_prompt + [rng.randint(1, 500) for _ in range(16)]))

    out: dict[str, Any] = {}
    for policy in ("none", "lru", "lfu"):
        kv = PagedKVCache(
            model.cfg.num_layers,
            num_blocks=26,
            num_kv_heads=model.cfg.num_kv_heads,
            block_size=16,
            head_dim=model.cfg.head_dim,
            device=device,
            dtype=dtype,
        )
        pc = None if policy == "none" else RadixPrefixCache(kv.manager, eviction_policy=policy)
        engine = ContinuousBatchingEngine(
            model, kv, max_num_batched_tokens=256, max_running_seqs=1, prefix_cache=pc
        )

        hot_ttfts_phase3: list[float] = []
        total_hit_toks = 0
        for sid, (kind, p) in enumerate(workload):
            req = SequenceRequest(seq_id=sid, prompt_ids=p, max_new_tokens=4)
            engine.add_request(req)
            engine.run_until_complete()
            total_hit_toks += req.prefix_hit_tokens
            if sid >= 6 and kind == "hot":
                hot_ttfts_phase3.append((req.first_token_time_s - req.arrival_time_s) * 1000.0)

        if pc is not None:
            hit_rate = pc.hit_rate * 100.0
            evictions = pc.total_evictions
            pc.clear()
        else:
            hit_rate = 0.0
            evictions = 0
        kv.manager.check_invariants()

        out[policy] = {
            "block_hit_rate_pct": round(hit_rate, 1),
            "total_hit_tokens": total_hit_toks,
            "evictions": evictions,
            "phase3_hot_ttft_ms": round(statistics.mean(hot_ttfts_phase3), 2),
        }
    return out


class _AlignedDraftWrapper(torch.nn.Module):
    """Runs full GPU draft forward while synthetically aligning top-1 on a configurable pattern."""

    def __init__(
        self,
        inner: MiniLLM,
        target_seq: list[int],
        prompt_len: int,
        aligned_fn,
    ) -> None:
        super().__init__()
        self.inner = inner
        self.cfg = inner.cfg
        self.target_seq = target_seq
        self.prompt_len = prompt_len
        self.aligned_fn = aligned_fn

    def parameters(self, recurse: bool = True):
        return self.inner.parameters(recurse=recurse)

    @torch.no_grad()
    def forward_dense(self, input_ids: torch.Tensor, kv_cache=None, start_pos: int = 0):
        logits = self.inner.forward_dense(input_ids, kv_cache, start_pos=start_pos)
        seq_len = input_ids.shape[1]
        # During draft decode (len 1 or merged pending len 2), bias the final emitted position.
        if seq_len <= 2:
            gen_idx = start_pos + seq_len - self.prompt_len
            if 0 <= gen_idx < len(self.target_seq) and self.aligned_fn(gen_idx):
                logits = logits.clone()
                logits[0, -1, self.target_seq[gen_idx]] = 30.0
        return logits


@torch.no_grad()
def _run_target_only(
    target_model: MiniLLM, prompt: list[int], max_new: int
) -> tuple[list[int], float]:
    device = next(target_model.parameters()).device
    dtype = next(target_model.parameters()).dtype
    kv = StaticKVCache(
        target_model.cfg.num_layers,
        1,
        target_model.cfg.num_kv_heads,
        len(prompt) + max_new + 8,
        target_model.cfg.head_dim,
        device=device,
        dtype=dtype,
    )
    synchronize(device)
    t0 = time.perf_counter()
    inp = torch.tensor([prompt], device=device, dtype=torch.long)
    logits = target_model.forward_dense(inp, kv, start_pos=0)
    gen = [int(torch.argmax(logits[0, -1]).item())]
    pos = len(prompt)
    for _ in range(max_new - 1):
        step_in = torch.tensor([[gen[-1]]], device=device, dtype=torch.long)
        logits = target_model.forward_dense(step_in, kv, start_pos=pos)
        pos += 1
        gen.append(int(torch.argmax(logits[0, -1]).item()))
    synchronize(device)
    return gen, (time.perf_counter() - t0) * 1000.0


@torch.no_grad()
def bench_m24_speculative(draft_06b: MiniLLM, target_4b: MiniLLM) -> dict[str, Any]:
    """M2.4b: 24-layer 0.6B Draft + 4B Target — baseline vs unaligned & 75% aligned."""
    prompt = [1 + (i * 17) % 1000 for i in range(64)]
    max_new = 48

    _run_target_only(target_4b, prompt, max_new)
    ref_ids, base_ms = _run_target_only(target_4b, prompt, max_new)

    low_res = speculative_generate(target_4b, draft_06b, prompt, max_new, gamma=4, temperature=0.0)
    aligned_draft = _AlignedDraftWrapper(draft_06b, ref_ids, len(prompt), lambda idx: idx % 4 != 3)
    high_res = speculative_generate(
        target_4b, aligned_draft, prompt, max_new, gamma=4, temperature=0.0
    )

    return {
        "prompt_len": len(prompt),
        "gen_tokens": max_new,
        "gamma": 4,
        "draft_weight_mb": round(draft_06b.weight_bytes() / (1024**2), 1),
        "target_weight_mb": round(target_4b.weight_bytes() / (1024**2), 1),
        "target_only": {
            "wall_ms": round(base_ms, 1),
            "tok_per_s": round(max_new / (base_ms / 1000.0), 1),
            "target_calls": max_new,
        },
        "unaligned_0pct_draft": {
            "wall_ms": round(low_res.wall_ms, 1),
            "tok_per_s": round(max_new / (low_res.wall_ms / 1000.0), 1),
            "accept_rate_pct": round(low_res.accept_rate * 100.0, 1),
            "target_calls": low_res.target_forward_calls,
            "draft_calls": low_res.draft_forward_calls,
            "speedup_vs_target": round(base_ms / low_res.wall_ms, 2),
            **_parity_info(ref_ids, low_res.generated_ids),
        },
        "aligned_75pct_draft": {
            "wall_ms": round(high_res.wall_ms, 1),
            "tok_per_s": round(max_new / (high_res.wall_ms / 1000.0), 1),
            "accept_rate_pct": round(high_res.accept_rate * 100.0, 1),
            "target_calls": high_res.target_forward_calls,
            "draft_calls": high_res.draft_forward_calls,
            "mean_tokens_per_target_step": round(high_res.mean_tokens_per_target_step, 2),
            "speedup_vs_target": round(base_ms / high_res.wall_ms, 2),
            **_parity_info(ref_ids, high_res.generated_ids),
        },
    }


@torch.no_grad()
def bench_m31_entropy_adaptive_speculative(
    shallow_draft: MiniLLM, target_4b: MiniLLM
) -> dict[str, Any]:
    """M3.1: Fixed gamma=4 vs Entropy-Adaptive Dynamic Gamma on 80/20 CoT spans & low-accept."""
    prompt = [1 + (i * 23) % 1000 for i in range(64)]
    max_new = 64

    _run_target_only(target_4b, prompt, max_new)
    ref_ids, base_ms = _run_target_only(target_4b, prompt, max_new)

    # 80/20 Reasoning CoT pattern: 8 low-entropy deterministic tokens followed by 2 high-entropy branches.
    cot_draft = _AlignedDraftWrapper(
        shallow_draft, ref_ids, len(prompt), lambda idx: (idx % 10) < 8
    )
    fixed_cot = speculative_generate(
        target_4b, cot_draft, prompt, max_new, gamma=4, dynamic_gamma=False
    )
    dyn_cot = speculative_generate(
        target_4b,
        cot_draft,
        prompt,
        max_new,
        gamma=4,
        dynamic_gamma=True,
        min_gamma=1,
        max_gamma=8,
        entropy_stop_threshold=0.672,
        entropy_extend_threshold=0.1,
    )

    # Low-accept regime (unaligned random draft: high entropy every step -> dynamic stops at min_gamma=1).
    fixed_low = speculative_generate(
        target_4b, shallow_draft, prompt, max_new, gamma=4, dynamic_gamma=False
    )
    dyn_low = speculative_generate(
        target_4b,
        shallow_draft,
        prompt,
        max_new,
        gamma=4,
        dynamic_gamma=True,
        min_gamma=1,
        max_gamma=8,
        entropy_stop_threshold=0.672,
        entropy_extend_threshold=0.1,
    )

    def fmt(res) -> dict[str, Any]:
        return {
            "wall_ms": round(res.wall_ms, 1),
            "tok_per_s": round(max_new / (res.wall_ms / 1000.0), 1),
            "accept_rate_pct": round(res.accept_rate * 100.0, 1),
            "mean_draft_len": round(res.mean_draft_len, 2),
            "draft_calls": res.draft_forward_calls,
            "target_calls": res.target_forward_calls,
            "speedup_vs_target": round(base_ms / res.wall_ms, 2),
            **_parity_info(ref_ids, res.generated_ids),
        }

    return {
        "target_only_ms": round(base_ms, 1),
        "cot_80_20_fixed_gamma4": fmt(fixed_cot),
        "cot_80_20_dynamic_gamma": fmt(dyn_cot),
        "low_accept_fixed_gamma4": fmt(fixed_low),
        "low_accept_dynamic_gamma": fmt(dyn_low),
        "low_accept_draft_call_reduction_pct": round(
            (1.0 - dyn_low.draft_forward_calls / max(1, fixed_low.draft_forward_calls)) * 100.0, 1
        ),
    }


@torch.no_grad()
def bench_m32_confidence_pruning(model: MiniLLM) -> dict[str, Any]:
    """M3.2: 32 rollouts where 50% are low-confidence branches — Full Rollout vs Early-Abort."""
    device = next(model.parameters()).device
    dtype = next(model.parameters()).dtype
    rng = random.Random(3202)
    prompts = [[rng.randint(1, model.cfg.vocab_size - 1) for _ in range(64)] for _ in range(32)]
    max_new = 48

    # Probe baseline top-5 mean logprob of synthetic weights so we calibrate a clean 50/50 split.
    probe_kv = PagedKVCache(
        model.cfg.num_layers,
        num_blocks=16,
        num_kv_heads=model.cfg.num_kv_heads,
        block_size=16,
        head_dim=model.cfg.head_dim,
        device=device,
        dtype=dtype,
    )
    probe_eng = ContinuousBatchingEngine(model, probe_kv, max_num_batched_tokens=128)
    probe_req = SequenceRequest(
        seq_id=0, prompt_ids=prompts[0], max_new_tokens=16, record_token_metrics=True, conf_top_k=5
    )
    probe_eng.add_request(probe_req)
    probe_eng.run_until_complete()
    base_conf = statistics.mean(probe_req.token_topk_logprobs)

    results: dict[str, Any] = {}
    for label, enable_pruning in (
        ("full_rollout_post_filter", False),
        ("early_abort_pruning", True),
    ):
        kv = PagedKVCache(
            model.cfg.num_layers,
            num_blocks=512,
            num_kv_heads=model.cfg.num_kv_heads,
            block_size=16,
            head_dim=model.cfg.head_dim,
            device=device,
            dtype=dtype,
        )
        engine = ContinuousBatchingEngine(
            model, kv, max_num_batched_tokens=512, max_running_seqs=32
        )
        for sid, p in enumerate(prompts):
            # 50% of requests carry strict threshold (triggers early abort at window=16),
            # 50% represent high-confidence passing trajectories.
            thresh = None
            if enable_pruning:
                thresh = (base_conf + 2.0) if (sid % 2 == 0) else (base_conf - 5.0)
            engine.add_request(
                SequenceRequest(
                    seq_id=sid,
                    prompt_ids=p,
                    max_new_tokens=max_new,
                    record_token_metrics=True,
                    conf_top_k=5,
                    min_step_conf_threshold=thresh,
                    conf_window_size=16,
                )
            )
        t0 = time.perf_counter()
        engine.run_until_complete()
        wall_ms = (time.perf_counter() - t0) * 1000.0
        kv.manager.check_invariants()
        results[label] = {
            "total_generated_tokens": engine.total_generated_tokens,
            "aborted_low_conf": engine.total_aborted_low_conf,
            "peak_kv_blocks": engine.peak_used_blocks,
            "wall_ms": round(wall_ms, 1),
        }

    full_r = results["full_rollout_post_filter"]
    pruned_r = results["early_abort_pruning"]
    results["token_savings_pct"] = round(
        (1.0 - pruned_r["total_generated_tokens"] / max(1, full_r["total_generated_tokens"]))
        * 100.0,
        1,
    )
    results["peak_kv_savings_pct"] = round(
        (1.0 - pruned_r["peak_kv_blocks"] / max(1, full_r["peak_kv_blocks"])) * 100.0, 1
    )
    results["wall_speedup"] = round(full_r["wall_ms"] / max(0.1, pruned_r["wall_ms"]), 2)
    return results


@torch.no_grad()
def bench_m33_static_decode_and_shallow_draft(
    model_06b: MiniLLM, shallow_draft: MiniLLM, target_4b: MiniLLM
) -> dict[str, Any]:
    """M3.3: Static Decode Runner (CUDA Graph / Static MPS) + 4-layer Shallow Draft on 4B Target."""
    device = next(model_06b.parameters()).device
    dtype = next(model_06b.parameters()).dtype
    rng = torch.Generator(device=device).manual_seed(3303)
    prompt_t = torch.randint(0, model_06b.cfg.vocab_size, (1, 256), device=device, generator=rng)
    gen_steps = 128

    kv_static = StaticKVCache(
        model_06b.cfg.num_layers,
        1,
        model_06b.cfg.num_kv_heads,
        512,
        model_06b.cfg.head_dim,
        device=device,
        dtype=dtype,
    )
    runner = CUDAGraphDecodeRunner(model_06b, kv_static, batch_size=1)

    def run_runner() -> tuple[list[int], float, list[float]]:
        synchronize(device)
        t0 = time.perf_counter()
        logits = runner.prefill(prompt_t)
        tok = torch.argmax(logits[:, -1:], dim=-1)
        out_ids = [int(tok.item())]
        synchronize(device)
        itls: list[float] = []
        pos = 256
        for _ in range(gen_steps - 1):
            ts = time.perf_counter()
            logits = runner.step(tok, pos)
            tok = torch.argmax(logits[:, -1:], dim=-1)
            synchronize(device)
            itls.append((time.perf_counter() - ts) * 1000.0)
            out_ids.append(int(tok.item()))
            pos += 1
        return out_ids, (time.perf_counter() - t0) * 1000.0, itls

    # Warmup + measured run
    run_runner()
    runner_ids, runner_ms, runner_itls = run_runner()

    # Eager Static baseline for direct comparison & exact parity check
    kv_eager = StaticKVCache(
        model_06b.cfg.num_layers,
        1,
        model_06b.cfg.num_kv_heads,
        512,
        model_06b.cfg.head_dim,
        device=device,
        dtype=dtype,
    )
    synchronize(device)
    t0 = time.perf_counter()
    logits = model_06b.forward_dense(prompt_t, kv_eager, start_pos=0)
    tok = torch.argmax(logits[:, -1:], dim=-1)
    eager_ids = [int(tok.item())]
    synchronize(device)
    eager_itls: list[float] = []
    pos = 256
    for _ in range(gen_steps - 1):
        ts = time.perf_counter()
        logits = model_06b.forward_dense(tok, kv_eager, start_pos=pos)
        tok = torch.argmax(logits[:, -1:], dim=-1)
        synchronize(device)
        eager_itls.append((time.perf_counter() - ts) * 1000.0)
        eager_ids.append(int(tok.item()))
        pos += 1
    eager_ms = (time.perf_counter() - t0) * 1000.0

    # 4-layer Shallow Draft vs 4B Target (75% aligned synthetic wrapper + greedy parity)
    prompt_spec = [1 + (i * 17) % 1000 for i in range(64)]
    max_new_spec = 48
    _run_target_only(target_4b, prompt_spec, max_new_spec)
    ref_ids, target_only_ms = _run_target_only(target_4b, prompt_spec, max_new_spec)
    aligned_shallow = _AlignedDraftWrapper(
        shallow_draft, ref_ids, len(prompt_spec), lambda idx: idx % 4 != 3
    )
    shallow_res = speculative_generate(
        target_4b, aligned_shallow, prompt_spec, max_new_spec, gamma=4, temperature=0.0
    )

    return {
        "runner_backend": runner.backend,
        "eager_static_06b": {
            "median_itl_ms": round(statistics.median(eager_itls), 3),
            "total_ms": round(eager_ms, 1),
            "tok_per_s": round(gen_steps / (eager_ms / 1000.0), 1),
        },
        "static_runner_06b": {
            "median_itl_ms": round(statistics.median(runner_itls), 3),
            "total_ms": round(runner_ms, 1),
            "tok_per_s": round(gen_steps / (runner_ms / 1000.0), 1),
            **_parity_info(eager_ids, runner_ids),
        },
        "shallow_draft_4l_vs_4b": {
            "draft_layers": shallow_draft.cfg.num_layers,
            "draft_weight_mb": round(shallow_draft.weight_bytes() / (1024**2), 1),
            "target_only_ms": round(target_only_ms, 1),
            "shallow_spec_ms": round(shallow_res.wall_ms, 1),
            "accept_rate_pct": round(shallow_res.accept_rate * 100.0, 1),
            "target_calls": shallow_res.target_forward_calls,
            "draft_calls": shallow_res.draft_forward_calls,
            "speedup_vs_target": round(target_only_ms / shallow_res.wall_ms, 2),
            **_parity_info(ref_ids, shallow_res.generated_ids),
        },
    }


@torch.no_grad()
def bench_m34_grpo_group_rollout(model: MiniLLM) -> dict[str, Any]:
    """M3.4: 8 prompts x n=16 rollouts (prompt=256, gen=64) — Independent vs SequenceGroup + COW."""
    device = next(model.parameters()).device
    dtype = next(model.parameters()).dtype
    rng = random.Random(3404)
    num_prompts, group_n, prompt_len, gen_len = 8, 16, 256, 64
    prompts = [
        [rng.randint(1, model.cfg.vocab_size - 1) for _ in range(prompt_len)]
        for _ in range(num_prompts)
    ]

    out: dict[str, Any] = {
        "num_prompts": num_prompts,
        "group_size": group_n,
        "prompt_len": prompt_len,
        "gen_tokens": gen_len,
    }
    for mode in ("independent", "sequence_group_cow"):
        # Independent needs 16*(256+64)/16 = 320 blocks per prompt (run 1 prompt group at a time or all 8).
        kv = PagedKVCache(
            model.cfg.num_layers,
            num_blocks=600,
            num_kv_heads=model.cfg.num_kv_heads,
            block_size=16,
            head_dim=model.cfg.head_dim,
            device=device,
            dtype=dtype,
        )
        engine = ContinuousBatchingEngine(
            model, kv, max_num_batched_tokens=2048, max_running_seqs=16
        )
        t0 = time.perf_counter()
        for g_idx, p in enumerate(prompts):
            seeds = [g_idx * 100 + k for k in range(group_n)]
            if mode == "independent":
                for k in range(group_n):
                    engine.add_request(
                        SequenceRequest(
                            seq_id=g_idx * group_n + k,
                            prompt_ids=p,
                            max_new_tokens=gen_len,
                            temperature=0.7,
                            seed=seeds[k],
                        )
                    )
            else:
                engine.add_group_request(
                    prompt_ids=p,
                    n=group_n,
                    max_new_tokens=gen_len,
                    temperature=0.7,
                    seeds=seeds,
                )
            engine.run_until_complete()
        wall_ms = (time.perf_counter() - t0) * 1000.0
        kv.manager.check_invariants()
        out[mode] = {
            "peak_kv_blocks": engine.peak_used_blocks,
            "total_prefill_tokens": engine.total_prefill_tokens,
            "cow_copies": kv.manager.total_cow_copies,
            "wall_ms": round(wall_ms, 1),
            "tok_per_s": round(engine.total_generated_tokens / (wall_ms / 1000.0), 1),
        }

    ind = out["independent"]
    grp = out["sequence_group_cow"]
    out["prefill_reduction_x"] = round(
        ind["total_prefill_tokens"] / max(1, grp["total_prefill_tokens"]), 2
    )
    out["peak_kv_reduction_pct"] = round(
        (1.0 - grp["peak_kv_blocks"] / max(1, ind["peak_kv_blocks"])) * 100.0, 1
    )
    out["wall_speedup"] = round(ind["wall_ms"] / max(0.1, grp["wall_ms"]), 2)
    return out


@torch.no_grad()
def bench_m35_paged_attention_kernel(model: MiniLLM) -> dict[str, Any]:
    """M3.5a: Gather+SDPA vs Zero-Copy Metal MSL / Triton PagedAttention Decode across B=1, 8, 16."""
    device = next(model.parameters()).device
    dtype = next(model.parameters()).dtype
    ctx_len = 256
    block_size = 16
    rows: list[dict[str, Any]] = []

    for bsz in (1, 8, 16):
        num_blocks = bsz * ((ctx_len + block_size - 1) // block_size + 2)
        kv = PagedKVCache(
            model.cfg.num_layers,
            num_blocks=num_blocks,
            num_kv_heads=model.cfg.num_kv_heads,
            block_size=block_size,
            head_dim=model.cfg.head_dim,
            device=device,
            dtype=dtype,
        )
        for sid in range(bsz):
            kv.allocate_slots_with_cow(sid, ctx_len)
        for layer_idx in range(model.cfg.num_layers):
            kv.k_pools[layer_idx].normal_(0.0, 0.1)
            kv.v_pools[layer_idx].normal_(0.0, 0.1)

        # 1. Single-layer attention kernel microbenchmark
        q = torch.randn(bsz, model.cfg.num_heads, model.cfg.head_dim, device=device, dtype=dtype)
        bt, cl = kv.build_decode_block_tables(list(range(bsz)))
        # Warmup
        _ = paged_attention_decode_reference(q, kv.k_pools[0], kv.v_pools[0], bt, cl)
        _ = paged_attention_decode(q, kv.k_pools[0], kv.v_pools[0], bt, cl)
        synchronize(device)

        iters = 20
        t0 = time.perf_counter()
        for _ in range(iters):
            out_ref = paged_attention_decode_reference(q, kv.k_pools[0], kv.v_pools[0], bt, cl)
        synchronize(device)
        ref_kern_ms = (time.perf_counter() - t0) * 1000.0 / iters

        t0 = time.perf_counter()
        for _ in range(iters):
            out_opt = paged_attention_decode(q, kv.k_pools[0], kv.v_pools[0], bt, cl)
        synchronize(device)
        opt_kern_ms = (time.perf_counter() - t0) * 1000.0 / iters
        max_diff = (out_opt.float() - out_ref.float()).abs().max().item()

        # 2. Full 24-layer `forward_paged` single decode step latency
        step_slots = [kv.allocate_slots_with_cow(sid, 1)[0] for sid in range(bsz)]
        inp_flat = torch.randint(1, model.cfg.vocab_size, (bsz,), device=device, dtype=torch.long)
        pos_flat = torch.full((bsz,), ctx_len, device=device, dtype=torch.long)
        bid_t = torch.tensor([b for b, _ in step_slots], device=device, dtype=torch.long)
        off_t = torch.tensor([o for _, o in step_slots], device=device, dtype=torch.long)
        items = [
            PagedSequenceBatchItem(
                seq_id=sid, start_token_idx=sid, num_new_tokens=1, past_len=ctx_len
            )
            for sid in range(bsz)
        ]

        full_times: dict[str, float] = {}
        orig_flag = model.use_paged_attention_kernel
        for label, use_k in (("gather_sdpa", False), ("paged_kernel", True)):
            model.use_paged_attention_kernel = use_k
            _ = model.forward_paged(inp_flat, pos_flat, kv, bid_t, off_t, items)
            synchronize(device)
            t0 = time.perf_counter()
            for _ in range(8):
                _ = model.forward_paged(inp_flat, pos_flat, kv, bid_t, off_t, items)
            synchronize(device)
            full_times[label] = (time.perf_counter() - t0) * 1000.0 / 8
        model.use_paged_attention_kernel = orig_flag

        rows.append(
            {
                "batch_size": bsz,
                "context_len": ctx_len,
                "attn_gather_ms": round(ref_kern_ms, 3),
                "attn_kernel_ms": round(opt_kern_ms, 3),
                "attn_speedup": round(ref_kern_ms / max(1e-4, opt_kern_ms), 2),
                "max_abs_diff": round(max_diff, 6),
                "full_24l_gather_ms": round(full_times["gather_sdpa"], 2),
                "full_24l_kernel_ms": round(full_times["paged_kernel"], 2),
                "full_24l_speedup": round(
                    full_times["gather_sdpa"] / max(1e-4, full_times["paged_kernel"]), 2
                ),
            }
        )
    return {
        "kernel_backend": "metal_msl"
        if device.type == "mps"
        else ("triton" if has_paged_attention_kernel(device) else "reference"),
        "rows": rows,
    }


@torch.no_grad()
def bench_m35_mixed_cot_scheduling(model: MiniLLM) -> dict[str, Any]:
    """M3.5b: Mixed 80% short (32 tok) + 20% long CoT (256 tok) under tight KV pool."""
    device = next(model.parameters()).device
    dtype = next(model.parameters()).dtype
    rng = random.Random(3502)
    # 2 long CoT requests arrive first (creating head-of-line risk), followed by 8 short requests.
    specs: list[tuple[str, list[int], int]] = []
    for _ in range(2):
        specs.append(
            ("long_cot", [rng.randint(1, model.cfg.vocab_size - 1) for _ in range(64)], 256)
        )
    for _ in range(8):
        specs.append(("short", [rng.randint(1, model.cfg.vocab_size - 1) for _ in range(48)], 32))

    out: dict[str, Any] = {}
    for policy in ("fifo", "sjf", "decode_priority"):
        kv = PagedKVCache(
            model.cfg.num_layers,
            num_blocks=44,
            num_kv_heads=model.cfg.num_kv_heads,
            block_size=16,
            head_dim=model.cfg.head_dim,
            device=device,
            dtype=dtype,
        )
        engine = ContinuousBatchingEngine(
            model,
            kv,
            max_num_batched_tokens=64,
            max_running_seqs=4,
            preemption_mode="recompute",
            scheduling_policy=policy,
        )
        t0 = time.perf_counter()
        for sid, (_, p, max_new) in enumerate(specs):
            engine.add_request(SequenceRequest(seq_id=sid, prompt_ids=p, max_new_tokens=max_new))
        finished = engine.run_until_complete()
        wall_ms = (time.perf_counter() - t0) * 1000.0
        kv.manager.check_invariants()

        short_ttfts = [
            (r.first_token_time_s - r.arrival_time_s) * 1000.0 for r in finished if r.seq_id >= 2
        ]
        short_e2e = [
            (r.finish_time_s - r.arrival_time_s) * 1000.0 for r in finished if r.seq_id >= 2
        ]
        all_itls = [v for r in finished for v in r.itl_ms]
        out[policy] = {
            "short_p50_ttft_ms": round(statistics.median(short_ttfts), 1),
            "short_p99_ttft_ms": round(percentile(short_ttfts, 0.99), 1),
            "short_mean_e2e_ms": round(statistics.mean(short_e2e), 1),
            "p99_itl_ms": round(percentile(all_itls, 0.99), 2),
            "preemptions": engine.total_preemptions,
            "total_wall_ms": round(wall_ms, 1),
        }
    return out


@torch.no_grad()
def bench_m35_sparse_moe_bandwidth(device: torch.device) -> dict[str, Any]:
    """M3.5c: Sparse MoE FFN (12L, 8E top-2) decode throughput across B=1, 4, 16, 64 & routing skew."""
    dtype = torch.bfloat16
    moe = MiniLLM(QWEN_MOE_BENCH_CONFIG, seed=55).to(device=device, dtype=dtype).eval()
    rows: list[dict[str, Any]] = []

    for mode in ("uniform", "skewed"):
        moe.set_moe_routing_mode(mode)
        for bsz in (1, 4, 16, 64):
            kv = StaticKVCache(
                moe.cfg.num_layers,
                bsz,
                moe.cfg.num_kv_heads,
                64,
                moe.cfg.head_dim,
                device=device,
                dtype=dtype,
            )
            prefill = torch.randint(1, moe.cfg.vocab_size, (bsz, 16), device=device)
            _ = moe.forward_dense(prefill, kv, start_pos=0)
            tok = torch.randint(1, moe.cfg.vocab_size, (bsz, 1), device=device)
            # Warmup
            for i in range(3):
                _ = moe.forward_dense(tok, kv, start_pos=16 + i)
            synchronize(device)

            steps = 12
            t0 = time.perf_counter()
            for i in range(steps):
                _ = moe.forward_dense(tok, kv, start_pos=19 + i)
            synchronize(device)
            step_ms = (time.perf_counter() - t0) * 1000.0 / steps
            tok_per_s = bsz / (step_ms / 1000.0)
            rows.append(
                {
                    "routing_mode": mode,
                    "batch_size": bsz,
                    "step_ms": round(step_ms, 2),
                    "tok_per_s": round(tok_per_s, 1),
                    "active_expert_pct": round(moe.mean_active_experts_ratio() * 100.0, 1),
                }
            )
    weight_mb = round(moe.weight_bytes() / (1024**2), 1)
    del moe
    empty_cache(device)
    return {
        "config": QWEN_MOE_BENCH_CONFIG.name,
        "num_experts": QWEN_MOE_BENCH_CONFIG.num_experts,
        "top_k": QWEN_MOE_BENCH_CONFIG.num_experts_per_tok,
        "weight_mb": weight_mb,
        "rows": rows,
    }


def main() -> None:
    requested = os.environ.get("INFER_ENGINE_BENCH_DEVICE", "auto")
    device = resolve_device(requested)
    env = probe_device_env(device)
    print(f"Device: {env['device_name']} [{env['arch_tag']}] ({env['total_memory_gib']} GiB)")

    model_06b = MiniLLM(QWEN_0_6B_CONFIG, seed=42).to(device=device, dtype=torch.bfloat16).eval()

    print("\n--- M2.1: Concat KV vs Static KV (0.6B-arch, BF16) ---")
    m21 = bench_m21_concat_vs_static(model_06b)
    print(json.dumps(m21, indent=2))

    print("\n--- M2.2: Static vs Paged KV Fragmentation ---")
    m22 = bench_m22_fragmentation()
    print(json.dumps(m22, indent=2))

    print("\n--- M2.3a: Chunked Prefill vs Un-chunked (P99 ITL) ---")
    m23a = bench_m23_chunked_prefill(model_06b)
    print(json.dumps(m23a, indent=2))

    print("\n--- M2.3b: Preemption Recompute vs CPU Swap ---")
    m23b = bench_m23_preemption_recompute_vs_swap(model_06b)
    print(json.dumps(m23b, indent=2))

    print("\n--- M2.4a: Radix Prefix Cache (None vs LRU vs LFU) ---")
    m24a = bench_m24_prefix_cache(model_06b)
    print(json.dumps(m24a, indent=2))

    print("\n--- M3.2: Confidence Early-Abort Pruning (32 rollouts, 50% low-conf) ---")
    m32 = bench_m32_confidence_pruning(model_06b)
    print(json.dumps(m32, indent=2))

    print("\n--- M3.4: GRPO Group Rollout (8 prompts x n=16) Independent vs COW Fork ---")
    m34 = bench_m34_grpo_group_rollout(model_06b)
    print(json.dumps(m34, indent=2))

    print("\n--- M3.5a: PagedAttention Decode Kernel (Metal MSL / Triton) vs Gather+SDPA ---")
    m35a = bench_m35_paged_attention_kernel(model_06b)
    print(json.dumps(m35a, indent=2))

    print("\n--- M3.5b: Mixed Short/Long CoT Scheduling (FIFO vs SJF vs Decode-Priority) ---")
    m35b = bench_m35_mixed_cot_scheduling(model_06b)
    print(json.dumps(m35b, indent=2))

    empty_cache(device)
    print("\n--- M2.4b / M3.1 / M3.3: Speculative (0.6B & 4L Shallow Draft + 4B Target, FP16) ---")
    # Use FP16 (same 2-byte bandwidth as BF16, 10-bit mantissa) so synthetic random weights
    # do not flip greedy argmax between T=1 GEMV and T=k+1 verify GEMM.
    spec_dtype = torch.float16 if device.type in ("mps", "cuda") else torch.float32
    model_4b = MiniLLM(QWEN_4B_CONFIG, seed=2026).to(device=device, dtype=spec_dtype).eval()
    shallow_4l = (
        MiniLLM(QWEN_SHALLOW_DRAFT_CONFIG, seed=3033).to(device=device, dtype=spec_dtype).eval()
    )

    m31 = bench_m31_entropy_adaptive_speculative(shallow_4l, model_4b)
    print("M3.1:", json.dumps(m31, indent=2))

    m33 = bench_m33_static_decode_and_shallow_draft(model_06b, shallow_4l, model_4b)
    print("M3.3:", json.dumps(m33, indent=2))

    model_06b_spec = model_06b.to(dtype=spec_dtype)
    m24b = bench_m24_speculative(model_06b_spec, model_4b)
    print("M2.4b:", json.dumps(m24b, indent=2))

    del model_4b, shallow_4l, model_06b_spec, model_06b
    empty_cache(device)

    print("\n--- M3.5c: Sparse MoE FFN Bandwidth Wall (8E top-2, B=1..64) ---")
    m35c = bench_m35_sparse_moe_bandwidth(device)
    print(json.dumps(m35c, indent=2))

    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%d-%H%M%SZ")
    run_dir = LAB_ROOT / ".local" / "runs" / f"{stamp}-infer-engine"
    run_dir.mkdir(parents=True, exist_ok=True)
    out_path = run_dir / "infer_engine.json"
    out_path.write_text(
        json.dumps(
            {
                "environment": env,
                "m21_concat_vs_static": m21,
                "m22_fragmentation": m22,
                "m23a_chunked_prefill": m23a,
                "m23b_preemption": m23b,
                "m24a_prefix_cache": m24a,
                "m24b_speculative": m24b,
                "m31_entropy_adaptive_speculative": m31,
                "m32_confidence_pruning": m32,
                "m33_static_decode_and_shallow_draft": m33,
                "m34_grpo_group_rollout": m34,
                "m35a_paged_attention_kernel": m35a,
                "m35b_mixed_cot_scheduling": m35b,
                "m35c_sparse_moe_bandwidth": m35c,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"\nARTIFACT={out_path}")


if __name__ == "__main__":
    main()
