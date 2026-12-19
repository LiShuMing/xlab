"""M3.5: Zero-copy PagedAttention Decode Kernel (Apple Metal MSL on MPS + Triton on CUDA).

Eliminates the per-sequence `PagedKVCache.gather_sequence_kv` full-KV copy during decode:
  - On Apple Silicon (`mps`): compiles a single-file Metal Shading Language (MSL) online-softmax
    GQA PagedAttention kernel at runtime via `torch.mps.compile_shader` (zero Xcode build step).
  - On NVIDIA CUDA (`cuda`): dispatches a single-file Triton PagedAttention kernel when Triton
    is installed.
  - On CPU (or when disabled): cleanly falls back to the reference PyTorch gather + SDPA path.
"""

from __future__ import annotations

import math

import torch
import torch.nn.functional as F

try:
    import triton
    import triton.language as tl

    _HAS_TRITON = True
except Exception:
    triton = None
    tl = None
    _HAS_TRITON = False


_METAL_PAGED_ATTN_SRC = """
#include <metal_stdlib>
using namespace metal;

template <typename T>
inline void paged_attn_decode_impl(
    device const T* q,
    device const T* k_pool,
    device const T* v_pool,
    device const int* block_tables,
    device const int* context_lens,
    device T* out,
    constant int* params,
    threadgroup float* q_sh,
    threadgroup float* partial,
    uint3 gid,
    uint3 ltid,
    uint3 tg_size
) {
    // params: [num_heads, num_kv_heads, block_size, head_dim, max_num_blocks]
    int num_heads = params[0];
    int num_kv_heads = params[1];
    int block_size = params[2];
    int head_dim = params[3];
    int max_num_blocks = params[4];

    int seq_idx = int(gid.x);
    int head_idx = int(gid.y);
    int kv_repeat = num_heads / num_kv_heads;
    int kv_head = head_idx / kv_repeat;
    int ctx_len = context_lens[seq_idx];
    float scale = rsqrt(float(head_dim));

    int q_base = (seq_idx * num_heads + head_idx) * head_dim;
    int bt_base = seq_idx * max_num_blocks;
    uint tid = ltid.x;
    uint nt = tg_size.x;

    for (int d = int(tid); d < head_dim; d += int(nt)) {
        q_sh[d] = float(q[q_base + d]);
    }
    threadgroup_barrier(mem_flags::mem_threadgroup);

    float m_i = -INFINITY;
    float l_i = 0.0f;
    // Each thread accumulates up to 4 head_dim lanes (supports head_dim <= 256 with nt = 64).
    float acc0 = 0.0f;
    float acc1 = 0.0f;
    float acc2 = 0.0f;
    float acc3 = 0.0f;
    int d0 = int(tid);
    int d1 = int(tid) + int(nt);
    int d2 = int(tid) + int(nt) * 2;
    int d3 = int(tid) + int(nt) * 3;

    for (int t = 0; t < ctx_len; ++t) {
        int logical_blk = t / block_size;
        int off = t % block_size;
        int bid = block_tables[bt_base + logical_blk];
        int kv_base = (((bid * num_kv_heads + kv_head) * block_size) + off) * head_dim;

        float dot = 0.0f;
        if (d0 < head_dim) dot += q_sh[d0] * float(k_pool[kv_base + d0]);
        if (d1 < head_dim) dot += q_sh[d1] * float(k_pool[kv_base + d1]);
        if (d2 < head_dim) dot += q_sh[d2] * float(k_pool[kv_base + d2]);
        if (d3 < head_dim) dot += q_sh[d3] * float(k_pool[kv_base + d3]);
        partial[tid] = dot;
        threadgroup_barrier(mem_flags::mem_threadgroup);

        for (uint stride = nt >> 1; stride > 0; stride >>= 1) {
            if (tid < stride) {
                partial[tid] += partial[tid + stride];
            }
            threadgroup_barrier(mem_flags::mem_threadgroup);
        }

        float score = partial[0] * scale;
        float m_new = max(m_i, score);
        float alpha = exp(m_i - m_new);
        float p = exp(score - m_new);
        l_i = l_i * alpha + p;
        if (d0 < head_dim) acc0 = acc0 * alpha + p * float(v_pool[kv_base + d0]);
        if (d1 < head_dim) acc1 = acc1 * alpha + p * float(v_pool[kv_base + d1]);
        if (d2 < head_dim) acc2 = acc2 * alpha + p * float(v_pool[kv_base + d2]);
        if (d3 < head_dim) acc3 = acc3 * alpha + p * float(v_pool[kv_base + d3]);
        m_i = m_new;
        threadgroup_barrier(mem_flags::mem_threadgroup);
    }

    float inv_l = (l_i > 0.0f) ? (1.0f / l_i) : 0.0f;
    if (d0 < head_dim) out[q_base + d0] = T(acc0 * inv_l);
    if (d1 < head_dim) out[q_base + d1] = T(acc1 * inv_l);
    if (d2 < head_dim) out[q_base + d2] = T(acc2 * inv_l);
    if (d3 < head_dim) out[q_base + d3] = T(acc3 * inv_l);
}

kernel void paged_attn_f32(
    device const float* q          [[buffer(0)]],
    device const float* k_pool     [[buffer(1)]],
    device const float* v_pool     [[buffer(2)]],
    device const int* block_tables [[buffer(3)]],
    device const int* context_lens [[buffer(4)]],
    device float* out              [[buffer(5)]],
    constant int* params           [[buffer(6)]],
    uint3 gid [[threadgroup_position_in_grid]],
    uint3 ltid [[thread_position_in_threadgroup]],
    uint3 tg_size [[threads_per_threadgroup]]
) {
    threadgroup float q_sh[256];
    threadgroup float partial[64];
    paged_attn_decode_impl<float>(
        q, k_pool, v_pool, block_tables, context_lens, out, params, q_sh, partial, gid, ltid, tg_size
    );
}

kernel void paged_attn_bf16(
    device const bfloat* q         [[buffer(0)]],
    device const bfloat* k_pool    [[buffer(1)]],
    device const bfloat* v_pool    [[buffer(2)]],
    device const int* block_tables [[buffer(3)]],
    device const int* context_lens [[buffer(4)]],
    device bfloat* out             [[buffer(5)]],
    constant int* params           [[buffer(6)]],
    uint3 gid [[threadgroup_position_in_grid]],
    uint3 ltid [[thread_position_in_threadgroup]],
    uint3 tg_size [[threads_per_threadgroup]]
) {
    threadgroup float q_sh[256];
    threadgroup float partial[64];
    paged_attn_decode_impl<bfloat>(
        q, k_pool, v_pool, block_tables, context_lens, out, params, q_sh, partial, gid, ltid, tg_size
    );
}

kernel void paged_attn_f16(
    device const half* q           [[buffer(0)]],
    device const half* k_pool      [[buffer(1)]],
    device const half* v_pool      [[buffer(2)]],
    device const int* block_tables [[buffer(3)]],
    device const int* context_lens [[buffer(4)]],
    device half* out               [[buffer(5)]],
    constant int* params           [[buffer(6)]],
    uint3 gid [[threadgroup_position_in_grid]],
    uint3 ltid [[thread_position_in_threadgroup]],
    uint3 tg_size [[threads_per_threadgroup]]
) {
    threadgroup float q_sh[256];
    threadgroup float partial[64];
    paged_attn_decode_impl<half>(
        q, k_pool, v_pool, block_tables, context_lens, out, params, q_sh, partial, gid, ltid, tg_size
    );
}
"""

_METAL_LIB = None


def _get_metal_lib():
    global _METAL_LIB
    if _METAL_LIB is None:
        _METAL_LIB = torch.mps.compile_shader(_METAL_PAGED_ATTN_SRC)
    return _METAL_LIB


if _HAS_TRITON:

    @triton.jit
    def _triton_paged_attn_kernel(
        q_ptr,
        k_pool_ptr,
        v_pool_ptr,
        block_tables_ptr,
        context_lens_ptr,
        out_ptr,
        stride_qb,
        stride_qh,
        stride_kb,
        stride_kh,
        stride_ks,
        stride_bt,
        kv_repeat: tl.constexpr,
        block_size: tl.constexpr,
        head_dim: tl.constexpr,
        HEAD_DIM_PAD: tl.constexpr,
        scale,
    ):
        seq_idx = tl.program_id(0)
        head_idx = tl.program_id(1)
        kv_head = head_idx // kv_repeat
        ctx_len = tl.load(context_lens_ptr + seq_idx)

        offs_d = tl.arange(0, HEAD_DIM_PAD)
        mask_d = offs_d < head_dim
        q_ptrs = q_ptr + seq_idx * stride_qb + head_idx * stride_qh + offs_d
        q_vec = tl.load(q_ptrs, mask=mask_d, other=0.0).to(tl.float32)

        m_i = -float("inf")
        l_i = 0.0
        acc = tl.zeros([HEAD_DIM_PAD], dtype=tl.float32)

        num_blocks = (ctx_len + block_size - 1) // block_size
        offs_s = tl.arange(0, block_size)
        for blk_idx in range(0, num_blocks):
            bid = tl.load(block_tables_ptr + seq_idx * stride_bt + blk_idx)
            tok_pos = blk_idx * block_size + offs_s
            mask_s = tok_pos < ctx_len
            base_kv = bid * stride_kb + kv_head * stride_kh
            kv_ptrs = base_kv + offs_s[:, None] * stride_ks + offs_d[None, :]
            kv_mask = mask_s[:, None] & mask_d[None, :]
            k_blk = tl.load(k_pool_ptr + kv_ptrs, mask=kv_mask, other=0.0).to(tl.float32)
            v_blk = tl.load(v_pool_ptr + kv_ptrs, mask=kv_mask, other=0.0).to(tl.float32)

            scores = tl.sum(k_blk * q_vec[None, :], axis=1) * scale
            scores = tl.where(mask_s, scores, -float("inf"))
            m_blk = tl.max(scores, axis=0)
            m_new = tl.maximum(m_i, m_blk)
            alpha = tl.exp(m_i - m_new)
            p = tl.exp(scores - m_new)
            l_i = l_i * alpha + tl.sum(p, axis=0)
            acc = acc * alpha + tl.sum(p[:, None] * v_blk, axis=0)
            m_i = m_new

        out_vec = acc / l_i
        out_ptrs = out_ptr + seq_idx * stride_qb + head_idx * stride_qh + offs_d
        tl.store(out_ptrs, out_vec, mask=mask_d)


def has_paged_attention_kernel(device: torch.device | str) -> bool:
    """Return True if a zero-copy GPU PagedAttention decode kernel is available for `device`."""
    dev = torch.device(device)
    if dev.type == "mps":
        return bool(torch.backends.mps.is_available() and hasattr(torch.mps, "compile_shader"))
    if dev.type == "cuda":
        return bool(torch.cuda.is_available() and _HAS_TRITON)
    return False


def paged_attention_decode_reference(
    q: torch.Tensor,
    k_pool: torch.Tensor,
    v_pool: torch.Tensor,
    block_tables: torch.Tensor,
    context_lens: torch.Tensor,
) -> torch.Tensor:
    """Exact reference PyTorch implementation gathering KV blocks per sequence + SDPA."""
    num_seqs, num_heads, head_dim = q.shape
    _, num_kv_heads, block_size, _ = k_pool.shape
    kv_repeat = num_heads // num_kv_heads
    out = torch.empty_like(q)
    for s in range(num_seqs):
        ctx_len = int(context_lens[s].item())
        nblks = (ctx_len + block_size - 1) // block_size
        idx = block_tables[s, :nblks].long()
        k_seq = (
            k_pool.index_select(0, idx)
            .permute(1, 0, 2, 3)
            .reshape(1, num_kv_heads, nblks * block_size, head_dim)[:, :, :ctx_len, :]
        )
        v_seq = (
            v_pool.index_select(0, idx)
            .permute(1, 0, 2, 3)
            .reshape(1, num_kv_heads, nblks * block_size, head_dim)[:, :, :ctx_len, :]
        )
        if kv_repeat > 1:
            k_seq = k_seq.repeat_interleave(kv_repeat, dim=1)
            v_seq = v_seq.repeat_interleave(kv_repeat, dim=1)
        out[s] = (
            F.scaled_dot_product_attention(q[s : s + 1].unsqueeze(2), k_seq, v_seq, is_causal=False)
            .squeeze(0)
            .squeeze(1)
        )
    return out


def paged_attention_decode(
    q: torch.Tensor,
    k_pool: torch.Tensor,
    v_pool: torch.Tensor,
    block_tables: torch.Tensor,
    context_lens: torch.Tensor,
) -> torch.Tensor:
    """Zero-copy GQA PagedAttention decode over `q [B, H, D]` and physical pools `[NB, KVH, BS, D]`.

    Dispatches Metal MSL on Apple Silicon MPS, Triton on NVIDIA CUDA, and reference SDPA on CPU.
    """
    q = q.contiguous()
    num_seqs, num_heads, head_dim = q.shape
    _, num_kv_heads, block_size, _ = k_pool.shape
    max_num_blocks = block_tables.shape[1]

    if q.device.type == "mps" and head_dim <= 256 and hasattr(torch.mps, "compile_shader"):
        fn_map = {
            torch.float32: "paged_attn_f32",
            torch.bfloat16: "paged_attn_bf16",
            torch.float16: "paged_attn_f16",
        }
        fn_name = fn_map.get(q.dtype)
        if fn_name is not None:
            lib = _get_metal_lib()
            out = torch.empty_like(q)
            params = torch.tensor(
                [num_heads, num_kv_heads, block_size, head_dim, max_num_blocks],
                device=q.device,
                dtype=torch.int32,
            )
            tg = 64
            getattr(lib, fn_name)(
                q,
                k_pool.contiguous(),
                v_pool.contiguous(),
                block_tables.contiguous(),
                context_lens.contiguous(),
                out,
                params,
                threads=(num_seqs * tg, num_heads, 1),
                group_size=(tg, 1, 1),
            )
            return out

    if q.device.type == "cuda" and _HAS_TRITON and (block_size & (block_size - 1)) == 0:
        out = torch.empty_like(q)
        head_dim_pad = 1 << (head_dim - 1).bit_length()
        kv_repeat = num_heads // num_kv_heads
        grid = (num_seqs, num_heads)
        _triton_paged_attn_kernel[grid](
            q,
            k_pool,
            v_pool,
            block_tables,
            context_lens,
            out,
            q.stride(0),
            q.stride(1),
            k_pool.stride(0),
            k_pool.stride(1),
            k_pool.stride(2),
            block_tables.stride(0),
            kv_repeat=kv_repeat,
            block_size=block_size,
            head_dim=head_dim,
            HEAD_DIM_PAD=head_dim_pad,
            scale=1.0 / math.sqrt(head_dim),
        )
        return out

    return paged_attention_decode_reference(q, k_pool, v_pool, block_tables, context_lens)
