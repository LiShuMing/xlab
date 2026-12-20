"""Unit & parity tests for Phase B (FlashAttention, Ring/Striped Attention) & Phase C (Selective SSM)."""

from __future__ import annotations

import os
import unittest

import torch
import torch.nn.functional as F
from infer_engine.device import resolve_device
from llm_mechanisms.flash_attention import (
    flash_attention_forward,
    standard_attention,
    tiled_online_softmax_attention,
)
from llm_mechanisms.ring_attention import ring_attention_simulate
from llm_mechanisms.selective_ssm import (
    SelectiveSSMLayer,
    needle_in_haystack_capacity_experiment,
)


class MechanismsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.device = resolve_device(os.environ.get("LLM_SYSTEM_TEST_DEVICE", "auto"))

    def test_b1_flash_attention_fp32_and_bf16_parity_against_sdpa(self) -> None:
        """Tiled Online Softmax & Metal MSL/Triton FlashAttention match _sdpa (< 1e-5 in FP32)."""
        torch.manual_seed(11)
        for causal in (True, False):
            # Non-tile-aligned seq_len=147 exercises partial boundary tiles too!
            q = torch.randn(2, 4, 147, 64, device=self.device, dtype=torch.float32)
            k = torch.randn(2, 4, 147, 64, device=self.device, dtype=torch.float32)
            v = torch.randn(2, 4, 147, 64, device=self.device, dtype=torch.float32)

            ref = F.scaled_dot_product_attention(q, k, v, is_causal=causal)
            std = standard_attention(q, k, v, causal=causal)
            tiled = tiled_online_softmax_attention(q, k, v, block_q=32, block_kv=16, causal=causal)
            kernel = flash_attention_forward(q, k, v, causal=causal)

            self.assertLess((std - ref).abs().max().item(), 1e-5)
            self.assertLess((tiled - ref).abs().max().item(), 1e-5)
            self.assertLess((kernel - ref).abs().max().item(), 1e-5)

        if self.device.type in ("mps", "cuda"):
            q_bf = torch.randn(1, 4, 256, 64, device=self.device, dtype=torch.bfloat16)
            k_bf = torch.randn(1, 4, 256, 64, device=self.device, dtype=torch.bfloat16)
            v_bf = torch.randn(1, 4, 256, 64, device=self.device, dtype=torch.bfloat16)
            ref_fp32 = F.scaled_dot_product_attention(
                q_bf.float(), k_bf.float(), v_bf.float(), is_causal=True
            )
            ref_bf = F.scaled_dot_product_attention(q_bf, k_bf, v_bf, is_causal=True)
            fa_bf = flash_attention_forward(q_bf, k_bf, v_bf, causal=True)
            self.assertLess((fa_bf.float() - ref_fp32).abs().max().item(), 1e-2)
            self.assertLess((fa_bf.float() - ref_bf.float()).abs().max().item(), 2e-2)

    def test_b2_ring_and_striped_attention_parity_and_causal_load_balance(self) -> None:
        """RingAttention & Striped Attention match full SDPA (< 1e-5); Striped fixes causal skew."""
        torch.manual_seed(22)
        q = torch.randn(2, 4, 128, 32, device=self.device, dtype=torch.float32)
        k = torch.randn(2, 4, 128, 32, device=self.device, dtype=torch.float32)
        v = torch.randn(2, 4, 128, 32, device=self.device, dtype=torch.float32)

        ref_causal = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        out_ring, stats_ring = ring_attention_simulate(
            q, k, v, num_ranks=4, causal=True, striped=False
        )
        out_striped, stats_striped = ring_attention_simulate(
            q, k, v, num_ranks=4, causal=True, striped=True
        )
        self.assertLess((out_ring - ref_causal).abs().max().item(), 1e-5)
        self.assertLess((out_striped - ref_causal).abs().max().item(), 1e-5)

        # Contiguous sharding under causal mask has severe rank imbalance (> 3.5x);
        # Striped sharding balances active pairs across all 4 ranks to ~1.0x!
        self.assertGreater(stats_ring.load_imbalance_ratio, 3.5)
        self.assertLess(stats_striped.load_imbalance_ratio, 1.1)

        # Non-causal parity check as well.
        ref_full = F.scaled_dot_product_attention(q, k, v, is_causal=False)
        out_full, stats_full = ring_attention_simulate(
            q, k, v, num_ranks=4, causal=False, striped=False
        )
        self.assertLess((out_full - ref_full).abs().max().item(), 1e-5)
        self.assertEqual(stats_full.load_imbalance_ratio, 1.0)

    def test_c1_selective_ssm_streaming_parity_and_capacity_boundary(self) -> None:
        """Token-by-token O(1) SSM step() matches full sequence scan; K > N exceeds rank-N state."""
        torch.manual_seed(33)
        ssm = SelectiveSSMLayer(d_model=32, d_state=8).to(self.device).eval()
        x = torch.randn(2, 25, 32, device=self.device, dtype=torch.float32)

        y_scan, h_scan = ssm(x)
        h = torch.zeros((2, 32, 8), device=self.device, dtype=torch.float32)
        step_outs = []
        for t in range(x.shape[1]):
            y_t, h = ssm.step(x[:, t, :], h)
            step_outs.append(y_t)
        y_stream = torch.stack(step_outs, dim=1)

        self.assertLess((y_stream - y_scan).abs().max().item(), 1e-5)
        self.assertLess((h - h_scan).abs().max().item(), 1e-5)

        # Capacity boundary: K <= N achieves 100% optimal recall; K >> N drops sharply vs KV cache.
        rows = needle_in_haystack_capacity_experiment()
        by_key = {(r["state_dim_N"], r["num_random_6digit_needles_K"]): r for r in rows}
        self.assertEqual(by_key[(16, 4)]["ssm_optimal_rankN_exact_match_pct"], 100.0)
        self.assertEqual(by_key[(8, 128)]["kv_cache_exact_match_pct"], 100.0)
        self.assertLess(by_key[(8, 128)]["ssm_optimal_rankN_exact_match_pct"], 25.0)


if __name__ == "__main__":
    unittest.main()
