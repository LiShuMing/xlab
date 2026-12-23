"""M2.1, M2.2, M3.3 & M3.5: Qwen3-architecture Transformer (Dense & Sparse MoE, Dense & Paged KV).

Implements RMSNorm, Rotary Position Embeddings (RoPE), Grouped-Query Attention (GQA),
SwiGLU MLP / Sparse MoE FFN, fixed-shape Static Decode (for CUDA Graph / compiled MPS),
and zero-copy PagedAttention decode dispatch (Metal MSL on MPS, Triton on CUDA).
All execution paths share the exact same weights and RoPE indexing so FP32 greedy parity holds 100%.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F

from infer_engine.paged_attention import has_paged_attention_kernel, paged_attention_decode
from infer_engine.paged_kv import PagedKVCache


@dataclass(frozen=True)
class ModelConfig:
    """Transformer architecture hyperparameters."""

    name: str
    vocab_size: int = 1024
    num_layers: int = 12
    hidden_size: int = 1024
    intermediate_size: int = 2816
    num_heads: int = 16
    num_kv_heads: int = 4
    max_seq_len: int = 2048
    rope_theta: float = 10000.0
    rms_norm_eps: float = 1e-6
    # M3.5: Optional Sparse MoE FFN (`num_experts == 0` keeps Dense SwiGLU unchanged)
    num_experts: int = 0
    num_experts_per_tok: int = 2

    @property
    def head_dim(self) -> int:
        return self.hidden_size // self.num_heads


# Preset configs matching real Qwen3-0.6B / 4B hidden dimensions (compact vocab for fast offline tests)
TINY_TEST_CONFIG = ModelConfig(
    name="tiny_test",
    vocab_size=256,
    num_layers=4,
    hidden_size=256,
    intermediate_size=640,
    num_heads=8,
    num_kv_heads=2,
    max_seq_len=512,
)

TINY_MOE_TEST_CONFIG = ModelConfig(
    name="tiny_moe_test",
    vocab_size=256,
    num_layers=2,
    hidden_size=128,
    intermediate_size=192,
    num_heads=4,
    num_kv_heads=2,
    max_seq_len=256,
    num_experts=4,
    num_experts_per_tok=2,
)

QWEN_SHALLOW_DRAFT_CONFIG = ModelConfig(
    name="qwen3_shallow_4l_draft",
    vocab_size=2048,
    num_layers=4,
    hidden_size=1024,
    intermediate_size=3072,
    num_heads=16,
    num_kv_heads=8,
    max_seq_len=2048,
)

QWEN_0_6B_CONFIG = ModelConfig(
    name="qwen3_0.6b_arch",
    vocab_size=2048,
    num_layers=24,
    hidden_size=1024,
    intermediate_size=3072,
    num_heads=16,
    num_kv_heads=8,
    max_seq_len=2048,
)

QWEN_4B_CONFIG = ModelConfig(
    name="qwen3_4b_arch",
    vocab_size=2048,
    num_layers=24,
    hidden_size=2560,
    intermediate_size=6912,
    num_heads=20,
    num_kv_heads=4,
    max_seq_len=2048,
)

QWEN_MOE_BENCH_CONFIG = ModelConfig(
    name="qwen3_sparse_moe_8e2a",
    vocab_size=2048,
    num_layers=12,
    hidden_size=1024,
    intermediate_size=1024,
    num_heads=16,
    num_kv_heads=8,
    max_seq_len=1024,
    num_experts=8,
    num_experts_per_tok=2,
)


def precompute_rope_tables(
    max_seq_len: int,
    head_dim: int,
    theta: float,
    device: torch.device,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Precompute FP32 RoPE cos/sin tables [max_seq_len, head_dim // 2]."""
    inv_freq = 1.0 / (
        theta ** (torch.arange(0, head_dim, 2, device=device, dtype=torch.float32) / head_dim)
    )
    t = torch.arange(max_seq_len, device=device, dtype=torch.float32)
    freqs = torch.outer(t, inv_freq)
    return torch.cos(freqs), torch.sin(freqs)


def apply_rope(
    x: torch.Tensor,
    cos: torch.Tensor,
    sin: torch.Tensor,
) -> torch.Tensor:
    """Apply rotary embedding to x: [..., num_heads, head_dim] with cos/sin [..., 1, head_dim//2]."""
    orig_dtype = x.dtype
    x_f = x.float()
    half = x_f.shape[-1] // 2
    x1 = x_f[..., :half]
    x2 = x_f[..., half:]
    out = torch.cat((x1 * cos - x2 * sin, x2 * cos + x1 * sin), dim=-1)
    return out.to(orig_dtype)


class ConcatKVCache:
    """Naive concat KV cache (mirrors reasoning-lab baseline; reallocates every token)."""

    def __init__(self, num_layers: int) -> None:
        self.k: list[torch.Tensor | None] = [None] * num_layers
        self.v: list[torch.Tensor | None] = [None] * num_layers

    def update(
        self, layer_idx: int, k_new: torch.Tensor, v_new: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor]:
        if self.k[layer_idx] is None:
            self.k[layer_idx] = k_new
            self.v[layer_idx] = v_new
        else:
            self.k[layer_idx] = torch.cat([self.k[layer_idx], k_new], dim=2)
            self.v[layer_idx] = torch.cat([self.v[layer_idx], v_new], dim=2)
        return self.k[layer_idx], self.v[layer_idx]


class StaticKVCache:
    """M2.1 & M3.3: Pre-allocated contiguous KV cache with eager and fixed-shape static updates."""

    def __init__(
        self,
        num_layers: int,
        batch_size: int,
        num_kv_heads: int,
        max_seq_len: int,
        head_dim: int,
        device: torch.device | str,
        dtype: torch.dtype,
    ) -> None:
        self.max_seq_len = max_seq_len
        self.seq_len = 0
        self.device = torch.device(device)
        # Zero-initialized so unpopulated slots never hold NaN during fixed-shape static attention.
        self.k = [
            torch.zeros(
                (batch_size, num_kv_heads, max_seq_len, head_dim),
                device=self.device,
                dtype=dtype,
            )
            for _ in range(num_layers)
        ]
        self.v = [
            torch.zeros(
                (batch_size, num_kv_heads, max_seq_len, head_dim),
                device=self.device,
                dtype=dtype,
            )
            for _ in range(num_layers)
        ]
        self.pos_indices = torch.arange(max_seq_len, device=self.device, dtype=torch.long)

    @property
    def pool_bytes(self) -> int:
        one = self.k[0].numel() * self.k[0].element_size()
        return 2 * len(self.k) * one

    def update(
        self,
        layer_idx: int,
        k_new: torch.Tensor,
        v_new: torch.Tensor,
        start_pos: int,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        end_pos = start_pos + k_new.shape[2]
        self.k[layer_idx][:, :, start_pos:end_pos, :] = k_new
        self.v[layer_idx][:, :, start_pos:end_pos, :] = v_new
        return self.k[layer_idx][:, :, :end_pos, :], self.v[layer_idx][:, :, :end_pos, :]

    def update_static(
        self,
        layer_idx: int,
        k_new: torch.Tensor,
        v_new: torch.Tensor,
        pos_tensor: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Fixed-shape 1-token in-place write at GPU index `pos_tensor [1]` for Graph/Compile."""
        self.k[layer_idx].index_copy_(2, pos_tensor, k_new)
        self.v[layer_idx].index_copy_(2, pos_tensor, v_new)
        return self.k[layer_idx], self.v[layer_idx]


@dataclass(frozen=True)
class PagedSequenceBatchItem:
    """Metadata for one sequence participating in a flattened continuous-batching step."""

    seq_id: int
    start_token_idx: int  # slice start inside flattened token tensor [total_tokens, H]
    num_new_tokens: int
    past_len: int  # tokens already in KV before this step


class ExpertSwiGLU(nn.Module):
    """Single SwiGLU expert inside `MoEFFN`."""

    def __init__(self, hidden_size: int, intermediate_size: int) -> None:
        super().__init__()
        self.gate_proj = nn.Linear(hidden_size, intermediate_size, bias=False)
        self.up_proj = nn.Linear(hidden_size, intermediate_size, bias=False)
        self.down_proj = nn.Linear(intermediate_size, hidden_size, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.down_proj(F.silu(self.gate_proj(x)) * self.up_proj(x))


class MoEFFN(nn.Module):
    """M3.5: Sparse Top-k MoE FFN with optional uniform/skewed routing modes for bandwidth studies."""

    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        if cfg.num_experts < 2 or not (1 <= cfg.num_experts_per_tok <= cfg.num_experts):
            raise ValueError("Invalid MoE expert configuration")
        self.num_experts = cfg.num_experts
        self.top_k = cfg.num_experts_per_tok
        self.router = nn.Linear(cfg.hidden_size, cfg.num_experts, bias=False)
        self.experts = nn.ModuleList(
            [ExpertSwiGLU(cfg.hidden_size, cfg.intermediate_size) for _ in range(cfg.num_experts)]
        )
        # Routing mode for M3.5 load-balance experiments: "learned" | "uniform" | "skewed"
        self.routing_mode: str = "learned"
        self.last_active_experts: int = 0

    def forward(self, x: torch.Tensor, routing_keys: torch.Tensor | None = None) -> torch.Tensor:
        orig_shape = x.shape
        x_flat = x.reshape(-1, orig_shape[-1])
        num_tokens = x_flat.shape[0]

        router_logits = self.router(x_flat).float()
        if self.routing_mode == "learned":
            topk_vals, topk_idx = torch.topk(router_logits, k=self.top_k, dim=-1)
            weights = F.softmax(topk_vals, dim=-1).to(x_flat.dtype)
        elif self.routing_mode == "skewed":
            # Simulate severe routing collapse (all tokens route to experts 0..top_k-1).
            topk_idx = (
                torch.arange(self.top_k, device=x_flat.device, dtype=torch.long)
                .unsqueeze(0)
                .expand(num_tokens, self.top_k)
            )
            weights = torch.full(
                (num_tokens, self.top_k),
                1.0 / self.top_k,
                device=x_flat.device,
                dtype=x_flat.dtype,
            )
        elif self.routing_mode == "uniform":
            # Batch-invariant balanced routing keyed by per-token (token_id + position) so
            # expert selection matches across no-cache, KV decode, speculative verify, and paging.
            if routing_keys is not None:
                base = routing_keys.reshape(-1).to(device=x_flat.device, dtype=torch.long)
            else:
                base = torch.arange(num_tokens, device=x_flat.device, dtype=torch.long)
            cols = [(base * self.top_k + slot) % self.num_experts for slot in range(self.top_k)]
            topk_idx = torch.stack(cols, dim=-1)
            weights = torch.full(
                (num_tokens, self.top_k),
                1.0 / self.top_k,
                device=x_flat.device,
                dtype=x_flat.dtype,
            )
        else:
            raise ValueError(f"Unsupported routing_mode: {self.routing_mode}")

        out = torch.zeros_like(x_flat)
        active_experts = 0
        for expert_id, expert in enumerate(self.experts):
            token_idx, slot_idx = torch.where(topk_idx == expert_id)
            if token_idx.numel() == 0:
                continue
            active_experts += 1
            expert_in = x_flat.index_select(0, token_idx)
            expert_out = expert(expert_in)
            w = weights[token_idx, slot_idx].unsqueeze(-1)
            out.index_add_(0, token_idx, expert_out * w)

        self.last_active_experts = active_experts
        return out.reshape(orig_shape)


class DecoderLayer(nn.Module):
    """Single GQA + RoPE + RMSNorm + SwiGLU (or Sparse MoE) decoder layer."""

    def __init__(self, cfg: ModelConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.num_heads = cfg.num_heads
        self.num_kv_heads = cfg.num_kv_heads
        self.head_dim = cfg.head_dim
        self.kv_repeat = cfg.num_heads // cfg.num_kv_heads

        self.input_norm_w = nn.Parameter(torch.ones(cfg.hidden_size))
        self.q_proj = nn.Linear(cfg.hidden_size, cfg.num_heads * cfg.head_dim, bias=False)
        self.k_proj = nn.Linear(cfg.hidden_size, cfg.num_kv_heads * cfg.head_dim, bias=False)
        self.v_proj = nn.Linear(cfg.hidden_size, cfg.num_kv_heads * cfg.head_dim, bias=False)
        self.o_proj = nn.Linear(cfg.num_heads * cfg.head_dim, cfg.hidden_size, bias=False)

        self.post_norm_w = nn.Parameter(torch.ones(cfg.hidden_size))
        if cfg.num_experts > 0:
            self.moe: MoEFFN | None = MoEFFN(cfg)
            self.gate_proj = None
            self.up_proj = None
            self.down_proj = None
        else:
            self.moe = None
            self.gate_proj = nn.Linear(cfg.hidden_size, cfg.intermediate_size, bias=False)
            self.up_proj = nn.Linear(cfg.hidden_size, cfg.intermediate_size, bias=False)
            self.down_proj = nn.Linear(cfg.intermediate_size, cfg.hidden_size, bias=False)

    def _ffn(self, h2: torch.Tensor, routing_keys: torch.Tensor | None = None) -> torch.Tensor:
        if self.moe is not None:
            return self.moe(h2, routing_keys=routing_keys)
        if self.gate_proj is None or self.up_proj is None or self.down_proj is None:
            raise RuntimeError("Dense FFN projections are uninitialized")
        return self.down_proj(F.silu(self.gate_proj(h2)) * self.up_proj(h2))

    def _sdpa(
        self,
        q: torch.Tensor,
        k: torch.Tensor,
        v: torch.Tensor,
        past_len: int,
    ) -> torch.Tensor:
        """Exact causal GQA attention for q [B, H, Q, D] and k/v [B, KVH, KV, D]."""
        q_len = q.shape[2]
        kv_len = k.shape[2]
        use_gqa = self.kv_repeat > 1
        if q_len == 1:
            return F.scaled_dot_product_attention(q, k, v, is_causal=False, enable_gqa=use_gqa)
        if past_len == 0 and q_len == kv_len:
            return F.scaled_dot_product_attention(q, k, v, is_causal=True, enable_gqa=use_gqa)
        # Chunked prefill or speculative verify: query i at (past_len + i) attends to <= past_len + i.
        q_pos = torch.arange(past_len, past_len + q_len, device=q.device)[:, None]
        k_pos = torch.arange(kv_len, device=q.device)[None, :]
        mask = k_pos <= q_pos
        return F.scaled_dot_product_attention(q, k, v, attn_mask=mask, enable_gqa=use_gqa)

    def forward_dense(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        layer_idx: int,
        kv_cache: ConcatKVCache | StaticKVCache | None,
        start_pos: int,
        *,
        routing_keys: torch.Tensor | None = None,
    ) -> torch.Tensor:
        bsz, seq_len, _ = x.shape
        h = F.rms_norm(x, (self.cfg.hidden_size,), self.input_norm_w, self.cfg.rms_norm_eps)
        q = self.q_proj(h).view(bsz, seq_len, self.num_heads, self.head_dim)
        k = self.k_proj(h).view(bsz, seq_len, self.num_kv_heads, self.head_dim)
        v = self.v_proj(h).view(bsz, seq_len, self.num_kv_heads, self.head_dim)

        # cos/sin: [seq_len, head_dim // 2] -> [1, seq_len, 1, head_dim // 2]
        cos_b = cos.unsqueeze(0).unsqueeze(2)
        sin_b = sin.unsqueeze(0).unsqueeze(2)
        q = apply_rope(q, cos_b, sin_b).transpose(1, 2)
        k = apply_rope(k, cos_b, sin_b).transpose(1, 2)
        v = v.transpose(1, 2)

        if isinstance(kv_cache, ConcatKVCache):
            k_all, v_all = kv_cache.update(layer_idx, k, v)
        elif isinstance(kv_cache, StaticKVCache):
            k_all, v_all = kv_cache.update(layer_idx, k, v, start_pos)
        else:
            k_all, v_all = k, v

        attn = self._sdpa(q, k_all, v_all, past_len=start_pos)
        attn = attn.transpose(1, 2).reshape(bsz, seq_len, self.cfg.hidden_size)
        x = x + self.o_proj(attn)

        h2 = F.rms_norm(x, (self.cfg.hidden_size,), self.post_norm_w, self.cfg.rms_norm_eps)
        return x + self._ffn(h2, routing_keys=routing_keys)

    def forward_decode_static(
        self,
        x: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        layer_idx: int,
        kv_cache: StaticKVCache,
        pos_tensor: torch.Tensor,
        valid_mask: torch.Tensor,
        *,
        routing_keys: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """M3.3: Constant-shape 1-token decode layer compatible with CUDA Graph & torch.compile."""
        bsz, seq_len, _ = x.shape
        h = F.rms_norm(x, (self.cfg.hidden_size,), self.input_norm_w, self.cfg.rms_norm_eps)
        q = self.q_proj(h).view(bsz, seq_len, self.num_heads, self.head_dim)
        k = self.k_proj(h).view(bsz, seq_len, self.num_kv_heads, self.head_dim)
        v = self.v_proj(h).view(bsz, seq_len, self.num_kv_heads, self.head_dim)

        cos_b = cos.unsqueeze(0).unsqueeze(2)
        sin_b = sin.unsqueeze(0).unsqueeze(2)
        q = apply_rope(q, cos_b, sin_b).transpose(1, 2)
        k = apply_rope(k, cos_b, sin_b).transpose(1, 2)
        v = v.transpose(1, 2)

        k_all, v_all = kv_cache.update_static(layer_idx, k, v, pos_tensor)
        attn = F.scaled_dot_product_attention(
            q, k_all, v_all, attn_mask=valid_mask, enable_gqa=self.kv_repeat > 1
        )
        attn = attn.transpose(1, 2).reshape(bsz, seq_len, self.cfg.hidden_size)
        x = x + self.o_proj(attn)

        h2 = F.rms_norm(x, (self.cfg.hidden_size,), self.post_norm_w, self.cfg.rms_norm_eps)
        return x + self._ffn(h2, routing_keys=routing_keys)

    def forward_paged(
        self,
        x_flat: torch.Tensor,
        cos: torch.Tensor,
        sin: torch.Tensor,
        layer_idx: int,
        paged_kv: PagedKVCache,
        block_ids: torch.Tensor,
        block_offsets: torch.Tensor,
        batch_items: list[PagedSequenceBatchItem],
        *,
        decode_token_indices: torch.Tensor | None = None,
        decode_block_tables: torch.Tensor | None = None,
        decode_context_lens: torch.Tensor | None = None,
        prefill_items: list[PagedSequenceBatchItem] | None = None,
        routing_keys: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Flattened-token forward pass for Continuous Batching + Chunked Prefill + Paged KV.

        All linear projections (QKV, O, FFN/MoE) execute as batched GEMMs over
        `[total_tokens, hidden_size]`. Pure-decode sequences (`num_new_tokens == 1`) dispatch
        in one batched zero-copy PagedAttention GPU kernel (Metal MSL / Triton) when available.
        """
        total_tokens = x_flat.shape[0]
        h = F.rms_norm(x_flat, (self.cfg.hidden_size,), self.input_norm_w, self.cfg.rms_norm_eps)
        q = self.q_proj(h).view(total_tokens, self.num_heads, self.head_dim)
        k = self.k_proj(h).view(total_tokens, self.num_kv_heads, self.head_dim)
        v = self.v_proj(h).view(total_tokens, self.num_kv_heads, self.head_dim)

        cos_b = cos.unsqueeze(1)
        sin_b = sin.unsqueeze(1)
        q = apply_rope(q, cos_b, sin_b)
        k = apply_rope(k, cos_b, sin_b)

        paged_kv.write_layer_kv(layer_idx, k, v, block_ids, block_offsets)

        attn_out_flat = torch.empty(
            (total_tokens, self.cfg.hidden_size), device=x_flat.device, dtype=x_flat.dtype
        )

        # M3.5: Batched zero-copy PagedAttention decode kernel (Metal MSL on MPS / Triton on CUDA).
        if (
            decode_token_indices is not None
            and decode_block_tables is not None
            and decode_context_lens is not None
        ):
            q_dec = q.index_select(0, decode_token_indices)
            dec_out = paged_attention_decode(
                q_dec,
                paged_kv.k_pools[layer_idx],
                paged_kv.v_pools[layer_idx],
                decode_block_tables,
                decode_context_lens,
            ).reshape(decode_token_indices.shape[0], self.cfg.hidden_size)
            attn_out_flat.index_copy_(0, decode_token_indices, dec_out)
            items_for_sdpa = prefill_items or []
        else:
            items_for_sdpa = batch_items

        for item in items_for_sdpa:
            s = item.start_token_idx
            e = s + item.num_new_tokens
            q_seq = q[s:e].transpose(0, 1).unsqueeze(0)
            k_seq, v_seq = paged_kv.gather_sequence_kv(layer_idx, item.seq_id)
            out_seq = self._sdpa(q_seq, k_seq, v_seq, past_len=item.past_len)
            attn_out_flat[s:e] = (
                out_seq.squeeze(0)
                .transpose(0, 1)
                .reshape(item.num_new_tokens, self.cfg.hidden_size)
            )

        x_flat = x_flat + self.o_proj(attn_out_flat)
        h2 = F.rms_norm(x_flat, (self.cfg.hidden_size,), self.post_norm_w, self.cfg.rms_norm_eps)
        return x_flat + self._ffn(h2, routing_keys=routing_keys)


class MiniLLM(nn.Module):
    """Qwen3-architecture decoder model supporting dense (no/concat/static), static-graph & paged KV."""

    def __init__(self, cfg: ModelConfig, seed: int = 42) -> None:
        super().__init__()
        self.cfg = cfg
        gen = torch.Generator()
        gen.manual_seed(seed)

        self.embed_tokens = nn.Embedding(cfg.vocab_size, cfg.hidden_size)
        self.layers = nn.ModuleList([DecoderLayer(cfg) for _ in range(cfg.num_layers)])
        self.final_norm_w = nn.Parameter(torch.ones(cfg.hidden_size))
        self.lm_head = nn.Linear(cfg.hidden_size, cfg.vocab_size, bias=False)

        # Scaled init so logits have realistic non-saturated variance across 24 layers.
        scale = 1.0 / math.sqrt(cfg.hidden_size)
        with torch.no_grad():
            for name, p in self.named_parameters():
                if name.endswith("_w"):
                    p.fill_(1.0)
                else:
                    p.normal_(mean=0.0, std=scale, generator=gen)

        self._rope_cos: torch.Tensor | None = None
        self._rope_sin: torch.Tensor | None = None
        self.use_paged_attention_kernel: bool = True

    def _get_rope(self, device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
        if self._rope_cos is None or self._rope_cos.device != device:
            self._rope_cos, self._rope_sin = precompute_rope_tables(
                self.cfg.max_seq_len, self.cfg.head_dim, self.cfg.rope_theta, device
            )
        return self._rope_cos, self._rope_sin

    def set_moe_routing_mode(self, mode: str) -> None:
        """Configure MoE routing mode (`learned`, `uniform`, `skewed`) across all layers."""
        if mode not in ("learned", "uniform", "skewed"):
            raise ValueError(f"Unsupported routing_mode: {mode}")
        for layer in self.layers:
            if layer.moe is not None:
                layer.moe.routing_mode = mode

    def mean_active_experts_ratio(self) -> float:
        """Return average fraction of experts activated in the last forward pass."""
        ratios = [
            layer.moe.last_active_experts / layer.moe.num_experts
            for layer in self.layers
            if layer.moe is not None
        ]
        return sum(ratios) / len(ratios) if ratios else 0.0

    def weight_bytes(self) -> int:
        return sum(p.numel() * p.element_size() for p in self.parameters())

    @torch.no_grad()
    def forward_dense(
        self,
        input_ids: torch.Tensor,
        kv_cache: ConcatKVCache | StaticKVCache | None = None,
        start_pos: int = 0,
    ) -> torch.Tensor:
        """Forward pass for [B, S] input_ids with no cache, ConcatKVCache, or StaticKVCache."""
        _, seq_len = input_ids.shape
        if start_pos < 0 or start_pos + seq_len > self.cfg.max_seq_len:
            raise ValueError(
                f"Sequence positions [{start_pos}, {start_pos + seq_len}) exceed "
                f"max_seq_len={self.cfg.max_seq_len}"
            )
        x = self.embed_tokens(input_ids)
        cos_all, sin_all = self._get_rope(x.device)
        cos = cos_all[start_pos : start_pos + seq_len]
        sin = sin_all[start_pos : start_pos + seq_len]
        routing_keys: torch.Tensor | None = None
        if self.cfg.num_experts > 0:
            pos_1d = torch.arange(start_pos, start_pos + seq_len, device=x.device, dtype=torch.long)
            routing_keys = input_ids + pos_1d.unsqueeze(0)

        for idx, layer in enumerate(self.layers):
            x = layer.forward_dense(
                x, cos, sin, idx, kv_cache, start_pos, routing_keys=routing_keys
            )
        x = F.rms_norm(x, (self.cfg.hidden_size,), self.final_norm_w, self.cfg.rms_norm_eps)
        return self.lm_head(x)

    @torch.no_grad()
    def forward_decode_static(
        self,
        input_ids: torch.Tensor,
        pos_tensor: torch.Tensor,
        kv_cache: StaticKVCache,
    ) -> torch.Tensor:
        """M3.3: Constant-shape 1-token decode forward for CUDA Graph and torch.compile."""
        x = self.embed_tokens(input_ids)
        cos_all, sin_all = self._get_rope(x.device)
        cos = cos_all.index_select(0, pos_tensor)
        sin = sin_all.index_select(0, pos_tensor)
        # Valid attention mask [1, 1, 1, max_seq_len]: attends to positions <= pos_tensor[0].
        valid_mask = (kv_cache.pos_indices <= pos_tensor[0]).view(1, 1, 1, kv_cache.max_seq_len)
        routing_keys = (input_ids + pos_tensor.view(1, 1)) if self.cfg.num_experts > 0 else None

        for idx, layer in enumerate(self.layers):
            x = layer.forward_decode_static(
                x, cos, sin, idx, kv_cache, pos_tensor, valid_mask, routing_keys=routing_keys
            )
        x = F.rms_norm(x, (self.cfg.hidden_size,), self.final_norm_w, self.cfg.rms_norm_eps)
        return self.lm_head(x)

    @torch.no_grad()
    def forward_paged(
        self,
        input_ids_flat: torch.Tensor,
        positions_flat: torch.Tensor,
        paged_kv: PagedKVCache,
        block_ids: torch.Tensor,
        block_offsets: torch.Tensor,
        batch_items: list[PagedSequenceBatchItem],
        *,
        last_token_indices: list[int] | None = None,
    ) -> torch.Tensor:
        """Forward pass for flattened continuous-batching step [total_tokens]."""
        x = self.embed_tokens(input_ids_flat)
        cos_all, sin_all = self._get_rope(x.device)
        cos = cos_all.index_select(0, positions_flat)
        sin = sin_all.index_select(0, positions_flat)
        routing_keys = (input_ids_flat + positions_flat) if self.cfg.num_experts > 0 else None

        decode_token_indices: torch.Tensor | None = None
        decode_block_tables: torch.Tensor | None = None
        decode_context_lens: torch.Tensor | None = None
        prefill_items: list[PagedSequenceBatchItem] | None = None

        if self.use_paged_attention_kernel and has_paged_attention_kernel(x.device):
            decode_items = [item for item in batch_items if item.num_new_tokens == 1]
            if decode_items:
                prefill_items = [item for item in batch_items if item.num_new_tokens != 1]
                decode_token_indices = torch.tensor(
                    [item.start_token_idx for item in decode_items],
                    device=x.device,
                    dtype=torch.long,
                )
                decode_block_tables, decode_context_lens = paged_kv.build_decode_block_tables(
                    [item.seq_id for item in decode_items]
                )

        for idx, layer in enumerate(self.layers):
            x = layer.forward_paged(
                x,
                cos,
                sin,
                idx,
                paged_kv,
                block_ids,
                block_offsets,
                batch_items,
                decode_token_indices=decode_token_indices,
                decode_block_tables=decode_block_tables,
                decode_context_lens=decode_context_lens,
                prefill_items=prefill_items,
                routing_keys=routing_keys,
            )
        if last_token_indices is not None:
            x = x[last_token_indices]
        x = F.rms_norm(x, (self.cfg.hidden_size,), self.final_norm_w, self.cfg.rms_norm_eps)
        return self.lm_head(x)
