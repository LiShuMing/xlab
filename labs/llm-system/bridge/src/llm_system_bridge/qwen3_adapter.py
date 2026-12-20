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
from infer_engine.device import synchronize
from infer_engine.model import PagedSequenceBatchItem
from infer_engine.paged_attention import has_paged_attention_kernel, paged_attention_decode
from infer_engine.paged_kv import PagedKVCache
from reasoning_lab.model import Qwen3

_DEFAULT_GRAPH_BUCKETS = (1, 2, 4, 8, 12, 16, 24, 32, 48, 64)


def _select_graph_bucket(batch_size: int) -> int:
    for cap in _DEFAULT_GRAPH_BUCKETS:
        if batch_size <= cap:
            return cap
    return ((batch_size + 15) // 16) * 16


@dataclass
class _DecodeGraphBucket:
    """Fixed-shape captured CUDA Graph + static GPU buffers for pure-decode steps."""

    batch_cap: int
    max_blocks_per_seq: int
    scratch_block_id: int
    input_ids: torch.Tensor
    positions: torch.Tensor
    block_ids: torch.Tensor
    block_offsets: torch.Tensor
    block_tables: torch.Tensor
    context_lens: torch.Tensor
    logits_out: torch.Tensor
    graph: torch.cuda.CUDAGraph
    last_valid_b: int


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
    visible on the next rollout step (including replayed CUDA Graphs, which read live pointers).
    """

    def __init__(
        self,
        qwen3: Qwen3,
        *,
        max_seq_len: int = 4096,
        use_paged_attention_kernel: bool = True,
        use_cuda_graph: bool = False,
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
        self.use_cuda_graph = use_cuda_graph
        self._decode_graphs: dict[int, _DecodeGraphBucket] = {}
        self._graph_kv_id: int | None = None
        self._graph_pool = None
        self.cuda_graph_captures = 0
        self.cuda_graph_replays = 0

    def invalidate_cuda_graphs(self) -> None:
        """Drop captured decode graphs (only needed if parameter storage pointers change)."""
        self._decode_graphs.clear()
        self._graph_kv_id = None
        self._graph_pool = None

    def _forward_pure_decode_static(
        self,
        input_ids: torch.Tensor,
        positions: torch.Tensor,
        block_ids: torch.Tensor,
        block_offsets: torch.Tensor,
        block_tables: torch.Tensor,
        context_lens: torch.Tensor,
        paged_kv: PagedKVCache,
    ) -> torch.Tensor:
        """Graph-capturable pure-decode forward pass (1 token per sequence, zero host sync)."""
        backbone = self.qwen3.model
        x = backbone.embed_tokens(input_ids)
        total_tokens = x.shape[0]

        angle = positions.float().unsqueeze(-1) * self.qwen3.inv_freq
        angle = torch.cat((angle, angle), dim=-1)
        cos = angle.cos().to(x.dtype).unsqueeze(1)
        sin = angle.sin().to(x.dtype).unsqueeze(1)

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
            dec_out = paged_attention_decode(
                q,
                paged_kv.k_pools[layer_idx],
                paged_kv.v_pools[layer_idx],
                block_tables,
                context_lens,
            ).reshape(total_tokens, self.attn_dim)

            x = x + attn.o_proj(dec_out)
            x = x + layer.mlp(layer.post_attention_layernorm(x))

        return self.qwen3.lm_head(backbone.norm(x))

    def _get_or_capture_decode_bucket(
        self, batch_cap: int, paged_kv: PagedKVCache
    ) -> _DecodeGraphBucket:
        if self._graph_kv_id != id(paged_kv):
            self.invalidate_cuda_graphs()
            self._graph_kv_id = id(paged_kv)
            self._graph_pool = torch.cuda.graph_pool_handle()

        existing = self._decode_graphs.get(batch_cap)
        if existing is not None:
            return existing

        device = paged_kv.device
        if self.qwen3.inv_freq.device != device:
            self.qwen3.inv_freq = self.qwen3.inv_freq.to(device)

        assert paged_kv.scratch_block_id is not None
        scratch_bid = paged_kv.scratch_block_id
        max_blocks_per_seq = max(
            1, (self.cfg.max_seq_len + paged_kv.block_size - 1) // paged_kv.block_size
        )

        input_ids = torch.zeros((batch_cap,), device=device, dtype=torch.long)
        positions = torch.zeros((batch_cap,), device=device, dtype=torch.long)
        block_ids = torch.full((batch_cap,), scratch_bid, device=device, dtype=torch.long)
        block_offsets = torch.zeros((batch_cap,), device=device, dtype=torch.long)
        block_tables = torch.full(
            (batch_cap, max_blocks_per_seq), scratch_bid, device=device, dtype=torch.int32
        )
        context_lens = torch.ones((batch_cap,), device=device, dtype=torch.int32)

        # Warm up cuBLAS handles & Triton PagedAttention compilation on a side stream.
        stream = torch.cuda.Stream(device=device)
        stream.wait_stream(torch.cuda.current_stream(device))
        with torch.cuda.stream(stream), torch.no_grad():
            for _ in range(3):
                _ = self._forward_pure_decode_static(
                    input_ids,
                    positions,
                    block_ids,
                    block_offsets,
                    block_tables,
                    context_lens,
                    paged_kv,
                )
        torch.cuda.current_stream(device).wait_stream(stream)
        synchronize(device)

        graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(graph, pool=self._graph_pool), torch.no_grad():
            logits_out = self._forward_pure_decode_static(
                input_ids,
                positions,
                block_ids,
                block_offsets,
                block_tables,
                context_lens,
                paged_kv,
            )
        synchronize(device)

        bucket = _DecodeGraphBucket(
            batch_cap=batch_cap,
            max_blocks_per_seq=max_blocks_per_seq,
            scratch_block_id=scratch_bid,
            input_ids=input_ids,
            positions=positions,
            block_ids=block_ids,
            block_offsets=block_offsets,
            block_tables=block_tables,
            context_lens=context_lens,
            logits_out=logits_out,
            graph=graph,
            last_valid_b=0,
        )
        self._decode_graphs[batch_cap] = bucket
        self.cuda_graph_captures += 1
        return bucket

    def warmup_cuda_graphs(
        self, paged_kv: PagedKVCache, batch_sizes: tuple[int, ...] = (1, 4, 8, 16, 32, 64)
    ) -> None:
        """Pre-capture CUDA Graph buckets outside timed rollout regions."""
        if (
            not self.use_cuda_graph
            or paged_kv.device.type != "cuda"
            or not self.use_paged_attention_kernel
            or not has_paged_attention_kernel(paged_kv.device)
            or paged_kv.scratch_block_id is None
        ):
            return
        for b in batch_sizes:
            self._get_or_capture_decode_bucket(_select_graph_bucket(b), paged_kv)

    def _replay_pure_decode_graph(
        self,
        input_ids_flat: torch.Tensor,
        positions_flat: torch.Tensor,
        paged_kv: PagedKVCache,
        block_ids: torch.Tensor,
        block_offsets: torch.Tensor,
        batch_items: list[PagedSequenceBatchItem],
    ) -> torch.Tensor | None:
        bsz = len(batch_items)
        bt, cl = paged_kv.build_decode_block_tables([item.seq_id for item in batch_items])
        max_blocks_per_seq = max(
            1, (self.cfg.max_seq_len + paged_kv.block_size - 1) // paged_kv.block_size
        )
        if bt.shape[1] > max_blocks_per_seq:
            return None

        bucket = self._get_or_capture_decode_bucket(_select_graph_bucket(bsz), paged_kv)
        bucket.input_ids[:bsz].copy_(input_ids_flat)
        bucket.positions[:bsz].copy_(positions_flat)
        bucket.block_ids[:bsz].copy_(block_ids)
        bucket.block_offsets[:bsz].copy_(block_offsets)
        bucket.block_tables[:bsz, : bt.shape[1]].copy_(bt)
        bucket.context_lens[:bsz].copy_(cl)

        # Reset any previously active rows that are now padding to isolated scratch slots.
        if bsz < bucket.last_valid_b:
            bucket.block_ids[bsz : bucket.last_valid_b].fill_(bucket.scratch_block_id)
            bucket.block_offsets[bsz : bucket.last_valid_b].zero_()
            bucket.block_tables[bsz : bucket.last_valid_b, 0].fill_(bucket.scratch_block_id)
            bucket.context_lens[bsz : bucket.last_valid_b].fill_(1)
        bucket.last_valid_b = bsz

        bucket.graph.replay()
        self.cuda_graph_replays += 1
        return bucket.logits_out[:bsz].clone()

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
        if (
            self.use_cuda_graph
            and input_ids_flat.device.type == "cuda"
            and self.use_paged_attention_kernel
            and has_paged_attention_kernel(input_ids_flat.device)
            and paged_kv.scratch_block_id is not None
            and batch_items
            and all(item.num_new_tokens == 1 for item in batch_items)
            and (last_token_indices is None or last_token_indices == list(range(len(batch_items))))
        ):
            graph_logits = self._replay_pure_decode_graph(
                input_ids_flat,
                positions_flat,
                paged_kv,
                block_ids,
                block_offsets,
                batch_items,
            )
            if graph_logits is not None:
                return graph_logits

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
