"""Phase B1: 2D Tiled Online Softmax -> Metal MSL & Triton FlashAttention-2 Forward.

Demonstrates how FlashAttention eliminates the O(N^2) attention matrix from HBM:
  1. `tiled_online_softmax_attention`: ~30-line pure PyTorch 2D tiled Online Softmax
     explicitly maintaining (m_i, l_i, O_i) and rescaling by exp(m_old - m_new).
  2. Native Metal Shading Language (MSL) FlashAttention-2 forward kernel via
     `torch.mps.compile_shader` for Apple Silicon GPUs (threadgroup SRAM K/V tiles).
  3. Native Triton FlashAttention-2 forward kernel for NVIDIA CUDA GPUs.
  4. FP32 parity against `F.scaled_dot_product_attention` (< 1e-5) + N=512..8192 peak
     memory & Roofline arithmetic-intensity comparison.
"""

from __future__ import annotations

import math
from typing import Any

import torch
import torch.nn.functional as F
from infer_engine.device import synchronize

# ---------------------------------------------------------------------------
# 1. Pure PyTorch Reference: Standard O(N^2) vs 30-Line 2D Tiled Online Softmax
# ---------------------------------------------------------------------------


def standard_attention(
    q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, *, causal: bool = True
) -> torch.Tensor:
    """Naive materialized attention: explicitly allocates the [B, H, N, N] score matrix."""
    n = q.shape[2]
    scale = 1.0 / math.sqrt(q.shape[-1])
    scores = torch.matmul(q.float(), k.float().transpose(-2, -1)) * scale
    if causal:
        mask = torch.triu(torch.ones((n, n), device=q.device, dtype=torch.bool), diagonal=1)
        scores = scores.masked_fill(mask, float("-inf"))
    probs = torch.softmax(scores, dim=-1)
    return torch.matmul(probs, v.float()).to(q.dtype)


def tiled_online_softmax_attention(
    q: torch.Tensor,
    k: torch.Tensor,
    v: torch.Tensor,
    *,
    block_q: int = 64,
    block_kv: int = 64,
    causal: bool = True,
) -> torch.Tensor:
    """30-line 2D Tiled Online Softmax Attention (exact FlashAttention-2 math, O(N) peak HBM)."""
    bsz, n_heads, seq_len, head_dim = q.shape
    scale = 1.0 / math.sqrt(head_dim)
    out = torch.zeros((bsz, n_heads, seq_len, head_dim), device=q.device, dtype=torch.float32)

    for q0 in range(0, seq_len, block_q):
        q1 = min(q0 + block_q, seq_len)
        q_blk = q[:, :, q0:q1, :].float()
        m_i = torch.full((bsz, n_heads, q1 - q0, 1), float("-inf"), device=q.device)
        l_i = torch.zeros((bsz, n_heads, q1 - q0, 1), device=q.device)
        o_i = torch.zeros((bsz, n_heads, q1 - q0, head_dim), device=q.device)

        kv_limit = q1 if causal else seq_len
        for k0 in range(0, kv_limit, block_kv):
            k1 = min(k0 + block_kv, kv_limit)
            s_blk = torch.matmul(q_blk, k[:, :, k0:k1, :].float().transpose(-2, -1)) * scale
            if causal and k1 > q0:
                q_pos = torch.arange(q0, q1, device=q.device)[:, None]
                k_pos = torch.arange(k0, k1, device=q.device)[None, :]
                s_blk = s_blk.masked_fill(k_pos > q_pos, float("-inf"))

            m_blk = s_blk.max(dim=-1, keepdim=True).values
            m_new = torch.maximum(m_i, m_blk)
            alpha = torch.exp(m_i - m_new)
            p_blk = torch.exp(s_blk - m_new)
            l_i = l_i * alpha + p_blk.sum(dim=-1, keepdim=True)
            o_i = o_i * alpha + torch.matmul(p_blk, v[:, :, k0:k1, :].float())
            m_i = m_new

        out[:, :, q0:q1, :] = o_i / l_i

    return out.to(q.dtype)


# ---------------------------------------------------------------------------
# 2. Native Apple Silicon Metal Shading Language (MSL) FlashAttention-2 Forward
# ---------------------------------------------------------------------------

_METAL_FA_SOURCE = r"""
#include <metal_stdlib>
using namespace metal;

constant uint FA_BR = 32;
constant uint FA_BC = 16;
constant uint FA_MAX_D = 128;

template <typename T>
inline void flash_attn_fwd_impl(
    device const T* Q,
    device const T* K,
    device const T* V,
    device T* O,
    constant int* meta,  // [seq_len, head_dim, causal]
    uint3 gid,
    uint3 ltid,
    threadgroup float* k_sh,
    threadgroup float* v_sh
) {
    const int N = meta[0];
    const int D = meta[1];
    const int causal = meta[2];
    const int bh = int(gid.y);
    const int q_tile = int(gid.x);
    const int tid = int(ltid.x);
    const int q_idx = q_tile * int(FA_BR) + tid;
    const float scale = rsqrt(float(D));
    const int bh_off = bh * N * D;

    float q_reg[FA_MAX_D];
    float acc[FA_MAX_D];
    for (int d = 0; d < D; ++d) {
        q_reg[d] = (q_idx < N) ? float(Q[bh_off + q_idx * D + d]) : 0.0f;
        acc[d] = 0.0f;
    }

    float m_i = -INFINITY;
    float l_i = 0.0f;
    const int q_tile_end = min((q_tile + 1) * int(FA_BR), N);
    const int kv_limit = causal ? q_tile_end : N;

    for (int k0 = 0; k0 < kv_limit; k0 += int(FA_BC)) {
        const int tile_k = min(int(FA_BC), kv_limit - k0);
        // Cooperatively load K/V tile [FA_BC, D] into fast on-chip threadgroup SRAM.
        for (int idx = tid; idx < tile_k * D; idx += int(FA_BR)) {
            int r = idx / D;
            int d = idx - r * D;
            int src = bh_off + (k0 + r) * D + d;
            k_sh[idx] = float(K[src]);
            v_sh[idx] = float(V[src]);
        }
        threadgroup_barrier(mem_flags::mem_threadgroup);

        if (q_idx < N) {
            int valid_k = causal ? min(tile_k, max(0, q_idx - k0 + 1)) : tile_k;
            float s_row[FA_BC];
            float m_blk = -INFINITY;
            for (int j = 0; j < valid_k; ++j) {
                float dot = 0.0f;
                const int row_off = j * D;
                for (int d = 0; d < D; ++d) {
                    dot += q_reg[d] * k_sh[row_off + d];
                }
                float s = dot * scale;
                s_row[j] = s;
                m_blk = max(m_blk, s);
            }
            if (valid_k > 0) {
                float m_new = max(m_i, m_blk);
                float alpha = exp(m_i - m_new);
                float l_blk = 0.0f;
                for (int d = 0; d < D; ++d) acc[d] *= alpha;
                for (int j = 0; j < valid_k; ++j) {
                    float p = exp(s_row[j] - m_new);
                    l_blk += p;
                    const int row_off = j * D;
                    for (int d = 0; d < D; ++d) {
                        acc[d] += p * v_sh[row_off + d];
                    }
                }
                l_i = l_i * alpha + l_blk;
                m_i = m_new;
            }
        }
        threadgroup_barrier(mem_flags::mem_threadgroup);
    }

    if (q_idx < N) {
        float inv_l = (l_i > 0.0f) ? (1.0f / l_i) : 0.0f;
        for (int d = 0; d < D; ++d) {
            O[bh_off + q_idx * D + d] = T(acc[d] * inv_l);
        }
    }
}

kernel void flash_attn_fwd_f32(
    device const float* Q [[buffer(0)]],
    device const float* K [[buffer(1)]],
    device const float* V [[buffer(2)]],
    device float* O [[buffer(3)]],
    constant int* meta [[buffer(4)]],
    uint3 gid [[threadgroup_position_in_grid]],
    uint3 ltid [[thread_position_in_threadgroup]]
) {
    threadgroup float k_sh[FA_BC * FA_MAX_D];
    threadgroup float v_sh[FA_BC * FA_MAX_D];
    flash_attn_fwd_impl<float>(Q, K, V, O, meta, gid, ltid, k_sh, v_sh);
}

kernel void flash_attn_fwd_bf16(
    device const bfloat* Q [[buffer(0)]],
    device const bfloat* K [[buffer(1)]],
    device const bfloat* V [[buffer(2)]],
    device bfloat* O [[buffer(3)]],
    constant int* meta [[buffer(4)]],
    uint3 gid [[threadgroup_position_in_grid]],
    uint3 ltid [[thread_position_in_threadgroup]]
) {
    threadgroup float k_sh[FA_BC * FA_MAX_D];
    threadgroup float v_sh[FA_BC * FA_MAX_D];
    flash_attn_fwd_impl<bfloat>(Q, K, V, O, meta, gid, ltid, k_sh, v_sh);
}
"""

_METAL_FA_LIB: Any = None


def _get_metal_fa_lib() -> Any:
    global _METAL_FA_LIB
    if _METAL_FA_LIB is None:
        _METAL_FA_LIB = torch.mps.compile_shader(_METAL_FA_SOURCE)
    return _METAL_FA_LIB


def _flash_attention_metal(
    q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, causal: bool
) -> torch.Tensor:
    bsz, n_heads, seq_len, head_dim = q.shape
    if head_dim > 128:
        return tiled_online_softmax_attention(q, k, v, causal=causal)
    q_c = q.contiguous()
    k_c = k.contiguous()
    v_c = v.contiguous()
    out = torch.empty_like(q_c)
    meta = torch.tensor([seq_len, head_dim, 1 if causal else 0], device=q.device, dtype=torch.int32)
    lib = _get_metal_fa_lib()
    fn = lib.flash_attn_fwd_bf16 if q.dtype == torch.bfloat16 else lib.flash_attn_fwd_f32
    br = 32
    n_tiles = (seq_len + br - 1) // br
    fn(q_c, k_c, v_c, out, meta, threads=(n_tiles * br, bsz * n_heads, 1), group_size=(br, 1, 1))
    return out


# ---------------------------------------------------------------------------
# 3. Native NVIDIA CUDA Triton FlashAttention-2 Forward (~60 lines)
# ---------------------------------------------------------------------------

try:
    import triton
    import triton.language as tl

    @triton.jit
    def _triton_flash_attn_fwd_kernel(
        q_ptr,
        k_ptr,
        v_ptr,
        o_ptr,
        stride_bh,
        stride_n,
        stride_d,
        seq_len,
        scale,
        CAUSAL: tl.constexpr,
        HEAD_DIM: tl.constexpr,
        BLOCK_M: tl.constexpr,
        BLOCK_N: tl.constexpr,
        INPUT_PRECISION: tl.constexpr,
    ):
        pid_m = tl.program_id(0)
        pid_bh = tl.program_id(1)
        offs_m = pid_m * BLOCK_M + tl.arange(0, BLOCK_M)
        offs_d = tl.arange(0, HEAD_DIM)
        base = pid_bh * stride_bh
        q_ptrs = q_ptr + base + offs_m[:, None] * stride_n + offs_d[None, :] * stride_d
        q = tl.load(q_ptrs, mask=offs_m[:, None] < seq_len, other=0.0).to(tl.float32)

        m_i = tl.full([BLOCK_M], float("-inf"), dtype=tl.float32)
        l_i = tl.zeros([BLOCK_M], dtype=tl.float32)
        acc = tl.zeros([BLOCK_M, HEAD_DIM], dtype=tl.float32)

        kv_end = (pid_m + 1) * BLOCK_M if CAUSAL else seq_len
        kv_end = tl.minimum(kv_end, seq_len)
        for k0 in range(0, kv_end, BLOCK_N):
            offs_n = k0 + tl.arange(0, BLOCK_N)
            k_mask = offs_n < seq_len
            k = tl.load(
                k_ptr + base + offs_n[:, None] * stride_n + offs_d[None, :] * stride_d,
                mask=k_mask[:, None],
                other=0.0,
            ).to(tl.float32)
            v = tl.load(
                v_ptr + base + offs_n[:, None] * stride_n + offs_d[None, :] * stride_d,
                mask=k_mask[:, None],
                other=0.0,
            ).to(tl.float32)
            qk = tl.dot(q, tl.trans(k), input_precision=INPUT_PRECISION) * scale
            if CAUSAL:
                qk = tl.where(offs_m[:, None] >= offs_n[None, :], qk, float("-inf"))
            else:
                qk = tl.where(k_mask[None, :], qk, float("-inf"))
            m_blk = tl.max(qk, axis=1)
            m_new = tl.maximum(m_i, m_blk)
            alpha = tl.exp(m_i - m_new)
            p = tl.exp(qk - m_new[:, None])
            l_i = l_i * alpha + tl.sum(p, axis=1)
            acc = acc * alpha[:, None] + tl.dot(p, v, input_precision=INPUT_PRECISION)
            m_i = m_new

        o = acc / l_i[:, None]
        o_ptrs = o_ptr + base + offs_m[:, None] * stride_n + offs_d[None, :] * stride_d
        tl.store(o_ptrs, o.to(o_ptr.dtype.element_ty), mask=offs_m[:, None] < seq_len)

    _HAS_TRITON = True
except Exception:
    _HAS_TRITON = False


def _flash_attention_triton(
    q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, causal: bool
) -> torch.Tensor:
    bsz, n_heads, seq_len, head_dim = q.shape
    q_c = q.contiguous().view(bsz * n_heads, seq_len, head_dim)
    k_c = k.contiguous().view(bsz * n_heads, seq_len, head_dim)
    v_c = v.contiguous().view(bsz * n_heads, seq_len, head_dim)
    out = torch.empty_like(q_c)
    block_m, block_n = 64, 64
    # Use IEEE FP32 matmul for FP32 inputs (Triton defaults to TF32 on Ampere/Hopper/Blackwell),
    # while keeping TF32 Tensor Cores for 16-bit inputs whose mantissa is already <= 10 bits.
    input_precision = "ieee" if q.dtype == torch.float32 else "tf32"
    grid = ((seq_len + block_m - 1) // block_m, bsz * n_heads)
    _triton_flash_attn_fwd_kernel[grid](
        q_c,
        k_c,
        v_c,
        out,
        q_c.stride(0),
        q_c.stride(1),
        q_c.stride(2),
        seq_len,
        1.0 / math.sqrt(head_dim),
        CAUSAL=causal,
        HEAD_DIM=head_dim,
        BLOCK_M=block_m,
        BLOCK_N=block_n,
        INPUT_PRECISION=input_precision,
    )
    return out.view(bsz, n_heads, seq_len, head_dim)


# ---------------------------------------------------------------------------
# 4. Unified Dispatcher & Roofline Analysis
# ---------------------------------------------------------------------------


def flash_attention_forward(
    q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, *, causal: bool = True
) -> torch.Tensor:
    """Dispatch FlashAttention-2 forward: Metal MSL on MPS, Triton on CUDA, tiled PyTorch on CPU."""
    if q.device.type == "mps" and q.dtype in (torch.float32, torch.bfloat16):
        return _flash_attention_metal(q, k, v, causal=causal)
    if q.device.type == "cuda" and _HAS_TRITON:
        return _flash_attention_triton(q, k, v, causal=causal)
    return tiled_online_softmax_attention(q, k, v, causal=causal)


def theoretical_roofline_stats(
    bsz: int, n_heads: int, seq_len: int, head_dim: int, elem_bytes: int, causal: bool = True
) -> dict[str, float]:
    """Compare theoretical HBM traffic & arithmetic intensity (FLOPs/Byte): Standard vs Flash."""
    # Causal skips half of the attention matrix FLOPs: 2 * (2 * N^2 * D) * 0.5 = 2 * N^2 * D
    flops = bsz * n_heads * (2.0 if causal else 4.0) * (seq_len**2) * head_dim
    # Standard: read Q,K,V + write O (4*N*D) + write/read S and P in FP32 (4*N^2*4B)
    std_bytes = bsz * n_heads * (4 * seq_len * head_dim * elem_bytes + 4 * (seq_len**2) * 4)
    # FlashAttention: single HBM pass reading Q,K,V and writing O (no N^2 materialization!)
    flash_bytes = bsz * n_heads * (4 * seq_len * head_dim * elem_bytes)
    return {
        "flops_g": round(flops / 1e9, 3),
        "std_hbm_mb": round(std_bytes / (1024**2), 2),
        "flash_hbm_mb": round(flash_bytes / (1024**2), 2),
        "hbm_reduction_x": round(std_bytes / max(flash_bytes, 1), 2),
        "std_ai_flops_per_byte": round(flops / max(std_bytes, 1), 2),
        "flash_ai_flops_per_byte": round(flops / max(flash_bytes, 1), 2),
    }


def benchmark_flash_attention(device: torch.device) -> list[dict[str, Any]]:
    """Benchmark Standard O(N^2) vs Metal/Triton FlashAttention vs PyTorch SDPA for N=512..8192."""
    import time

    dtype = torch.bfloat16 if device.type in ("mps", "cuda") else torch.float32
    elem_bytes = 2 if dtype == torch.bfloat16 else 4
    bsz, n_heads, head_dim = 1, 8, 64
    rows: list[dict[str, Any]] = []

    for seq_len in (512, 1024, 2048, 4096, 8192):
        torch.manual_seed(seq_len)
        q = torch.randn(bsz, n_heads, seq_len, head_dim, device=device, dtype=dtype)
        k = torch.randn(bsz, n_heads, seq_len, head_dim, device=device, dtype=dtype)
        v = torch.randn(bsz, n_heads, seq_len, head_dim, device=device, dtype=dtype)

        # Warmup
        ref = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        fa = flash_attention_forward(q, k, v, causal=True)
        max_diff = float((fa.float() - ref.float()).abs().max().item())

        # Standard O(N^2) attention (skip at N=8192 if > 4GB temp allocation would thrash)
        std_ms: float | None = None
        std_peak_mb: float | None = None
        if seq_len <= 4096:
            _ = standard_attention(q, k, v, causal=True)
            synchronize(device)
            t0 = time.perf_counter()
            for _ in range(3):
                _ = standard_attention(q, k, v, causal=True)
            synchronize(device)
            std_ms = round((time.perf_counter() - t0) * 1000.0 / 3, 2)
            # Peak extra HBM for S + P FP32 tensors: 2 * B * H * N * N * 4B
            std_peak_mb = round(2 * bsz * n_heads * seq_len * seq_len * 4 / (1024**2), 1)

        synchronize(device)
        t0 = time.perf_counter()
        iters = 5 if seq_len <= 2048 else 3
        for _ in range(iters):
            _ = flash_attention_forward(q, k, v, causal=True)
        synchronize(device)
        fa_ms = round((time.perf_counter() - t0) * 1000.0 / iters, 2)

        t0 = time.perf_counter()
        for _ in range(iters):
            _ = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        synchronize(device)
        sdpa_ms = round((time.perf_counter() - t0) * 1000.0 / iters, 2)

        roof = theoretical_roofline_stats(bsz, n_heads, seq_len, head_dim, elem_bytes, causal=True)
        rows.append(
            {
                "seq_len": seq_len,
                "dtype": str(dtype),
                "backend": "metal_msl"
                if device.type == "mps"
                else ("triton" if device.type == "cuda" and _HAS_TRITON else "pytorch_tiled"),
                "max_abs_diff_vs_sdpa": round(max_diff, 6),
                "std_attn_ms": std_ms,
                "flash_attn_ms": fa_ms,
                "sdpa_ms": sdpa_ms,
                "speedup_vs_std": round(std_ms / max(fa_ms, 0.01), 2) if std_ms else None,
                "std_extra_score_matrix_mb": std_peak_mb,
                **roof,
            }
        )
    return rows
