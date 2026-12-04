#include <gtest/gtest.h>

#include <string>
#include <vector>

#include "utils/prefix_cache_lru.h"

namespace {

using cclab::PrefixCacheManager;

TEST(PrefixCacheLruTest, BasicInsertAndLeafEviction) {
    PrefixCacheManager<std::string> cache;

    auto* node_a = cache.InsertChild(cache.Root(), "A", 2);
    auto* node_b = cache.InsertChild(node_a, "B", 3);

    EXPECT_EQ(cache.TotalCachedBlocks(), 5);
    EXPECT_TRUE(node_b->in_lru);
    EXPECT_FALSE(node_a->in_lru);
    EXPECT_EQ(cache.EvictableBlocks(), 3);

    // Evict 2 blocks -> B (3 blocks) is evicted.
    int freed = cache.Evict(2);
    EXPECT_EQ(freed, 3);
    EXPECT_EQ(cache.TotalCachedBlocks(), 2);
    EXPECT_TRUE(node_a->children.empty());

    // A is now an evictable leaf.
    EXPECT_TRUE(node_a->in_lru);
    EXPECT_EQ(cache.EvictableBlocks(), 2);

    // Evict A.
    int freed_a = cache.Evict(1);
    EXPECT_EQ(freed_a, 2);
    EXPECT_EQ(cache.TotalCachedBlocks(), 0);
    EXPECT_EQ(cache.EvictableBlocks(), 0);
}

TEST(PrefixCacheLruTest, MatchPrefixUpdatesLruOrder) {
    PrefixCacheManager<std::string> cache;

    auto* node_a = cache.InsertChild(cache.Root(), "A", 1);
    auto* node_b = cache.InsertChild(node_a, "B", 1);

    auto* node_c = cache.InsertChild(cache.Root(), "C", 1);
    auto* node_d = cache.InsertChild(node_c, "D", 1);

    // Initial LRU: B was inserted before D, so B is at head.
    // Touch A -> B via MatchPrefix.
    auto [matched, len] = cache.MatchPrefix({"A", "B"});
    EXPECT_EQ(matched, node_b);
    EXPECT_EQ(len, 2);

    // Now B is newer than D -> D must be evicted first!
    int freed = cache.Evict(1);
    EXPECT_EQ(freed, 1);
    EXPECT_TRUE(node_c->children.empty());
    EXPECT_EQ(cache.TotalCachedBlocks(), 3);
}

TEST(PrefixCacheLruTest, LockingPreventsEvictionAndProtectsAncestors) {
    PrefixCacheManager<std::string> cache;

    auto* node_p = cache.InsertChild(cache.Root(), "P", 10);
    auto* node_c1 = cache.InsertChild(node_p, "C1", 5);
    auto* node_c2 = cache.InsertChild(node_p, "C2", 5);

    EXPECT_EQ(cache.TotalCachedBlocks(), 20);
    EXPECT_EQ(cache.EvictableBlocks(), 10);

    // Lock C2 for an active query.
    cache.IncRef(node_c2);
    EXPECT_FALSE(node_c2->in_lru);
    EXPECT_EQ(node_p->locked_children, 1);
    EXPECT_EQ(cache.EvictableBlocks(), 5);

    // Request 10 blocks: only C1 (5 blocks) can be evicted.
    int freed = cache.Evict(10);
    EXPECT_EQ(freed, 5);
    EXPECT_FALSE(node_p->in_lru);

    // Unlock C2.
    cache.DecRef(node_c2);
    EXPECT_TRUE(node_c2->in_lru);
    EXPECT_EQ(node_p->locked_children, 0);

    // Evict C2 -> P becomes evictable.
    freed = cache.Evict(5);
    EXPECT_EQ(freed, 5);
    EXPECT_TRUE(node_p->in_lru);
    EXPECT_EQ(cache.EvictableBlocks(), 10);

    // Evict P.
    freed = cache.Evict(10);
    EXPECT_EQ(freed, 10);
    EXPECT_EQ(cache.TotalCachedBlocks(), 0);
}

TEST(PrefixCacheLruTest, DirectInternalNodeLocking) {
    PrefixCacheManager<std::string> cache;

    auto* node_p = cache.InsertChild(cache.Root(), "P", 4);
    cache.InsertChild(node_p, "C", 2);

    cache.IncRef(node_p);
    EXPECT_EQ(node_p->ref_count, 1);

    int freed = cache.Evict(2);
    EXPECT_EQ(freed, 2);
    EXPECT_FALSE(node_p->in_lru);
    EXPECT_EQ(cache.EvictableBlocks(), 0);

    // Cannot evict P while locked.
    EXPECT_EQ(cache.Evict(4), 0);

    cache.DecRef(node_p);
    EXPECT_TRUE(node_p->in_lru);
    EXPECT_EQ(cache.EvictableBlocks(), 4);
    EXPECT_EQ(cache.Evict(4), 4);
    EXPECT_EQ(cache.TotalCachedBlocks(), 0);
}

} // namespace
