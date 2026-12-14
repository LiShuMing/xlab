"""Run all Phase B (FlashAttention, Ring/Striped) & Phase C (Selective SSM) benchmarks."""

from __future__ import annotations

import json
from pathlib import Path
import torch
import torch.nn.functional as F

from infer_engine.device import probe_device_env, resolve_device
from llm_mechanisms.flash_attention import benchmark_flash_attention
from llm_mechanisms.ring_attention import ring_attention_simulate
from llm_mechanisms.selective_ssm import (
    benchmark_ssm_vs_kv_scaling,
    needle_in_haystack_capacity_experiment,
)

SYSTEM_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    device = resolve_device("auto")
    env = probe_device_env(device)
    print(f"Device: {env['device_name']} [{env['arch_tag']}] ({env['total_memory_gib']} GiB)")

    print("\n--- B1: FlashAttention-2 Forward (Metal MSL / Triton) vs Standard O(N^2) vs SDPA ---")
    b1 = benchmark_flash_attention(device)
    print(json.dumps(b1, indent=2))

    print("\n--- B2: RingAttention (Contiguous) vs Striped Attention (Causal P=4, N=512) ---")
    torch.manual_seed(42)
    q = torch.randn(1, 8, 512, 64, device=device, dtype=torch.float32)
    k = torch.randn(1, 8, 512, 64, device=device, dtype=torch.float32)
    v = torch.randn(1, 8, 512, 64, device=device, dtype=torch.float32)
    ref = F.scaled_dot_product_attention(q, k, v, is_causal=True)
    out_ring, s_ring = ring_attention_simulate(q, k, v, num_ranks=4, causal=True, striped=False)
    out_stripe, s_stripe = ring_attention_simulate(q, k, v, num_ranks=4, causal=True, striped=True)
    b2 = {
        "contiguous_ring": {
            "max_abs_diff": round(float((out_ring - ref).abs().max().item()), 7),
            "per_rank_valid_pairs": s_ring.per_rank_valid_pairs,
            "per_rank_active_steps": s_ring.per_rank_active_steps,
            "load_imbalance_ratio": s_ring.load_imbalance_ratio,
        },
        "striped_ring": {
            "max_abs_diff": round(float((out_stripe - ref).abs().max().item()), 7),
            "per_rank_valid_pairs": s_stripe.per_rank_valid_pairs,
            "per_rank_active_steps": s_stripe.per_rank_active_steps,
            "load_imbalance_ratio": s_stripe.load_imbalance_ratio,
        },
    }
    print(json.dumps(b2, indent=2))

    print("\n--- C1a: Selective SSM O(1) State vs Transformer O(L) KV Cache (L=256..16384) ---")
    c1a = benchmark_ssm_vs_kv_scaling(device)
    print(json.dumps(c1a, indent=2))

    print("\n--- C1b: Needle-in-a-Haystack Random 6-Digit Passcode Capacity Boundary ---")
    c1b = needle_in_haystack_capacity_experiment()
    print(json.dumps(c1b, indent=2))

    out_path = SYSTEM_ROOT / ".local" / "mechanisms_bench.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            {
                "environment": env,
                "b1_flash_attention": b1,
                "b2_ring_vs_striped_attention": b2,
                "c1a_ssm_vs_kv_scaling": c1a,
                "c1b_needle_capacity_boundary": c1b,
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
