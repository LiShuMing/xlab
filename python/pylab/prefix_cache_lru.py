"""Constrained LRU cache manager for tree-structured KV cache (PagedAttention / RadixTree).

Core principles:
- Physical prefix dependency requires leaf-to-root eviction: a parent cannot be
  evicted while any child is still alive in the cache tree.
- A node is directly evictable iff ``ref_count == 0`` and ``len(children) == 0``.
- An intrusive/doubly-linked LRU list only contains currently evictable leaf nodes.
- Ancestor locking (``locked_children``): when a descendant's subtree becomes locked
  (transitions from unlocked to locked), ancestors track this with early stopping;
  when all descendants are evicted and all locks released, parent enters LRU list.
- Re-accessed evictable nodes in ``match_prefix`` move to LRU tail in O(1).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass
class TreeNode(Generic[T]):
    token: T | None
    num_blocks: int
    parent: TreeNode[T] | None = None
    ref_count: int = 0
    locked_children: int = 0
    last_access: int = 0

    # Pointers for intrusive doubly-linked LRU list
    prev_lru: TreeNode[T] | None = None
    next_lru: TreeNode[T] | None = None
    in_lru: bool = False

    def __post_init__(self) -> None:
        self.children: dict[T, TreeNode[T]] = {}

    def is_locked(self) -> bool:
        return self.ref_count > 0 or self.locked_children > 0

    def is_evictable(self) -> bool:
        return self.ref_count == 0 and len(self.children) == 0


class PrefixCacheManager(Generic[T]):
    """Manages radix/prefix tree nodes with constrained LRU eviction."""

    def __init__(self) -> None:
        self.root: TreeNode[T] = TreeNode(token=None, num_blocks=0)
        # Dummy head and tail for doubly-linked LRU list (head = oldest, tail = newest)
        self._head: TreeNode[T] = TreeNode(token=None, num_blocks=0)
        self._tail: TreeNode[T] = TreeNode(token=None, num_blocks=0)
        self._head.next_lru = self._tail
        self._tail.prev_lru = self._head

        self.time_counter: int = 0
        self.total_cached_blocks: int = 0
        self.evictable_blocks: int = 0

    # ------------------ LRU list helpers (O(1)) ------------------

    def _remove_from_lru(self, node: TreeNode[T]) -> None:
        if not node.in_lru:
            return
        prev_node = node.prev_lru
        next_node = node.next_lru
        assert prev_node is not None and next_node is not None
        prev_node.next_lru = next_node
        next_node.prev_lru = prev_node

        node.prev_lru = None
        node.next_lru = None
        node.in_lru = False
        self.evictable_blocks -= node.num_blocks

    def _push_back_lru(self, node: TreeNode[T]) -> None:
        if node.in_lru or node is self.root:
            return
        prev_node = self._tail.prev_lru
        assert prev_node is not None

        prev_node.next_lru = node
        node.prev_lru = prev_node
        node.next_lru = self._tail
        self._tail.prev_lru = node

        node.in_lru = True
        self.evictable_blocks += node.num_blocks

    def _touch_node(self, node: TreeNode[T]) -> None:
        self.time_counter += 1
        node.last_access = self.time_counter
        if node.in_lru:
            # Move to tail (most recently used)
            self._remove_from_lru(node)
            self._push_back_lru(node)

    # ------------------ Core Tree Operations ------------------

    def match_prefix(self, tokens: Sequence[T]) -> tuple[TreeNode[T], int]:
        """Descends the prefix tree matching tokens, updating access timestamps.

        Returns (matched_node, matched_length).
        """
        curr = self.root
        matched_len = 0
        for token in tokens:
            if token not in curr.children:
                break
            curr = curr.children[token]
            matched_len += 1
            self._touch_node(curr)
        return curr, matched_len

    def insert_child(
        self,
        parent: TreeNode[T],
        token: T,
        num_blocks: int,
    ) -> TreeNode[T]:
        """Insert a child under parent.

        The new child is a leaf and initially evictable if ref_count == 0.
        Parent is no longer a leaf, so if parent was in LRU, it is removed.
        """
        if token in parent.children:
            child = parent.children[token]
            self._touch_node(child)
            return child

        if parent.in_lru:
            self._remove_from_lru(parent)

        self.time_counter += 1
        child = TreeNode(
            token=token,
            num_blocks=num_blocks,
            parent=parent,
            last_access=self.time_counter,
        )
        parent.children[token] = child
        self.total_cached_blocks += num_blocks

        # Leaf starts with ref_count=0, so it is evictable
        self._push_back_lru(child)
        return child

    def insert_sequence(
        self,
        from_node: TreeNode[T],
        tokens: Sequence[T],
        blocks_per_token: int = 1,
    ) -> TreeNode[T]:
        """Insert a sequence of tokens starting from ``from_node``."""
        curr = from_node
        for token in tokens:
            curr = self.insert_child(curr, token, blocks_per_token)
        return curr

    def inc_ref(self, node: TreeNode[T]) -> None:
        """Lock a node for an active inference request.

        If ref_count transitions 0 -> 1, node leaves LRU list.
        Propagates locked_children up the ancestor chain with early stopping.
        """
        if node is self.root:
            return

        was_locked = node.is_locked()
        node.ref_count += 1

        if node.in_lru:
            self._remove_from_lru(node)

        # If node transitioned from completely unlocked to locked, notify ancestors
        if not was_locked:
            p = node.parent
            while p is not None and p is not self.root:
                p_was_locked = p.is_locked()
                p.locked_children += 1
                if p.in_lru:
                    self._remove_from_lru(p)
                if p_was_locked:
                    # Ancestor was already locked through another branch or ref_count > 0;
                    # its higher ancestors already counted it.
                    break
                p = p.parent

    def dec_ref(self, node: TreeNode[T]) -> None:
        """Unlock a node when an active request completes.

        If ref_count transitions to 0 and node has no children, it enters LRU.
        Propagates unlocked state up the ancestor chain with early stopping.
        """
        if node is self.root:
            return
        if node.ref_count <= 0:
            raise ValueError("dec_ref called on node with ref_count <= 0")

        node.ref_count -= 1
        now_unlocked = not node.is_locked()

        if node.is_evictable() and not node.in_lru:
            self._push_back_lru(node)

        # If this node transitioned to completely unlocked, notify ancestors
        if now_unlocked:
            p = node.parent
            while p is not None and p is not self.root:
                p.locked_children -= 1
                if p.is_locked():
                    # Ancestor is still locked via another branch or its own ref_count
                    break
                if p.is_evictable() and not p.in_lru:
                    self._push_back_lru(p)
                p = p.parent

    def evict(self, target_blocks: int) -> int:
        """Evict at least ``target_blocks`` from LRU head (oldest evictable leaves).

        Returns the number of blocks actually freed.
        """
        freed = 0
        while freed < target_blocks and self._head.next_lru is not self._tail:
            victim = self._head.next_lru
            assert victim is not None
            assert victim.is_evictable(), "Only evictable leaves should be in LRU"

            # 1. Remove from LRU
            self._remove_from_lru(victim)

            # 2. Free physical blocks
            freed += victim.num_blocks
            self.total_cached_blocks -= victim.num_blocks

            # 3. Detach from parent
            parent = victim.parent
            if parent is not None and victim.token in parent.children:
                del parent.children[victim.token]

                # 4. If parent now has no children and is not locked, it becomes an evictable leaf!
                if parent.is_evictable() and parent is not self.root:
                    self._push_back_lru(parent)

        return freed
