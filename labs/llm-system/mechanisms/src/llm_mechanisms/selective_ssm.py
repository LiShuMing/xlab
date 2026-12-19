"""Phase C1: 40-Line Selective SSM (Mamba Core Recurrence) & Needle-in-a-Haystack Boundary.

Demonstrates BOTH sides of fixed-size recurrent state h_t = A_bar_t * h_{t-1} + B_bar_t * x_t:
  1. The superpower: ZERO KV-cache — O(1) constant state memory & O(1) per-token decode time
     even at L = 16,384 (vs Transformer's O(L) KV growth).
  2. The fundamental information-capacity ceiling: a fixed-dimension state h_t of rank/slots N
     cannot losslessly store K > N arbitrary high-entropy random passcodes (e.g. a random
     6-digit OTP from 100k tokens ago). The exact same bottleneck governs lossy visual token
     compression (e.g. DeepSeek-OCR) and explains why modern long-context architectures adopt
     Hybrid (SSM / Linear Attention + periodic Full Attention layers).
"""

from __future__ import annotations

import math
import time
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F
from infer_engine.device import synchronize


def selective_ssm_recurrence(
    x: torch.Tensor,
    dt: torch.Tensor,
    b_in: torch.Tensor,
    c_in: torch.Tensor,
    a_param: torch.Tensor,
    d_skip: torch.Tensor,
    h_init: torch.Tensor | None = None,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Core ~25-line Selective SSM (Mamba S6) scan: h_t = A_bar_t * h_{t-1} + B_bar_t * x_t.

    Shapes:
      x       : [B, L, D]     input sequence
      dt      : [B, L, D]     positive input-dependent step sizes Delta_t = softplus(...)
      b_in    : [B, L, N]     input-dependent B_t
      c_in    : [B, L, N]     input-dependent C_t
      a_param : [D, N]        negative state decay matrix A = -exp(a_log)
      d_skip  : [D]           residual skip weight D
      h_init  : [B, D, N]     optional initial state (zeros if None)
    Returns:
      y       : [B, L, D]     output sequence
      h_last  : [B, D, N]     final constant-size recurrent state (NO KV cache!)
    """
    bsz, seq_len, d_model = x.shape
    n_state = a_param.shape[1]
    h = (
        torch.zeros((bsz, d_model, n_state), device=x.device, dtype=torch.float32)
        if h_init is None
        else h_init.float()
    )
    a_f = a_param.float()
    d_f = d_skip.float()
    ys: list[torch.Tensor] = []

    for t in range(seq_len):
        x_t = x[:, t, :].float()  # [B, D]
        dt_t = dt[:, t, :].float()  # [B, D]
        b_t = b_in[:, t, :].float()  # [B, N]
        c_t = c_in[:, t, :].float()  # [B, N]

        # Zero-Order Hold (ZOH) discretization: A_bar = exp(dt * A), B_bar * x = (dt * x) * B
        a_bar = torch.exp(dt_t.unsqueeze(-1) * a_f.unsqueeze(0))  # [B, D, N]
        b_bar_x = (dt_t * x_t).unsqueeze(-1) * b_t.unsqueeze(1)  # [B, D, N]
        h = a_bar * h + b_bar_x
        y_t = (h * c_t.unsqueeze(1)).sum(dim=-1) + d_f * x_t  # [B, D]
        ys.append(y_t)

    return torch.stack(ys, dim=1).to(x.dtype), h


class SelectiveSSMLayer(nn.Module):
    """Minimal Mamba-style Selective SSM block with O(1) streaming `.step(x_t, h)`."""

    def __init__(self, d_model: int = 256, d_state: int = 16, seed: int = 42) -> None:
        super().__init__()
        self.d_model = d_model
        self.d_state = d_state
        gen = torch.Generator().manual_seed(seed)
        self.dt_proj = nn.Linear(d_model, d_model, bias=True)
        self.b_proj = nn.Linear(d_model, d_state, bias=False)
        self.c_proj = nn.Linear(d_model, d_state, bias=False)
        # Initialize A = -exp(a_log) strictly negative so state decays stably.
        self.a_log = nn.Parameter(
            torch.log(torch.arange(1, d_state + 1, dtype=torch.float32))
            .unsqueeze(0)
            .repeat(d_model, 1)
        )
        self.d_skip = nn.Parameter(torch.ones(d_model))
        with torch.no_grad():
            for p in (self.dt_proj.weight, self.b_proj.weight, self.c_proj.weight):
                p.normal_(0.0, 1.0 / math.sqrt(d_model), generator=gen)
            self.dt_proj.bias.fill_(-2.0)

    def forward(
        self, x: torch.Tensor, h_init: torch.Tensor | None = None
    ) -> tuple[torch.Tensor, torch.Tensor]:
        dt = F.softplus(self.dt_proj(x))
        b_in = self.b_proj(x)
        c_in = self.c_proj(x)
        a_param = -torch.exp(self.a_log)
        return selective_ssm_recurrence(x, dt, b_in, c_in, a_param, self.d_skip, h_init=h_init)

    @torch.no_grad()
    def step(self, x_t: torch.Tensor, h_prev: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """Single-token O(1) decode step: updates constant-size h_t [B, D, N], ZERO KV cache."""
        y, h_next = self.forward(x_t.unsqueeze(1), h_init=h_prev)
        return y.squeeze(1), h_next

    def state_bytes(self, batch_size: int = 1) -> int:
        return batch_size * self.d_model * self.d_state * 4  # FP32 recurrent state


def benchmark_ssm_vs_kv_scaling(device: torch.device) -> list[dict[str, Any]]:
    """Compare O(1) SSM state vs O(L) Transformer KV cache memory & decode latency (L=256..16384)."""
    d_model, d_state = 1024, 16
    n_heads, n_kv_heads, head_dim = 16, 8, 64
    ssm = SelectiveSSMLayer(d_model=d_model, d_state=d_state).to(device).eval()
    h = torch.zeros((1, d_model, d_state), device=device, dtype=torch.float32)
    x_t = torch.randn((1, d_model), device=device, dtype=torch.float32)
    q_t = torch.randn((1, n_heads, 1, head_dim), device=device, dtype=torch.float32)

    # Warmup
    _, h = ssm.step(x_t, h)
    rows: list[dict[str, Any]] = []
    for ctx_len in (256, 1024, 4096, 16384):
        k_cache = torch.randn(
            (1, n_kv_heads, ctx_len, head_dim), device=device, dtype=torch.float32
        )
        v_cache = torch.randn(
            (1, n_kv_heads, ctx_len, head_dim), device=device, dtype=torch.float32
        )
        _ = F.scaled_dot_product_attention(q_t, k_cache, v_cache, is_causal=False, enable_gqa=True)

        synchronize(device)
        t0 = time.perf_counter()
        for _ in range(20):
            _, h = ssm.step(x_t, h)
        synchronize(device)
        ssm_ms = (time.perf_counter() - t0) * 1000.0 / 20

        t0 = time.perf_counter()
        for _ in range(20):
            _ = F.scaled_dot_product_attention(
                q_t, k_cache, v_cache, is_causal=False, enable_gqa=True
            )
        synchronize(device)
        attn_ms = (time.perf_counter() - t0) * 1000.0 / 20

        # Single-layer KV cache (2 * KVH * L * D * 2B in BF16) vs SSM state (D * N * 4B)
        kv_kb = (2 * n_kv_heads * ctx_len * head_dim * 2) / 1024.0
        ssm_kb = ssm.state_bytes(1) / 1024.0
        rows.append(
            {
                "context_len": ctx_len,
                "kv_cache_kb_per_layer_bf16": round(kv_kb, 1),
                "ssm_state_kb_per_layer_fp32": round(ssm_kb, 1),
                "memory_ratio_kv_over_ssm": round(kv_kb / ssm_kb, 2),
                "attn_decode_ms": round(attn_ms, 3),
                "ssm_step_ms": round(ssm_ms, 3),
            }
        )
    return rows


def needle_in_haystack_capacity_experiment() -> list[dict[str, Any]]:
    """Information-capacity boundary: recalling random 6-digit passcodes from fixed-dim state vs KV.

    Stores K random (key, 6-digit passcode) pairs in:
      1. Exact KV-cache Attention (O(K) memory): exact argmax key match -> 100% recall always.
      2. Fixed-dimension linear/SSM associative state S in R^{N x 6} (rank <= N, O(N) memory):
         accumulates S = sum_i phi(k_i) * v_i^T (with optional exponential decay gamma < 1)
         and reads back v_hat = S^T phi(k_query).
    Proves directly that once K > N (or decay gamma^L -> 0), a fixed-size state cannot losslessly
    recover arbitrary high-entropy random codes — the exact Shannon / rank ceiling of SSMs &
    fixed-token lossy compression (e.g. DeepSeek-OCR).
    """
    gen = torch.Generator().manual_seed(2026)
    num_digits = 6
    rows: list[dict[str, Any]] = []

    for state_dim in (8, 16, 64):
        for num_needles in (4, 16, 64, 128):
            # Random unit keys in R^{state_dim} and random 6-digit passcodes (0..9 per digit)
            keys = F.normalize(torch.randn((num_needles, state_dim), generator=gen), dim=-1)
            codes = torch.randint(0, 10, (num_needles, num_digits), generator=gen)
            # Zero-centered digit values for clean linear readout
            vals = codes.float() - 4.5

            # 1. Exact KV-cache attention lookup (sharp temperature -> exact nearest-key retrieval)
            attn_scores = (keys @ keys.T) * 100.0
            attn_pred = (torch.softmax(attn_scores, dim=-1) @ vals + 4.5).round().clamp(0, 9).long()
            kv_exact_match = float((attn_pred == codes).all(dim=-1).float().mean().item())

            # 2. Fixed-size SSM / Linear-Attention associative state S = K^T V (size [state_dim, 6])
            # Even with optimal pseudo-inverse writing (best possible linear compressor of dim N!),
            # rank(S) <= min(state_dim, num_digits), so K > state_dim MUST suffer cross-talk!
            state_hebbian = keys.T @ vals  # Pure additive SSM update (zero decay gamma=1.0)
            pred_hebbian = (keys @ state_hebbian + 4.5).round().clamp(0, 9).long()
            ssm_hebbian_em = float((pred_hebbian == codes).all(dim=-1).float().mean().item())

            # Optimal ridge/least-squares packing into the same [state_dim, 6] fixed state
            state_opt = torch.linalg.pinv(keys) @ vals
            pred_opt = (keys @ state_opt + 4.5).round().clamp(0, 9).long()
            ssm_opt_em = float((pred_opt == codes).all(dim=-1).float().mean().item())
            ssm_opt_mse = float(((keys @ state_opt) - vals).square().mean().item())

            rows.append(
                {
                    "state_dim_N": state_dim,
                    "num_random_6digit_needles_K": num_needles,
                    "load_factor_K_over_N": round(num_needles / state_dim, 2),
                    "kv_cache_exact_match_pct": round(kv_exact_match * 100.0, 1),
                    "ssm_additive_exact_match_pct": round(ssm_hebbian_em * 100.0, 1),
                    "ssm_optimal_rankN_exact_match_pct": round(ssm_opt_em * 100.0, 1),
                    "ssm_optimal_digit_mse": round(ssm_opt_mse, 4),
                }
            )
    return rows
