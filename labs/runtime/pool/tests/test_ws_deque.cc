#include <atomic>
#include <cstddef>
#include <memory>
#include <thread>
#include <vector>

#include "gtest/gtest.h"
#include "wstp/cache_padding.h"
#include "wstp/lockfree_ws_deque.h"
#include "wstp/ws_deque.h"

namespace external_cache_padding_check {

struct ExternalAligned {
    WSTP_CACHELINE_ALIGN int counter;
};

struct ExternalMultiPadded {
    int a;
    WSTP_CACHELINE_PADDING(sizeof(int));
    int b;
    WSTP_CACHELINE_PADDING(sizeof(int));
    int c;
};

struct ExternalExactMultiple64 {
    char a[64];
    WSTP_CACHELINE_PADDING(sizeof(a));
    int b;
};

} // namespace external_cache_padding_check

namespace wstp {

TEST(WSDequeTest, EmptyDeques) {
    WSDeque deque(1024);
    EXPECT_TRUE(deque.Empty());
    EXPECT_EQ(deque.Size(), 0);
    EXPECT_EQ(deque.Capacity(), 1024);
}

TEST(WSDequeTest, PopEmptyDoesNotUnderflow) {
    WSDeque deque(2);
    for (int i = 0; i < 100; ++i) {
        EXPECT_EQ(deque.PopBottom(), nullptr);
        EXPECT_EQ(deque.StealTop(), nullptr);
        EXPECT_EQ(deque.Size(), 0);
    }
    int value = 0;
    deque.PushBottom([&value] { value = 42; });
    auto task = deque.PopBottom();
    ASSERT_TRUE(task);
    task();
    EXPECT_EQ(value, 42);
}

TEST(WSDequeTest, GrowthPreservesEveryTaskInFifoOrder) {
    WSDeque deque(2);
    std::vector<int> values;
    for (int i = 0; i < 1000; ++i) {
        deque.PushBottom([&values, i] { values.push_back(i); });
    }
    EXPECT_GE(deque.Capacity(), 1000);
    while (auto task = deque.StealTop()) {
        task();
    }
    ASSERT_EQ(values.size(), 1000);
    for (int i = 0; i < 1000; ++i) {
        EXPECT_EQ(values[i], i);
    }
    EXPECT_TRUE(deque.Empty());
}

TEST(WSDequeTest, InvalidCapacityIsRejected) {
    EXPECT_THROW(WSDeque(0), std::invalid_argument);
    EXPECT_THROW(WSDeque(3), std::invalid_argument);
}

TEST(WSDequeTest, PushPop) {
    WSDeque deque(1024);

    deque.PushBottom([]() { return 1; });
    deque.PushBottom([]() { return 2; });
    deque.PushBottom([]() { return 3; });

    EXPECT_FALSE(deque.Empty());
    EXPECT_EQ(deque.Size(), 3);

    // Pop returns in LIFO order (bottom)
    auto task3 = deque.PopBottom();
    auto task2 = deque.PopBottom();
    auto task1 = deque.PopBottom();

    EXPECT_TRUE(deque.Empty());
    EXPECT_EQ(deque.Size(), 0);
    EXPECT_NE(task3, nullptr);
    EXPECT_NE(task2, nullptr);
    EXPECT_NE(task1, nullptr);
}

TEST(WSDequeTest, StealFromEmpty) {
    WSDeque deque(1024);

    // Steal from empty deque should return nullptr
    auto task = deque.StealTop();
    EXPECT_EQ(task, nullptr);
}

TEST(WSDequeTest, SingleElementRace) {
    WSDeque deque(1024);
    std::atomic<int> owner_got {0};
    std::atomic<int> thief_got {0};

    deque.PushBottom([]() { return 42; });

    // Simulate race: owner and thief both try to get the single element
    std::thread owner([&deque, &owner_got]() {
        auto task = deque.PopBottom();
        if (task) {
            owner_got.store(1);
        }
    });

    std::thread thief([&deque, &thief_got]() {
        auto task = deque.StealTop();
        if (task) {
            thief_got.store(1);
        }
    });

    owner.join();
    thief.join();

    // Exactly one should get the task
    EXPECT_EQ(owner_got.load() + thief_got.load(), 1);
}

TEST(WSDequeTest, MultipleOwnersMultipleThieves) {
    WSDeque deque(1024);
    constexpr int kElements = 1000;

    // Push all elements
    for (int i = 0; i < kElements; ++i) {
        deque.PushBottom([i]() { return i; });
    }

    std::atomic<int> owner_count {0};
    std::atomic<int> thief_count {0};
    std::atomic<int> total {0};

    // Owner pops some elements
    std::thread owner([&deque, &owner_count, &total]() {
        for (int i = 0; i < kElements / 2; ++i) {
            auto task = deque.PopBottom();
            if (task) {
                owner_count.fetch_add(1);
                total.fetch_add(1);
            }
        }
    });

    // Thief steals some elements
    std::thread thief([&deque, &thief_count, &total]() {
        for (int i = 0; i < kElements / 2; ++i) {
            auto task = deque.StealTop();
            if (task) {
                thief_count.fetch_add(1);
                total.fetch_add(1);
            }
        }
    });

    owner.join();
    thief.join();

    // All elements should be consumed
    EXPECT_EQ(total.load(), kElements);
}

TEST(WSDequeTest, StressTest) {
    WSDeque deque(1024);
    constexpr int kIterations = 10000;

    std::atomic<int> pushed {0};
    std::atomic<int> popped {0};

    std::thread pusher([&deque, &pushed]() {
        for (int i = 0; i < kIterations; ++i) {
            deque.PushBottom([i]() { return i; });
            pushed.fetch_add(1);
        }
    });

    std::vector<std::thread> workers;
    for (int i = 0; i < 4; ++i) {
        workers.emplace_back([&deque, &popped]() {
            while (popped.load() < kIterations) {
                auto task = deque.PopBottom();
                if (task) {
                    popped.fetch_add(1);
                } else {
                    // Try steal if pop failed
                    task = deque.StealTop();
                    if (task) {
                        popped.fetch_add(1);
                    }
                }
            }
        });
    }

    pusher.join();
    for (auto& w : workers) {
        w.join();
    }

    EXPECT_EQ(pushed.load(), kIterations);
    EXPECT_EQ(popped.load(), kIterations);
    EXPECT_TRUE(deque.Empty());
}

TEST(WSDequeTest, CapacityNotExceeded) {
    WSDeque deque(64); // Small capacity

    // Exceeding the initial capacity must grow without losing tasks.
    for (int i = 0; i < 100; ++i) {
        deque.PushBottom([i]() { return i; });
    }

    // We can still pop tasks
    int count = 0;
    while (deque.PopBottom() != nullptr) {
        count++;
    }

    EXPECT_EQ(count, 100);
}

TEST(LockFreeWSDequeTest, BasicPushPopStealAndGrow) {
    LockFreeWSDeque deque(4);
    std::atomic<int> alive {0};
    for (int i = 0; i < 200; ++i) {
        auto guard = std::shared_ptr<int>(new int(i), [&alive](int* p) {
            alive.fetch_sub(1, std::memory_order_relaxed);
            delete p;
        });
        alive.fetch_add(1, std::memory_order_relaxed);
        deque.PushBottom([guard = std::move(guard)]() { (void)guard; });
    }
    EXPECT_EQ(deque.Size(), 200u);

    int consumed = 0;
    for (int i = 0; i < 100; ++i) {
        Task t = deque.PopBottom();
        ASSERT_TRUE(t);
        t();
        ++consumed;
    }
    for (int i = 0; i < 100; ++i) {
        Task stolen;
        auto status = deque.StealTop(stolen);
        ASSERT_EQ(status, LockFreeWSDeque::StealStatus::kSuccess);
        ASSERT_TRUE(stolen);
        stolen();
        ++consumed;
    }
    EXPECT_EQ(consumed, 200);
    EXPECT_TRUE(deque.Empty());
    EXPECT_EQ(alive.load(), 0);
}

TEST(LockFreeWSDequeTest, ConcurrentSizeNeverExceedsCapacity) {
    constexpr size_t kCap = 4;
    LockFreeWSDeque deque(kCap);
    std::atomic<bool> stop {false};
    std::atomic<bool> overflowed {false};

    std::thread owner([&]() {
        for (int i = 0; i < 50000; ++i) {
            deque.PushBottom([]() {});
            (void)deque.PopBottom();
        }
        stop.store(true, std::memory_order_release);
    });

    std::vector<std::thread> readers;
    for (int r = 0; r < 4; ++r) {
        readers.emplace_back([&]() {
            while (!stop.load(std::memory_order_acquire)) {
                if (deque.Size() > kCap) {
                    overflowed.store(true, std::memory_order_relaxed);
                }
            }
        });
    }

    owner.join();
    for (auto& t : readers) {
        t.join();
    }
    EXPECT_FALSE(overflowed.load());
}

TEST(CachePaddingTest, ExternalNamespaceAlignmentAndMultiplePadding) {
    using namespace external_cache_padding_check;
    EXPECT_EQ(alignof(ExternalAligned), kCacheLineSize);
    EXPECT_EQ(offsetof(ExternalMultiPadded, b), kCacheLineSize);
    EXPECT_EQ(offsetof(ExternalMultiPadded, c), 2u * kCacheLineSize);
    EXPECT_EQ(offsetof(ExternalExactMultiple64, b), 64u);
    EXPECT_EQ(sizeof(ExternalExactMultiple64), 68u);
}

} // namespace wstp
