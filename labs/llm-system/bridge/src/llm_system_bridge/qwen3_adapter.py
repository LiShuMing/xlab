"""Zero-copy paged-KV adapter wrapping a live reasoning_lab.model.Qwen3 (+ LoRA).

Calls the exact nn.Module submodules of the live Qwen3 model (including LoRA A/B weights,
per-head q_norm/k_norm, exact Qwen3 RoPE, and tied embeddings) while writing K/V directly
into infer_engine's PagedKVCache and dispatching pure-decode tokens to the native
Metal MSL / Triton PagedAttention kernel.
"""

from __future__ import annotations

from dataclasses import dataclass

import torch
import torch.nn.functional as F
from infer_engine.model import PagedSequenceBatchItem
from infer_engine.paged_attention import has_paged_attention_kernel, paged_attention_decode
from infer_engine.paged_kv import PagedKVCache
from reasoning_lab.model import Qwen3


@dataclass(frozen=True)
class Qwen3AdapterConfig:
    """Minimal config shim matching ContinuousBatchingEngine's `model.cfg` contract."""

    name: str
    vocab_size: int
    num_layers: int
    hidden_size: int
    num_heads: int
    num_kv_heads: int
    head_dim: int
    max_seq_len: int


def _rotate_half(tensor: torch.Tensor) -> torch.Tensor:
    a, b = tensor.chunk(2, dim=-1)
    return torch.cat((-b, a), dim=-1)


class Qwen3PagedAdapter:
    """Wraps a live `reasoning_lab.model.Qwen3` so `ContinuousBatchingEngine` can drive it.

    Zero weights are copied: any in-place LoRA optimizer update on `qwen3` is immediately
    visible on the next rollout step.
    """

    def __init__(
        self,
        qwen3: Qwen3,
        *,
        max_seq_len: int = 4096,
        use_paged_attention_kernel: bool = True,
    ) -> None:
        self.qwen3 = qwen3
        c = qwen3.config
        self.cfg = Qwen3AdapterConfig(
            name=f"qwen3_{c.num_hidden_layers}l_h{c.hidden_size}",
            vocab_size=c.vocab_size,
            num_layers=c.num_hidden_layers,
            hidden_size=c.hidden_size,
            num_heads=c.num_attention_heads,
            num_kv_heads=c.num_key_value_heads,
            head_dim=c.head_dim,
            max_seq_len=max_seq_len,
        )
        self.kv_repeat = c.num_attention_heads // c.num_key_value_heads
        self.attn_dim = c.num_attention_heads * c.head_dim
        self.use_paged_attention_kernel = use_paged_attention_kernel

    def _sdpa(
        self,
        q: torch.Tensor,
        k: torch.Tensor,
        v: torch.Tensor,
        past_len: int,
    ) -> torch.Tensor:
        q_len = q.shape[2]
        kv_len = k.shape[2]
        use_gqa = self.kv_repeat > 1
        if q_len == 1:
            return F.scaled_dot_product_attention(q, k, v, is_causal=False, enable_gqa=use_gqa)
        if past_len == 0 and q_len == kv_len:
            return F.scaled_dot_product_attention(q, k, v, is_causal=True, enable_gqa=use_gqa)
        q_pos = torch.arange(past_len, past_len + q_len, device=q.device)[:, None]
        k_pos = torch.arange(kv_len, device=q.device)[None, :]
        mask = k_pos <= q_pos
        return F.scaled_dot_product_attention(q, k, v, attn_mask=mask, enable_gqa=use_gqa)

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
        """Flattened continuous-batching forward pass on real Qwen3 + live LoRA weights."""
        backbone = self.qwen3.model
        x = backbone.embed_tokens(input_ids_flat)
        total_tokens = x.shape[0]

        # Exact Qwen3 RoPE layout: angle = pos * inv_freq -> cat(angle, angle) -> cast to x.dtype.
        inv_freq = self.qwen3.inv_freq
        if inv_freq.device != x.device:
            inv_freq = inv_freq.to(x.device)
        angle = positions_flat.float().unsqueeze(-1) * inv_freq
        angle = torch.cat((angle, angle), dim=-1)
        cos = angle.cos().to(x.dtype).unsqueeze(1)  # [N, 1, head_dim]
        sin = angle.sin().to(x.dtype).unsqueeze(1)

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

        num_heads = self.cfg.num_heads
        num_kv_heads = self.cfg.num_kv_heads
        head_dim = self.cfg.head_dim

        for layer_idx, layer in enumerate(backbone.layers):
            h = layer.input_layernorm(x)
            attn = layer.self_attn
            q = attn.q_norm(attn.q_proj(h).view(total_tokens, num_heads, head_dim))
            k = attn.k_norm(attn.k_proj(h).view(total_tokens, num_kv_heads, head_dim))
            v = attn.v_proj(h).view(total_tokens, num_kv_heads, head_dim)

            q = q * cos + _rotate_half(q) * sin
            k = k * cos + _rotate_half(k) * sin

            paged_kv.write_layer_kv(layer_idx, k, v, block_ids, block_offsets)

            attn_out_flat = torch.empty(
                (total_tokens, self.attn_dim), device=x.device, dtype=x.dtype
            )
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
                ).reshape(decode_token_indices.shape[0], self.attn_dim)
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
                    out_seq.squeeze(0).transpose(0, 1).reshape(item.num_new_tokens, self.attn_dim)
                )

            x = x + attn.o_proj(attn_out_flat)
            x = x + layer.mlp(layer.post_attention_layernorm(x))

        if last_token_indices is not None:
            x = x[last_token_indices]
        return self.qwen3.lm_head(backbone.norm(x))
