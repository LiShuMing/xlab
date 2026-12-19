"""Real Qwen3-0.6B GRPO Rollout Benchmark: training-naive Concat vs engine-backed Paged+COW+Metal.

Loads the real local Qwen3-0.6B weights from `../training/.local/models/qwen3-0.6b` and runs
8 Countdown prompts x group_size=8 (64 real trajectories) to compare:
  1. `reasoning_lab.generation.generate_batch` (prompt .expand().contiguous() + torch.cat KV)
  2. `PagedRolloutEngine` (Continuous Batching + Shared Prefill COW Fork + Cross-Prompt
     RadixPrefixCache LFU + Native Metal MSL / Triton PagedAttention Decode Kernel)
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path

import torch
from infer_engine.device import empty_cache, probe_device_env, resolve_device, synchronize
from llm_system_bridge.grpo_rollout import PagedRolloutEngine
from reasoning_lab.generation import answer_text, encode_prompt, generate, generate_batch
from reasoning_lab.model import load_model
from reasoning_lab.tasks import make_task
from transformers import AutoTokenizer

LAB_ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = LAB_ROOT / "training" / ".local" / "models" / "qwen3-0.6b"


def main() -> None:
    if not MODEL_DIR.is_dir():
        raise FileNotFoundError(
            f"Real Qwen3-0.6B weights not found at {MODEL_DIR}. "
            "Run `cd labs/llm-system/training && ./lab.sh fetch` first."
        )

    device = resolve_device("auto")
    dtype = torch.bfloat16 if device.type in ("mps", "cuda") else torch.float32
    env = probe_device_env(device)
    print(f"Device: {env['device_name']} [{env['arch_tag']}] ({env['total_memory_gib']} GiB)")
    print(f"Loading real Qwen3-0.6B from {MODEL_DIR} ({dtype}) ...")

    model, _ = load_model(MODEL_DIR, device=str(device), dtype=dtype, rank=8, alpha=16.0)
    tokenizer = AutoTokenizer.from_pretrained(str(MODEL_DIR), local_files_only=True)
    model.eval()
    eos_id = tokenizer.eos_token_id

    # Build 8 real Countdown prompts (all share the same chat template + task instructions!).
    rng = random.Random(42)
    examples = [make_task("countdown", rng, "L2") for _ in range(8)]
    prompts = [encode_prompt(tokenizer, ex["prompt"]) for ex in examples]
    prompt_lens = [len(p) for p in prompts]
    group_size = 8
    max_new_tokens = 32
    temperature = 0.7
    seeds_per_prompt = [
        [1000 + p * 100 + g for g in range(group_size)] for p in range(len(prompts))
    ]

    # 0. Sanity greedy parity check on real Qwen3-0.6B weights (1 prompt, 16 tokens)
    ref_greedy = generate(model, prompts[0], max_new_tokens=16, temperature=0.0, eos_id=eos_id)
    parity_engine = PagedRolloutEngine(
        model, num_kv_blocks=128, block_size=16, max_seq_len=512, enable_prefix_cache=False
    )
    got_greedy_list, _ = parity_engine.rollout_group(
        prompts[0], group_size=1, max_new_tokens=16, temperature=0.0, eos_id=eos_id
    )
    got_greedy = got_greedy_list[0]
    greedy_match = got_greedy.token_ids == ref_greedy.token_ids
    print(f"\nReal Qwen3-0.6B Greedy Parity (16 tok, {dtype}): match={greedy_match}")
    print(f"  Naive : {answer_text(tokenizer, ref_greedy.token_ids)!r}")
    print(f"  Bridge: {answer_text(tokenizer, got_greedy.token_ids)!r}")
    del parity_engine
    empty_cache(device)

    # Warmup both paths with 1 small call
    _ = generate_batch(
        model, prompts[0], count=2, max_new_tokens=8, temperature=temperature, eos_id=eos_id
    )
    synchronize(device)

    # 1. Baseline: reasoning_lab.generation.generate_batch (per-prompt expand + torch.cat KV)
    synchronize(device)
    t0 = time.perf_counter()
    naive_gen_tokens = 0
    naive_eos = 0
    for p_idx, p in enumerate(prompts):
        samples = generate_batch(
            model,
            p,
            count=group_size,
            max_new_tokens=max_new_tokens,
            temperature=temperature,
            eos_id=eos_id,
            seeds=seeds_per_prompt[p_idx],
        )
        for s in samples:
            naive_gen_tokens += len(s.token_ids)
            if s.finish_reason == "eos":
                naive_eos += 1
    synchronize(device)
    naive_ms = (time.perf_counter() - t0) * 1000.0
    naive_tok_s = naive_gen_tokens / (naive_ms / 1000.0)
    naive_kv_tokens_peak = max(prompt_lens) * group_size + max_new_tokens * group_size
    empty_cache(device)

    # 2. Bridged Engine: Continuous Batching + COW Fork + Cross-Prompt RadixCache + Metal MSL Kernel
    rollout = PagedRolloutEngine(
        model,
        num_kv_blocks=512,
        block_size=16,
        max_seq_len=512,
        max_num_batched_tokens=512,
        max_running_seqs=len(prompts) * group_size,
        enable_prefix_cache=True,
        eviction_policy="lfu",
    )
    # Warmup metal shader & engine
    _, _ = rollout.rollout_group(
        prompts[0], group_size=2, max_new_tokens=4, temperature=0.7, eos_id=eos_id
    )
    rollout.invalidate_prefix_cache()

    _, m_bridge = rollout.rollout_batch(
        prompts,
        group_size=group_size,
        max_new_tokens=max_new_tokens,
        temperature=temperature,
        eos_id=eos_id,
        seeds_per_prompt=seeds_per_prompt,
    )

    # Estimate equivalent KV tokens for naive vs paged (peak_kv_blocks * 16)
    naive_total_prefill = sum(prompt_lens) * 1  # generate_batch already prefills once per prompt
    independent_prefill = sum(prompt_lens) * group_size

    summary = {
        "environment": env,
        "model": "Qwen3-0.6B (real local weights, 28L, H=16, KVH=8, D=128, vocab=151936)",
        "dtype": str(dtype),
        "workload": {
            "num_prompts": len(prompts),
            "group_size": group_size,
            "total_trajectories": len(prompts) * group_size,
            "prompt_lens": prompt_lens,
            "max_new_tokens": max_new_tokens,
        },
        "real_qwen3_greedy_parity": greedy_match,
        "naive_generate_batch": {
            "wall_ms": round(naive_ms, 2),
            "total_generated_tokens": naive_gen_tokens,
            "gen_tok_per_s": round(naive_tok_s, 1),
            "eos_finished": naive_eos,
            "total_prefill_tokens": naive_total_prefill,
            "naive_expanded_kv_tokens_per_prompt_peak": naive_kv_tokens_peak,
        },
        "bridged_paged_engine": {
            "wall_ms": m_bridge.wall_ms,
            "total_generated_tokens": m_bridge.total_generated_tokens,
            "gen_tok_per_s": m_bridge.gen_tok_per_s,
            "eos_finished": m_bridge.eos_finished,
            "total_prefill_tokens": m_bridge.total_prefill_tokens,
            "prefix_cache_hit_tokens": m_bridge.prefix_cache_hit_tokens,
            "prefix_cache_hit_rate_pct": round(m_bridge.prefix_cache_hit_rate * 100.0, 1),
            "peak_kv_blocks": m_bridge.peak_kv_blocks,
            "peak_kv_token_slots": m_bridge.peak_kv_blocks * 16,
            "cow_copies": m_bridge.cow_copies,
        },
        "comparison": {
            "wall_speedup_vs_naive": round(naive_ms / max(m_bridge.wall_ms, 0.1), 2),
            "throughput_speedup_vs_naive": round(m_bridge.gen_tok_per_s / max(naive_tok_s, 0.1), 2),
            "prefill_reduction_vs_independent_x": round(
                independent_prefill / max(1, m_bridge.total_prefill_tokens), 2
            ),
            "prefill_reduction_vs_naive_x": round(
                naive_total_prefill / max(1, m_bridge.total_prefill_tokens), 2
            ),
        },
    }

    print("\n=== Real Qwen3-0.6B GRPO Rollout Benchmark (8 prompts x n=8 = 64 trajectories) ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    out_path = LAB_ROOT / ".local" / "bridge_bench.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nARTIFACT={out_path}")


if __name__ == "__main__":
    main()
