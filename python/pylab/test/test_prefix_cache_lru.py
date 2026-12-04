import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from prefix_cache_lru import PrefixCacheManager, TreeNode


def test_basic_insert_and_leaf_eviction():
    cache: PrefixCacheManager[str] = PrefixCacheManager()

    # Insert sequence root -> A (2 blocks) -> B (3 blocks)
    node_a = cache.insert_child(cache.root, "A", 2)
    node_b = cache.insert_child(node_a, "B", 3)

    assert cache.total_cached_blocks == 5
    # Only leaf B is in LRU; A has children so it cannot be evicted directly
    assert node_b.in_lru is True
    assert node_a.in_lru is False
    assert cache.evictable_blocks == 3

    # Evict 2 blocks -> B (3 blocks) should be evicted
    freed = cache.evict(2)
    assert freed == 3
    assert cache.total_cached_blocks == 2
    assert "B" not in node_a.children

    # Now A has no children and ref_count == 0, so A becomes an evictable leaf!
    assert node_a.in_lru is True
    assert cache.evictable_blocks == 2

    # Next eviction frees A
    freed_a = cache.evict(1)
    assert freed_a == 2
    assert cache.total_cached_blocks == 0
    assert cache.evictable_blocks == 0


def test_match_prefix_updates_lru_order():
    cache: PrefixCacheManager[str] = PrefixCacheManager()

    # Create two branches: root -> A -> B and root -> C -> D
    node_a = cache.insert_child(cache.root, "A", 1)
    node_b = cache.insert_child(node_a, "B", 1)

    node_c = cache.insert_child(cache.root, "C", 1)
    node_d = cache.insert_child(node_c, "D", 1)

    # Initial LRU order: B (older) -> D (newer)
    assert cache._head.next_lru is node_b

    # Touch branch A -> B via match_prefix
    matched_node, length = cache.match_prefix(["A", "B"])
    assert matched_node is node_b
    assert length == 2

    # Now B was accessed more recently, so D should be at LRU head
    assert cache._head.next_lru is node_d
    assert cache._tail.prev_lru is node_b


def test_locking_prevents_eviction_and_ancestor_protection():
    cache: PrefixCacheManager[str] = PrefixCacheManager()

    # Root -> P (common prefix)
    #        -> C1 (idle branch)
    #        -> C2 (active branch)
    node_p = cache.insert_child(cache.root, "P", 10)
    node_c1 = cache.insert_child(node_p, "C1", 5)
    node_c2 = cache.insert_child(node_p, "C2", 5)

    assert cache.total_cached_blocks == 20
    assert cache.evictable_blocks == 10  # C1 (5) + C2 (5)

    # Lock C2 for an active request
    cache.inc_ref(node_c2)
    assert node_c2.in_lru is False
    assert node_p.locked_children == 1
    assert cache.evictable_blocks == 5  # only C1 is evictable

    # Request 10 blocks: only C1 can be evicted, freeing 5 blocks
    freed = cache.evict(10)
    assert freed == 5
    assert "C1" not in node_p.children
    # P still has child C2, and C2 is locked -> P cannot be evicted!
    assert node_p.in_lru is False

    # Unlock C2 -> C2 enters LRU list
    cache.dec_ref(node_c2)
    assert node_c2.in_lru is True
    assert node_p.locked_children == 0
    assert cache.evictable_blocks == 5

    # Now evict C2 (5 blocks) -> P now has 0 children and 0 locks, so P enters LRU!
    freed = cache.evict(5)
    assert freed == 5
    assert "C2" not in node_p.children
    assert node_p.in_lru is True
    assert cache.evictable_blocks == 10

    # Finally P can be evicted
    freed = cache.evict(10)
    assert freed == 10
    assert cache.total_cached_blocks == 0


def test_direct_internal_node_locking():
    cache: PrefixCacheManager[str] = PrefixCacheManager()

    node_p = cache.insert_child(cache.root, "P", 4)
    node_c = cache.insert_child(node_p, "C", 2)

    # Active request locks prefix node P directly
    cache.inc_ref(node_p)
    assert node_p.ref_count == 1

    # Evict C (leaf)
    freed = cache.evict(2)
    assert freed == 2
    assert "C" not in node_p.children

    # P has 0 children now, but ref_count == 1 -> cannot be in LRU!
    assert node_p.in_lru is False
    assert cache.evictable_blocks == 0

    # Eviction should fail to free anything
    assert cache.evict(4) == 0

    # Once P is unlocked, it enters LRU immediately
    cache.dec_ref(node_p)
    assert node_p.in_lru is True
    assert cache.evictable_blocks == 4

    assert cache.evict(4) == 4
    assert cache.total_cached_blocks == 0
