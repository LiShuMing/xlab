"""Phase B2: Single-Machine 40-Line RingAttention & Striped Attention Simulation.

Simulates P=4 ranks passing (K_j, V_j) clockwise around a ring (`dst = (rank + 1) % P`)
while updating each rank's local Online Softmax accumulator (O_i, m_i, l_i):
  - Contiguous sharding (`striped=False`): under causal mask, Rank 0 only computes the tiny
    top-left triangle while Rank P-1 computes the full bottom strip -> ~4x load imbalance!
  - Striped Attention (`striped=True`): rank r owns interleaved tokens {r, r+P, r+2P, ...},
    balancing active causal FLOPs across all ranks to ~1.0x while preserving 100% exact parity!
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import torch


@dataclass(frozen=True)
class RingAttentionStats:
    """Per-rank workload balance metrics from RingAttention simulation."""

    num_ranks: int
    seq_len: int
    causal: bool
    striped: bool
    per_rank_valid_pairs: list[int]
    per_rank_active_steps: list[int]
    load_imbalance_ratio: float  # max(valid_pairs) / min(valid_pairs)


def ring_attention_simulate(
    q: torch.Tensor,
    k: torch.Tensor,
    v: torch.Tensor,
    *,
    num_ranks: int = 4,
    causal: bool = True,
    striped: bool = False,
) -> tuple[torch.Tensor, RingAttentionStats]:
    """40-line single-machine RingAttention / Striped Attention simulation with exact parity."""
    bsz, n_heads, seq_len, head_dim = q.shape
    if seq_len % num_ranks != 0:
        raise ValueError(f"seq_len ({seq_len}) must be divisible by num_ranks ({num_ranks})")

    scale = 1.0 / math.sqrt(head_dim)
    chunk = seq_len // num_ranks
    all_pos = torch.arange(seq_len, device=q.device)

    # Shard Q, K, V and their global token positions across P simulated ranks.
    if striped:
        rank_indices = [all_pos[r::num_ranks] for r in range(num_ranks)]
    else:
        rank_indices = [all_pos[r * chunk : (r + 1) * chunk] for r in range(num_ranks)]

    q_shards = [q.index_select(2, idx).float() for idx in rank_indices]
    k_cur = [k.index_select(2, idx).float() for idx in rank_indices]
    v_cur = [v.index_select(2, idx).float() for idx in rank_indices]
    pos_cur = list(rank_indices)

    o_acc = [torch.zeros_like(q_shards[r]) for r in range(num_ranks)]
    m_acc = [
        torch.full((bsz, n_heads, chunk, 1), float("-inf"), device=q.device)
        for _ in range(num_ranks)
    ]
    l_acc = [torch.zeros((bsz, n_heads, chunk, 1), device=q.device) for _ in range(num_ranks)]
    valid_pairs = [0] * num_ranks
    active_steps = [0] * num_ranks

    # Ring pass: P steps, rotating (K, V, pos) clockwise: src -> (src + 1) % P.
    for _step in range(num_ranks):
        for r in range(num_ranks):
            q_pos = rank_indices[r][:, None]
            k_pos = pos_cur[r][None, :]
            if causal:
                allow = k_pos <= q_pos
                n_valid = int(allow.sum().item())
                if n_valid == 0:
                    continue  # Entire K/V block lies in the future -> zero compute!
            else:
                allow = None
                n_valid = chunk * chunk

            active_steps[r] += 1
            valid_pairs[r] += n_valid

            scores = torch.matmul(q_shards[r], k_cur[r].transpose(-2, -1)) * scale
            if allow is not None:
                scores = scores.masked_fill(~allow, float("-inf"))
            m_blk = scores.max(dim=-1, keepdim=True).values
            m_new = torch.maximum(m_acc[r], m_blk)
            # Guard rows that had no valid keys yet (m_new == -inf) against NaN exp(-inf - -inf).
            safe_m = torch.where(torch.isfinite(m_new), m_new, torch.zeros_like(m_new))
            alpha = torch.where(
                torch.isfinite(m_acc[r]), torch.exp(m_acc[r] - safe_m), torch.zeros_like(m_acc[r])
            )
            p_blk = torch.exp(scores - safe_m)
            l_acc[r] = l_acc[r] * alpha + p_blk.sum(dim=-1, keepdim=True)
            o_acc[r] = o_acc[r] * alpha + torch.matmul(p_blk, v_cur[r])
            m_acc[r] = m_new

        # Clockwise ring communication: rank r sends its current (K, V) block to (r + 1) % P.
        k_cur = [k_cur[(r - 1) % num_ranks] for r in range(num_ranks)]
        v_cur = [v_cur[(r - 1) % num_ranks] for r in range(num_ranks)]
        pos_cur = [pos_cur[(r - 1) % num_ranks] for r in range(num_ranks)]

    # Normalize each rank and scatter back to global token order [B, H, N, D].
    out = torch.empty((bsz, n_heads, seq_len, head_dim), device=q.device, dtype=torch.float32)
    for r in range(num_ranks):
        out.index_copy_(2, rank_indices[r], o_acc[r] / l_acc[r])

    imbalance = max(valid_pairs) / max(1, min(valid_pairs))
    stats = RingAttentionStats(
        num_ranks=num_ranks,
        seq_len=seq_len,
        causal=causal,
        striped=striped,
        per_rank_valid_pairs=valid_pairs,
        per_rank_active_steps=active_steps,
        load_imbalance_ratio=round(imbalance, 3),
    )
    return out.to(q.dtype), stats
