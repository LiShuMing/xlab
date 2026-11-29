#include <atomic>
#include <limits>
#include <string>
#include <thread>

#include "gtest/gtest.h"
#include "tinykv/memtable/memtable.hpp"

namespace tinykv {
namespace {
struct IntegerComparator : Comparator<int> {
    int Compare(const int& a, const int& b) const override { return (a > b) - (a < b); }
};

struct TrackedValue {
    inline static int live = 0;
    TrackedValue() { ++live; }
    TrackedValue(const TrackedValue&) { ++live; }
    ~TrackedValue() { --live; }
    TrackedValue& operator=(const TrackedValue&) = default;
};

TEST(StorageRegression, EmptyIteratorNeverExposesSentinel) {
    MemTable table;
    auto it = table.NewIterator();
    it.SeekToLast();
    EXPECT_FALSE(it.Valid());
    it.SeekToFirst();
    EXPECT_FALSE(it.Valid());
    table.Put(Slice(nullptr), Slice(nullptr, 0));
    std::string value = "previous";
    ASSERT_TRUE(table.Get(Slice(), &value));
    EXPECT_TRUE(value.empty());
    it = table.NewIterator();
    it.SeekToLast();
    ASSERT_TRUE(it.Valid());
    EXPECT_TRUE(it.CurrentKey().empty());
    it.Prev();
    EXPECT_FALSE(it.Valid());
    it.Prev();
    it.Next();
    EXPECT_FALSE(it.Valid());
    table.Delete(Slice());
    it.SeekToLast();
    EXPECT_FALSE(it.Valid());
}

TEST(StorageRegression, DestroysUnlinkedOwningValues) {
    EXPECT_EQ(TrackedValue::live, 0);
    Arena arena;
    IntegerComparator comparator;
    {
        SkipList<int, TrackedValue> list(&comparator, &arena, 42);
        TrackedValue value;
        list.Insert(1, value);
        list.Insert(2, value);
        list.Delete(1);
        EXPECT_EQ(TrackedValue::live, 4);
    }
    EXPECT_EQ(TrackedValue::live, 0);
}

TEST(StorageRegression, EmptySliceComparisonAndNodeOverflow) {
    Slice null_empty(nullptr, 0);
    EXPECT_EQ(null_empty, Slice());
    EXPECT_EQ(null_empty.Compare(Slice(nullptr)), 0);
    EXPECT_TRUE(null_empty.ToString().empty());
    Arena arena;
    EXPECT_THROW(arena.AllocateNode(1, 1, -1), std::bad_alloc);
    EXPECT_THROW(arena.AllocateNode(1, std::numeric_limits<size_t>::max(), 2), std::bad_alloc);
}

TEST(StorageRegression, ConcurrentPointOperationsAndMemoryUsage) {
    MemTable table;
    std::atomic<bool> done{false};
    std::thread writer([&] {
        for (int i = 0; i < 1000; ++i) {
            table.Put(std::to_string(i), std::to_string(i));
        }
        done.store(true);
    });
    while (!done.load()) {
        std::string value;
        table.Get("1", &value);
        (void)table.Size();
        (void)table.ApproximateMemoryUsage();
    }
    writer.join();
    EXPECT_EQ(table.Size(), 1000U);
}
}  // namespace
}  // namespace tinykv
