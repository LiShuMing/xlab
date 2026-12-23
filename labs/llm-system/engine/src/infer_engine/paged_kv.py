"""M2.2 & M3.4: BlockManager and PagedKVCache (OS virtual-memory paging for LLM KV cache).

Maintains strict conservation invariants:
  - len(free_blocks) + len(allocated_blocks) == num_blocks (where allocated = refcount > 0)
  - Supports true tail-block Copy-on-Write (COW) and zero-copy `fork_sequence` for
    Pass@k / GRPO group rollouts and MCTS branching at arbitrary non-block-aligned offsets
  - Supports CPU Swap-Out / Swap-In for preemption benchmarks
"""

from __future__ import annotations

import weakref
from collections.abc import Callable
from dataclasses import dataclass, field

import torch


@dataclass
class SwapRecord:
    """Stores host-side swapped blocks for a preempted sequence."""

    num_tokens: int
    # Per-layer tuple of (k_cpu, v_cpu) each shaped [num_seq_blocks, num_kv_heads, block_size, head_dim]
    layers_kv: list[tuple[torch.Tensor, torch.Tensor]] = field(default_factory=list)


class BlockManager:
    """Manages fixed-size physical KV cache blocks, per-sequence page tables, and refcounts."""

    def __init__(self, num_blocks: int, block_size: int) -> None:
        if num_blocks <= 0 or block_size <= 0:
            raise ValueError("num_blocks and block_size must be positive.")
        self.num_blocks = num_blocks
        self.block_size = block_size
        self.free_blocks: list[int] = list(range(num_blocks - 1, -1, -1))
        self.refcounts: list[int] = [0] * num_blocks
        # seq_id -> list of physical block IDs in logical page order
        self.page_tables: dict[int, list[int]] = {}
        # seq_id -> current number of logical tokens stored in KV
        self.seq_lens: dict[int, int] = {}
        self.total_cow_copies = 0
        # Weak references to external refcount holders (e.g. RadixPrefixCache) for invariant audits.
        self._external_ref_providers: list[weakref.ref[Callable[[], dict[int, int]]]] = []

    def register_external_ref_provider(self, provider: Callable[[], dict[int, int]]) -> None:
        """Register a weak callback returning `{block_id: refcount}` for external block holders."""
        ref: weakref.ref[Callable[[], dict[int, int]]]
        if hasattr(provider, "__self__") and provider.__self__ is not None:
            ref = weakref.WeakMethod(provider)  # type: ignore[arg-type]
        else:
            ref = weakref.ref(provider)
        self._external_ref_providers.append(ref)

    def _collect_external_refs(self) -> dict[int, int]:
        live: list[weakref.ref[Callable[[], dict[int, int]]]] = []
        totals: dict[int, int] = {}
        for ref in self._external_ref_providers:
            cb = ref()
            if cb is None:
                continue
            live.append(ref)
            for bid, count in cb().items():
                totals[bid] = totals.get(bid, 0) + count
        self._external_ref_providers = live
        return totals

    @property
    def num_free_blocks(self) -> int:
        return len(self.free_blocks)

    @property
    def num_used_blocks(self) -> int:
        return self.num_blocks - len(self.free_blocks)

    def check_invariants(self, external_refs: dict[int, int] | None = None) -> None:
        """Verify strict physical block conservation, page-table/seq_len sync, and refcounts.

        Uses explicit checks rather than `assert` so guards remain active under `python -O`.
        """
        free_set = set(self.free_blocks)
        if len(free_set) != len(self.free_blocks):
            raise AssertionError("Duplicate block ID in free_blocks!")
        for bid in self.free_blocks:
            if not (0 <= bid < self.num_blocks):
                raise AssertionError(f"Out-of-range block ID {bid} in free_blocks!")

        used_count = 0
        for bid, rc in enumerate(self.refcounts):
            if rc < 0:
                raise AssertionError(f"Negative refcount {rc} on block {bid}")
            if rc == 0:
                if bid not in free_set:
                    raise AssertionError(f"Zero-refcount block {bid} leaked (not in free_blocks)!")
            else:
                if bid in free_set:
                    raise AssertionError(f"Active block {bid} (rc={rc}) also in free_blocks!")
                used_count += 1
        if used_count + len(self.free_blocks) != self.num_blocks:
            raise AssertionError(
                f"Block conservation violated: used={used_count}, free={len(self.free_blocks)}, "
                f"total={self.num_blocks}"
            )

        if set(self.page_tables.keys()) != set(self.seq_lens.keys()):
            raise AssertionError(
                f"page_tables keys {set(self.page_tables.keys())} != "
                f"seq_lens keys {set(self.seq_lens.keys())}"
            )

        expected_rc = [0] * self.num_blocks
        for seq_id, table in self.page_tables.items():
            seq_len = self.seq_lens[seq_id]
            if seq_len < 0:
                raise AssertionError(f"Negative seq_len {seq_len} for sequence {seq_id}")
            expected_blocks = (
                (seq_len + self.block_size - 1) // self.block_size if seq_len > 0 else 0
            )
            if len(table) != expected_blocks:
                raise AssertionError(
                    f"Sequence {seq_id} page_table length {len(table)} != "
                    f"expected {expected_blocks} for seq_len={seq_len}, block_size={self.block_size}"
                )
            for bid in table:
                if not (0 <= bid < self.num_blocks):
                    raise AssertionError(f"Out-of-range block ID {bid} in sequence {seq_id}")
                expected_rc[bid] += 1

        ext = self._collect_external_refs() if external_refs is None else external_refs
        for bid, count in ext.items():
            if not (0 <= bid < self.num_blocks) or count < 0:
                raise AssertionError(f"Invalid external_refs entry ({bid}: {count})")
            expected_rc[bid] += count

        for bid, (actual, expected) in enumerate(zip(self.refcounts, expected_rc, strict=True)):
            if actual != expected:
                raise AssertionError(
                    f"Refcount mismatch on block {bid}: refcounts[{bid}]={actual}, "
                    f"expected {expected} from page_tables and external holders"
                )

    def alloc_block(self) -> int:
        """Allocate a single fresh physical block with refcount=1."""
        if not self.free_blocks:
            raise MemoryError("KV cache out of physical blocks.")
        bid = self.free_blocks.pop()
        if self.refcounts[bid] != 0:
            raise RuntimeError(f"Free block {bid} has non-zero refcount {self.refcounts[bid]}")
        self.refcounts[bid] = 1
        return bid

    def inc_ref(self, bid: int) -> None:
        """Increment reference count of an already-allocated physical block (prefix/COW sharing)."""
        if not (0 <= bid < self.num_blocks) or self.refcounts[bid] <= 0:
            raise ValueError(f"Cannot inc_ref unallocated block {bid}")
        self.refcounts[bid] += 1

    def dec_ref(self, bid: int) -> bool:
        """Decrement reference count; returns block to free pool if refcount reaches 0."""
        if not (0 <= bid < self.num_blocks) or self.refcounts[bid] <= 0:
            raise ValueError(f"Double-free on block {bid}")
        self.refcounts[bid] -= 1
        if self.refcounts[bid] == 0:
            self.free_blocks.append(bid)
            return True
        return False

    def blocks_needed_for_append(
        self,
        seq_id: int,
        num_new_tokens: int,
        *,
        tail_refcount_adjustment: int = 0,
    ) -> int:
        """Return how many additional physical blocks are needed to append `num_new_tokens`.

        Accounts for +1 COW block when appending writes into an existing partially filled
        tail block currently shared by multiple sequences (`effective_refcount > 1`).
        """
        if num_new_tokens < 0:
            raise ValueError(f"num_new_tokens must be non-negative, got {num_new_tokens}")
        if num_new_tokens == 0:
            return 0
        cur_len = self.seq_lens.get(seq_id, 0)
        table = self.page_tables.get(seq_id, [])
        cur_blocks = len(table)
        target_blocks = (cur_len + num_new_tokens + self.block_size - 1) // self.block_size
        new_blocks = max(0, target_blocks - cur_blocks)
        needs_tail_cow = (
            cur_len % self.block_size != 0
            and cur_blocks > 0
            and (self.refcounts[table[-1]] - tail_refcount_adjustment) > 1
        )
        return new_blocks + (1 if needs_tail_cow else 0)

    def can_append(self, seq_id: int, num_new_tokens: int) -> bool:
        return self.blocks_needed_for_append(seq_id, num_new_tokens) <= self.num_free_blocks

    def attach_prefix_blocks(self, seq_id: int, shared_blocks: list[int], prefix_len: int) -> None:
        """Attach existing cached prefix blocks to a new sequence (increments refcounts)."""
        if seq_id in self.page_tables:
            raise ValueError(f"Sequence {seq_id} already exists in page_tables")
        if prefix_len != len(shared_blocks) * self.block_size:
            raise ValueError(
                f"prefix_len ({prefix_len}) must equal len(shared_blocks) * block_size "
                f"({len(shared_blocks) * self.block_size})"
            )
        for bid in shared_blocks:
            if not (0 <= bid < self.num_blocks) or self.refcounts[bid] <= 0:
                raise ValueError(f"Cannot attach unallocated prefix block {bid}")
        for bid in shared_blocks:
            self.inc_ref(bid)
        self.page_tables[seq_id] = list(shared_blocks)
        self.seq_lens[seq_id] = prefix_len

    def fork_sequence(self, src_seq_id: int, dst_seq_id: int) -> None:
        """Zero-copy fork `src_seq_id` into `dst_seq_id`, sharing all blocks including tail block."""
        if src_seq_id not in self.page_tables:
            raise KeyError(f"Unknown source sequence: {src_seq_id}")
        if dst_seq_id in self.page_tables:
            raise ValueError(f"Destination sequence {dst_seq_id} already exists")
        src_table = self.page_tables[src_seq_id]
        for bid in src_table:
            self.inc_ref(bid)
        self.page_tables[dst_seq_id] = list(src_table)
        self.seq_lens[dst_seq_id] = self.seq_lens[src_seq_id]

    def allocate_slots_with_cow(
        self, seq_id: int, num_new_tokens: int
    ) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        """Allocate slots for `num_new_tokens`, performing tail-block COW when `refcount > 1`.

        Atomic on capacity failure: raises `MemoryError` without mutating state if the
        free pool cannot satisfy the full append (including any tail-block COW).

        Returns `(slots, cow_copies)` where each `(old_bid, new_bid)` entry instructs
        `PagedKVCache` to copy physical KV contents from `old_bid` to `new_bid`.
        """
        if num_new_tokens < 0:
            raise ValueError(f"num_new_tokens must be non-negative, got {num_new_tokens}")
        if num_new_tokens == 0:
            return [], []
        if not self.can_append(seq_id, num_new_tokens):
            raise MemoryError("KV cache out of physical blocks.")

        if seq_id not in self.page_tables:
            self.page_tables[seq_id] = []
            self.seq_lens[seq_id] = 0

        cur_len = self.seq_lens[seq_id]
        table = self.page_tables[seq_id]
        slots: list[tuple[int, int]] = []
        cow_copies: list[tuple[int, int]] = []

        for i in range(num_new_tokens):
            pos = cur_len + i
            logical_blk = pos // self.block_size
            offset = pos % self.block_size
            if logical_blk >= len(table):
                table.append(self.alloc_block())
            else:
                old_bid = table[logical_blk]
                if self.refcounts[old_bid] > 1:
                    new_bid = self.alloc_block()
                    table[logical_blk] = new_bid
                    # old_bid had rc >= 2 so dec_ref keeps it pinned (rc >= 1) during copy.
                    self.dec_ref(old_bid)
                    cow_copies.append((old_bid, new_bid))
                    self.total_cow_copies += 1
            slots.append((table[logical_blk], offset))

        self.seq_lens[seq_id] = cur_len + num_new_tokens
        return slots, cow_copies

    def allocate_slots(self, seq_id: int, num_new_tokens: int) -> list[tuple[int, int]]:
        """Allocate physical (block_id, offset) slots; raises if physical COW copy is required.

        Atomic on error: checks shared-tail conflict and block capacity before mutating state.
        """
        if num_new_tokens < 0:
            raise ValueError(f"num_new_tokens must be non-negative, got {num_new_tokens}")
        if num_new_tokens == 0:
            return []

        cur_len = self.seq_lens.get(seq_id, 0)
        existing_table = self.page_tables.get(seq_id, [])
        cur_blocks = len(existing_table)
        if cur_len % self.block_size != 0 and cur_blocks > 0:
            tail_bid = existing_table[-1]
            if self.refcounts[tail_bid] > 1:
                raise RuntimeError(
                    f"Attempted to write into shared block {tail_bid} "
                    f"(rc={self.refcounts[tail_bid]}); use PagedKVCache.allocate_slots_with_cow"
                )
        target_blocks = (cur_len + num_new_tokens + self.block_size - 1) // self.block_size
        new_blocks = max(0, target_blocks - cur_blocks)
        if new_blocks > self.num_free_blocks:
            raise MemoryError("KV cache out of physical blocks.")

        if seq_id not in self.page_tables:
            self.page_tables[seq_id] = []
            self.seq_lens[seq_id] = 0

        table = self.page_tables[seq_id]
        slots: list[tuple[int, int]] = []

        for i in range(num_new_tokens):
            pos = cur_len + i
            logical_blk = pos // self.block_size
            offset = pos % self.block_size
            if logical_blk >= len(table):
                table.append(self.alloc_block())
            else:
                bid = table[logical_blk]
                if self.refcounts[bid] > 1:
                    raise RuntimeError(
                        f"Attempted to write into shared block {bid} (rc={self.refcounts[bid]}); "
                        "use PagedKVCache.allocate_slots_with_cow"
                    )
            slots.append((table[logical_blk], offset))

        self.seq_lens[seq_id] = cur_len + num_new_tokens
        return slots

    def free_sequence(self, seq_id: int) -> None:
        """Release all physical blocks referenced by `seq_id`."""
        table = self.page_tables.pop(seq_id, [])
        self.seq_lens.pop(seq_id, None)
        for bid in table:
            self.dec_ref(bid)

    def internal_fragmentation_ratio(self) -> float:
        """Compute wasted slot fraction inside allocated per-sequence blocks."""
        total_slots = 0
        used_slots = 0
        for seq_id, table in self.page_tables.items():
            total_slots += len(table) * self.block_size
            used_slots += self.seq_lens[seq_id]
        if total_slots == 0:
            return 0.0
        return (total_slots - used_slots) / total_slots


class PagedKVCache:
    """Physical GPU block pool paired with a BlockManager."""

    def __init__(
        self,
        num_layers: int,
        num_blocks: int,
        num_kv_heads: int,
        block_size: int,
        head_dim: int,
        device: torch.device | str = "cuda",
        dtype: torch.dtype = torch.bfloat16,
        *,
        extra_scratch_block: bool = False,
    ) -> None:
        self.num_layers = num_layers
        self.num_blocks = num_blocks
        self.num_kv_heads = num_kv_heads
        self.block_size = block_size
        self.head_dim = head_dim
        self.device = torch.device(device)
        self.dtype = dtype

        self.manager = BlockManager(num_blocks=num_blocks, block_size=block_size)
        # Optional dedicated scratch block outside BlockManager [0, num_blocks) so CUDA Graph
        # bucket padding writes never corrupt live sequences or affect block-conservation invariants.
        phys_blocks = num_blocks + 1 if extra_scratch_block else num_blocks
        self.scratch_block_id: int | None = num_blocks if extra_scratch_block else None
        # Physical pool per layer: [phys_blocks, num_kv_heads, block_size, head_dim]
        self.k_pools = [
            torch.empty(
                (phys_blocks, num_kv_heads, block_size, head_dim),
                device=self.device,
                dtype=dtype,
            )
            for _ in range(num_layers)
        ]
        self.v_pools = [
            torch.empty(
                (phys_blocks, num_kv_heads, block_size, head_dim),
                device=self.device,
                dtype=dtype,
            )
            for _ in range(num_layers)
        ]

    @property
    def pool_bytes(self) -> int:
        one = self.k_pools[0].numel() * self.k_pools[0].element_size()
        return 2 * self.num_layers * one

    def fork_sequence(self, src_seq_id: int, dst_seq_id: int) -> None:
        """Fork `src_seq_id` to `dst_seq_id` with zero KV copies (deferred tail COW on write)."""
        self.manager.fork_sequence(src_seq_id, dst_seq_id)

    def allocate_slots_with_cow(self, seq_id: int, num_new_tokens: int) -> list[tuple[int, int]]:
        """Allocate slots and physically copy any COW-duplicated tail blocks across all layers."""
        had_seq = seq_id in self.manager.page_tables
        prev_table = list(self.manager.page_tables[seq_id]) if had_seq else []
        prev_len = self.manager.seq_lens[seq_id] if had_seq else 0
        prev_cow_copies = self.manager.total_cow_copies

        slots, cow_copies = self.manager.allocate_slots_with_cow(seq_id, num_new_tokens)
        try:
            for old_bid, new_bid in cow_copies:
                for layer_idx in range(self.num_layers):
                    self.k_pools[layer_idx][new_bid].copy_(self.k_pools[layer_idx][old_bid])
                    self.v_pools[layer_idx][new_bid].copy_(self.v_pools[layer_idx][old_bid])
        except Exception:
            # Roll back page-table, refcount, and COW mutations so failed copies never leak or corrupt.
            cur_table = self.manager.page_tables.get(seq_id, [])
            for bid in cur_table[len(prev_table) :]:
                self.manager.dec_ref(bid)
            for old_bid, new_bid in cow_copies:
                self.manager.inc_ref(old_bid)
                self.manager.dec_ref(new_bid)
            if had_seq:
                self.manager.page_tables[seq_id] = prev_table
                self.manager.seq_lens[seq_id] = prev_len
            else:
                self.manager.page_tables.pop(seq_id, None)
                self.manager.seq_lens.pop(seq_id, None)
            self.manager.total_cow_copies = prev_cow_copies
            raise
        return slots

    def write_layer_kv(
        self,
        layer_idx: int,
        k_new: torch.Tensor,
        v_new: torch.Tensor,
        block_ids: torch.Tensor,
        block_offsets: torch.Tensor,
    ) -> None:
        """Scatter new K/V tokens [total_tokens, num_kv_heads, head_dim] into physical blocks."""
        self.k_pools[layer_idx][block_ids, :, block_offsets, :] = k_new
        self.v_pools[layer_idx][block_ids, :, block_offsets, :] = v_new

    def gather_sequence_kv(
        self,
        layer_idx: int,
        seq_id: int,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Gather ordered K/V [1, num_kv_heads, seq_len, head_dim] for a single sequence."""
        table = self.manager.page_tables[seq_id]
        seq_len = self.manager.seq_lens[seq_id]
        idx = torch.tensor(table, device=self.device, dtype=torch.long)
        # [num_seq_blocks, num_kv_heads, block_size, head_dim] -> [1, num_kv_heads, cap, head_dim]
        k = (
            self.k_pools[layer_idx]
            .index_select(0, idx)
            .permute(1, 0, 2, 3)
            .reshape(1, self.num_kv_heads, len(table) * self.block_size, self.head_dim)
        )
        v = (
            self.v_pools[layer_idx]
            .index_select(0, idx)
            .permute(1, 0, 2, 3)
            .reshape(1, self.num_kv_heads, len(table) * self.block_size, self.head_dim)
        )
        return k[:, :, :seq_len, :], v[:, :, :seq_len, :]

    def build_decode_block_tables(self, seq_ids: list[int]) -> tuple[torch.Tensor, torch.Tensor]:
        """Build padded int32 `[num_seqs, max_blocks]` block table and `[num_seqs]` context lens."""
        tables = [self.manager.page_tables[sid] for sid in seq_ids]
        lens = [self.manager.seq_lens[sid] for sid in seq_ids]
        max_blocks = max(len(t) for t in tables)
        padded = [t + [0] * (max_blocks - len(t)) for t in tables]
        block_tables = torch.tensor(padded, device=self.device, dtype=torch.int32)
        context_lens = torch.tensor(lens, device=self.device, dtype=torch.int32)
        return block_tables, context_lens

    def swap_out_sequence(self, seq_id: int) -> SwapRecord:
        """Copy all KV blocks of `seq_id` from GPU to CPU host memory and free GPU blocks."""
        table = self.manager.page_tables[seq_id]
        seq_len = self.manager.seq_lens[seq_id]
        idx = torch.tensor(table, device=self.device, dtype=torch.long)
        rec = SwapRecord(num_tokens=seq_len)
        for layer_idx in range(self.num_layers):
            k_cpu = self.k_pools[layer_idx].index_select(0, idx).to("cpu", non_blocking=False)
            v_cpu = self.v_pools[layer_idx].index_select(0, idx).to("cpu", non_blocking=False)
            rec.layers_kv.append((k_cpu, v_cpu))
        self.manager.free_sequence(seq_id)
        return rec

    def swap_in_sequence(self, seq_id: int, rec: SwapRecord) -> None:
        """Re-allocate GPU blocks for `seq_id` and copy KV blocks back from CPU host memory."""
        if seq_id in self.manager.page_tables:
            raise ValueError(f"Sequence {seq_id} is already active in page_tables.")
        if rec.num_tokens < 0:
            raise ValueError(f"Invalid SwapRecord num_tokens: {rec.num_tokens}")
        if len(rec.layers_kv) != self.num_layers:
            raise ValueError(
                f"SwapRecord has {len(rec.layers_kv)} layers, expected {self.num_layers}."
            )
        num_seq_blocks = len(rec.layers_kv[0][0]) if self.num_layers > 0 else 0
        expected_blocks = (
            (rec.num_tokens + self.block_size - 1) // self.block_size if rec.num_tokens > 0 else 0
        )
        if num_seq_blocks != expected_blocks:
            raise ValueError(
                f"SwapRecord block count ({num_seq_blocks}) does not match "
                f"num_tokens={rec.num_tokens} with block_size={self.block_size}"
            )
        if num_seq_blocks > self.manager.num_free_blocks:
            raise MemoryError("Not enough free GPU blocks to swap sequence back in.")
        new_blocks = [self.manager.alloc_block() for _ in range(num_seq_blocks)]
        try:
            idx = torch.tensor(new_blocks, device=self.device, dtype=torch.long)
            for layer_idx, (k_cpu, v_cpu) in enumerate(rec.layers_kv):
                self.k_pools[layer_idx].index_copy_(0, idx, k_cpu.to(self.device))
                self.v_pools[layer_idx].index_copy_(0, idx, v_cpu.to(self.device))
        except Exception:
            for bid in new_blocks:
                self.manager.dec_ref(bid)
            raise
        self.manager.page_tables[seq_id] = new_blocks
        self.manager.seq_lens[seq_id] = rec.num_tokens
