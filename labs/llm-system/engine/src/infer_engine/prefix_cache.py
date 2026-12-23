"""M2.4: Block-aligned Radix Tree Prefix Cache with pluggable eviction (LRU vs LFU-Freq).

Caches full physical KV blocks keyed by token-block tuples along a prefix tree:
  - While cached, the RadixTree holds 1 extra refcount on every cached physical block.
  - Active sequences using a cached block also hold their own refcount (rc >= 2), making
    active blocks PINNED (non-evictable).
  - Only leaf nodes with refcount == 1 (held solely by the prefix cache) are evictable
    candidates when the BlockManager runs low on free blocks!
  - Directly transfers the cache eviction methodology from `labs/cache/`: compares pure
    LRU vs frequency-aware LFU under shared-prompt + one-hit scan workloads.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from infer_engine.paged_kv import BlockManager


@dataclass
class RadixNode:
    """One full block_size chunk of tokens mapped to a physical KV block."""

    block_tokens: tuple[int, ...]
    block_id: int
    parent: RadixNode | None = None
    children: dict[tuple[int, ...], RadixNode] = field(default_factory=dict)
    last_access_step: int = 0
    hit_count: int = 1


class RadixPrefixCache:
    """Radix tree indexing full KV blocks with LRU or LFU (frequency-aware) leaf eviction."""

    def __init__(
        self,
        block_manager: BlockManager,
        eviction_policy: str = "lru",
    ) -> None:
        if eviction_policy not in ("lru", "lfu"):
            raise ValueError(f"Unsupported eviction policy: {eviction_policy}")
        self.manager = block_manager
        self.eviction_policy = eviction_policy
        self.root = RadixNode(block_tokens=(), block_id=-1, parent=None)
        self._cached_block_ids: set[int] = set()
        self._step = 0
        self.total_lookup_blocks = 0
        self.total_hit_blocks = 0
        self.total_evictions = 0
        self.manager.register_external_ref_provider(self.block_ref_counts)

    def block_ref_counts(self) -> dict[int, int]:
        """Return `{block_id: 1}` for every physical block currently held by the radix tree."""
        return {bid: 1 for bid in self._cached_block_ids}

    def match_prefix(
        self, token_ids: list[int], *, record_stats: bool = True
    ) -> tuple[list[int], int]:
        """Return (matched_physical_block_ids, matched_token_count) aligned to block_size.

        Leaves at least 1 token uncached if the entire prompt matches so the model still
        produces logits for the last prompt token without changing engine semantics.
        When `record_stats=False`, performs a read-only probe without mutating LRU/LFU
        counters or lookup telemetry (call `record_prefix_match` once admission commits).
        """
        bs = self.manager.block_size
        # At most floor((len - 1) / bs) full prefix blocks so final token still runs forward.
        max_blocks = max(0, (len(token_ids) - 1) // bs)
        if record_stats:
            self._step += 1
            self.total_lookup_blocks += max_blocks

        node = self.root
        matched_blocks: list[int] = []
        for blk_idx in range(max_blocks):
            chunk = tuple(token_ids[blk_idx * bs : (blk_idx + 1) * bs])
            child = node.children.get(chunk)
            if child is None:
                break
            if record_stats:
                child.last_access_step = self._step
                child.hit_count += 1
            matched_blocks.append(child.block_id)
            node = child

        if record_stats:
            self.total_hit_blocks += len(matched_blocks)
        return matched_blocks, len(matched_blocks) * bs

    def record_prefix_match(self, token_ids: list[int], matched_num_blocks: int) -> None:
        """Commit lookup telemetry and LRU/LFU recency/frequency after a probe is admitted."""
        bs = self.manager.block_size
        max_blocks = max(0, (len(token_ids) - 1) // bs)
        self._step += 1
        self.total_lookup_blocks += max_blocks

        node = self.root
        recorded = 0
        for blk_idx in range(min(matched_num_blocks, max_blocks)):
            chunk = tuple(token_ids[blk_idx * bs : (blk_idx + 1) * bs])
            child = node.children.get(chunk)
            if child is None:
                break
            child.last_access_step = self._step
            child.hit_count += 1
            recorded += 1
            node = child
        self.total_hit_blocks += recorded

    def insert_sequence_blocks(
        self,
        token_ids: list[int],
        physical_blocks: list[int],
        *,
        seq_id: int | None = None,
    ) -> int:
        """Insert all full blocks of a completed/prefilled sequence into the radix tree.

        Enforces single-node ownership per physical block (rejecting duplicate `block_id`s
        under distinct paths atomically with `ValueError`) and maintains ancestor/child
        refcount monotonicity (`rc(parent) >= rc(child)`):
          - When `seq_id` is supplied, duplicate prefix blocks in `page_tables[seq_id]`
            (and any active forked siblings sharing them) are deduplicated onto the
            canonical cached `block_id`, reclaiming redundant physical blocks immediately.
          - When `seq_id` is `None`, insertion stops at the first existing chunk whose
            cached `block_id` differs from `physical_blocks[blk_idx]`.

        Returns the number of newly cached blocks (each gets +1 refcount owned by the tree).
        """
        bs = self.manager.block_size
        if seq_id is not None:
            if seq_id not in self.manager.page_tables:
                raise KeyError(f"Unknown sequence: {seq_id}")
            seq_table = self.manager.page_tables[seq_id]
            num_full = min(len(seq_table), len(physical_blocks), len(token_ids) // bs)
            if list(physical_blocks[:num_full]) != seq_table[:num_full]:
                raise ValueError("physical_blocks does not match manager.page_tables[seq_id]")
        else:
            num_full = min(len(physical_blocks), len(token_ids) // bs)

        # Phase 1: Validate the full insertion plan before mutating the tree or refcounts.
        node = self.root
        existing_steps: list[tuple[int, RadixNode, int]] = []
        new_steps: list[tuple[tuple[int, ...], int]] = []
        pending_new_bids: set[int] = set()
        remapped_bids: set[int] = set()
        diverged = False

        for blk_idx in range(num_full):
            chunk = tuple(token_ids[blk_idx * bs : (blk_idx + 1) * bs])
            bid = physical_blocks[blk_idx]
            if not diverged:
                existing = node.children.get(chunk)
                if existing is not None:
                    existing_steps.append((blk_idx, existing, bid))
                    node = existing
                    if existing.block_id != bid:
                        if seq_id is None:
                            break
                        remapped_bids.add(bid)
                    continue
                diverged = True

            if not (0 <= bid < self.manager.num_blocks) or self.manager.refcounts[bid] <= 0:
                raise ValueError(f"Cannot cache unallocated physical block {bid}")
            if bid in self._cached_block_ids or bid in pending_new_bids or bid in remapped_bids:
                raise ValueError(f"Physical block {bid} is already cached under another radix path")
            pending_new_bids.add(bid)
            new_steps.append((chunk, bid))

        # Phase 2: Commit metadata updates, live-sequence deduplication, and new nodes.
        self._step += 1
        for blk_idx, existing, bid in existing_steps:
            existing.last_access_step = self._step
            existing.hit_count += 1
            if seq_id is not None and existing.block_id != bid:
                for table in self.manager.page_tables.values():
                    if blk_idx < len(table) and table[blk_idx] == bid:
                        self.manager.inc_ref(existing.block_id)
                        table[blk_idx] = existing.block_id
                        self.manager.dec_ref(bid)

        for chunk, bid in new_steps:
            self.manager.inc_ref(bid)
            child = RadixNode(
                block_tokens=chunk,
                block_id=bid,
                parent=node,
                last_access_step=self._step,
                hit_count=1,
            )
            node.children[chunk] = child
            self._cached_block_ids.add(bid)
            node = child

        return len(new_steps)

    def _collect_evictable_leaves(self) -> list[RadixNode]:
        leaves: list[RadixNode] = []
        stack = list(self.root.children.values())
        while stack:
            node = stack.pop()
            if not node.children:
                # Only evict leaves not currently pinned by any active sequence (rc == 1).
                if self.manager.refcounts[node.block_id] == 1:
                    leaves.append(node)
            else:
                stack.extend(node.children.values())
        return leaves

    def num_evictable_blocks(self) -> int:
        """Return exact number of cached blocks reclaimable by repeated bottom-up leaf eviction."""

        def _count_reclaimable(node: RadixNode) -> tuple[int, bool]:
            total = 0
            all_children_reclaimable = True
            for child in node.children.values():
                sub_count, child_reclaimable = _count_reclaimable(child)
                total += sub_count
                if not child_reclaimable:
                    all_children_reclaimable = False
            reclaimable = all_children_reclaimable and self.manager.refcounts[node.block_id] == 1
            if reclaimable:
                total += 1
            return total, reclaimable

        return sum(_count_reclaimable(child)[0] for child in self.root.children.values())

    def evict(self, num_blocks_needed: int) -> int:
        """Evict up to `num_blocks_needed` unpinned leaf blocks to free GPU memory."""
        evicted = 0
        while evicted < num_blocks_needed:
            candidates = self._collect_evictable_leaves()
            if not candidates:
                break
            if self.eviction_policy == "lru":
                victim = min(candidates, key=lambda n: n.last_access_step)
            else:
                # Frequency-aware LFU with LRU tie-breaker (protects hot system prompts from scan pollution)
                victim = min(candidates, key=lambda n: (n.hit_count, n.last_access_step))

            if victim.parent is None:
                raise RuntimeError("Cannot evict root node from RadixPrefixCache")
            del victim.parent.children[victim.block_tokens]
            self._cached_block_ids.remove(victim.block_id)
            freed = self.manager.dec_ref(victim.block_id)
            if not freed:
                raise RuntimeError(
                    f"Expected victim block {victim.block_id} to be freed on eviction"
                )
            evicted += 1
            self.total_evictions += 1
        return evicted

    def clear(self) -> None:
        """Evict all unpinned cached blocks (used at end of run to assert zero block leaks)."""
        while self.evict(10_000) > 0:
            pass

    @property
    def hit_rate(self) -> float:
        if self.total_lookup_blocks == 0:
            return 0.0
        return self.total_hit_blocks / self.total_lookup_blocks
