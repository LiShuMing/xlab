#include <atomic>
#include <chrono>
#include <functional>
#include <future>
#include <memory>
#include <numeric>
#include <stdexcept>
#include <thread>
#include <type_traits>
#include <utility>
#include <vector>

#include "gtest/gtest.h"
#include "wstp/thread_pool.h"

namespace wstp {

// Test basic task execution
TEST(ThreadPoolTest, BasicSubmission) {
    ThreadPool pool(4, false);

    auto future = pool.Submit([]() { return 42; });
    EXPECT_EQ(future.get(), 42);
}

TEST(ThreadPoolTest, MultipleSubmissions) {
    ThreadPool pool(4, false);
    std::vector<std::future<int>> futures;

    for (int i = 0; i < 10; ++i) {
        futures.push_back(pool.Submit([i]() { return i * i; }));
    }

    for (int i = 0; i < 10; ++i) {
        EXPECT_EQ(futures[i].get(), i * i);
    }
}

TEST(ThreadPoolTest, VoidTaskExecution) {
    ThreadPool pool(4, false);
    std::atomic<int> counter {0};

    for (int i = 0; i < 100; ++i) {
        pool.Submit([&counter]() { counter.fetch_add(1); });
    }

    // Wait for all tasks to complete
    pool.Stop();
    EXPECT_EQ(counter.load(), 100);
}

TEST(ThreadPoolTest, StopIdempotent) {
    ThreadPool pool(4, false);

    // Submit some work
    pool.Submit([]() { std::this_thread::sleep_for(std::chrono::milliseconds(10)); });

    // Stop multiple times should not crash
    pool.Stop();
    pool.Stop();
    pool.Stop();
}

TEST(ThreadPoolTest, SubmitAfterStop) {
    for (auto mode : {ScheduleMode::kGlobalQueue, ScheduleMode::kMutexWorkStealing,
                      ScheduleMode::kLockFreeChaseLev}) {
        ThreadPool pool(4, mode);
        pool.Stop();

        auto future = pool.Submit([]() { return 42; });
        EXPECT_THROW(future.get(), std::runtime_error);
        auto multi_future = pool.Submit([](int a, int b) { return a + b; }, 20, 22);
        EXPECT_THROW(multi_future.get(), std::runtime_error);
    }
}

TEST(ThreadPoolTest, ParallelSum) {
    ThreadPool pool(4, false);
    const int kSize = 10000;
    std::vector<int> data(kSize);
    std::iota(data.begin(), data.end(), 1);

    std::atomic<int> sum {0};
    std::vector<std::future<void>> futures;

    // Divide work among threads
    const int chunk_size = kSize / 4;
    for (int i = 0; i < 4; ++i) {
        int start = i * chunk_size;
        int end = (i == 3) ? kSize : start + chunk_size;
        futures.push_back(pool.Submit([&data, &sum, start, end]() {
            int local_sum = 0;
            for (int j = start; j < end; ++j) {
                local_sum += data[j];
            }
            sum.fetch_add(local_sum);
        }));
    }

    // Wait for all
    for (auto& f : futures) {
        f.get();
    }

    pool.Stop();
    EXPECT_EQ(sum.load(), kSize * (kSize + 1) / 2);
}

TEST(ThreadPoolTest, NumThreads) {
    ThreadPool pool(8, false);
    EXPECT_EQ(pool.NumThreads(), 8);

    ThreadPool default_pool(0, false);
    EXPECT_GT(default_pool.NumThreads(), 0);
}

// Test with work-stealing enabled
TEST(ThreadPoolTest, WorkStealingBasic) {
    ThreadPool pool(4, true);

    auto future = pool.Submit([]() { return 42; });
    EXPECT_EQ(future.get(), 42);
}

TEST(ThreadPoolTest, WorkStealingMultipleSubmissions) {
    ThreadPool pool(4, true);
    std::vector<std::future<int>> futures;

    for (int i = 0; i < 100; ++i) {
        futures.push_back(pool.Submit([i]() { return i * i; }));
    }

    for (int i = 0; i < 100; ++i) {
        EXPECT_EQ(futures[i].get(), i * i);
    }
}

TEST(ThreadPoolTest, WorkStealingParallelSum) {
    ThreadPool pool(4, true);
    const int kSize = 10000;
    std::vector<int> data(kSize);
    std::iota(data.begin(), data.end(), 1);

    std::atomic<int> sum {0};
    std::vector<std::future<void>> futures;

    const int chunk_size = kSize / 4;
    for (int i = 0; i < 4; ++i) {
        int start = i * chunk_size;
        int end = (i == 3) ? kSize : start + chunk_size;
        futures.push_back(pool.Submit([&data, &sum, start, end]() {
            int local_sum = 0;
            for (int j = start; j < end; ++j) {
                local_sum += data[j];
            }
            sum.fetch_add(local_sum);
        }));
    }

    for (auto& f : futures) {
        f.get();
    }

    pool.Stop();
    EXPECT_EQ(sum.load(), kSize * (kSize + 1) / 2);
}

TEST(ThreadPoolTest, WorkStealingStop) {
    ThreadPool pool(4, true);
    std::atomic<int> counter {0};

    for (int i = 0; i < 100; ++i) {
        pool.Submit([&counter]() { counter.fetch_add(1); });
    }

    pool.Stop();
    EXPECT_EQ(counter.load(), 100);
}

TEST(ThreadPoolTest, ConcurrentStopWaitsForAcceptedTasks) {
    for (bool stealing : {false, true}) {
        ThreadPool pool(4, stealing);
        std::atomic<int> completed {0};
        for (int i = 0; i < 2000; ++i) {
            pool.Submit([&completed] { completed.fetch_add(1); });
        }
        std::thread first([&pool] { pool.Stop(); });
        std::thread second([&pool] { pool.Stop(); });
        first.join();
        second.join();
        EXPECT_EQ(completed.load(), 2000);
        EXPECT_THROW(pool.Submit([] { return 1; }).get(), std::runtime_error);
    }
}

TEST(ThreadPoolTest, SubmissionRacingWithStopResolvesEveryFuture) {
    for (auto mode : {ScheduleMode::kGlobalQueue, ScheduleMode::kMutexWorkStealing,
                      ScheduleMode::kLockFreeChaseLev}) {
        ThreadPool pool(2, mode);
        std::vector<std::future<int>> futures;
        std::promise<void> started;
        auto ready = started.get_future();
        std::thread producer([&] {
            for (int i = 0; i < 1000; ++i) {
                futures.push_back(pool.Submit([i] { return i; }));
                if (i == 15) {
                    started.set_value();
                }
            }
        });
        ready.wait();
        pool.Stop();
        producer.join();
        EXPECT_EQ(pool.QueueSize(), 0u);
        const auto st = pool.GetStats();
        EXPECT_EQ(st.total_tasks_submitted, st.total_tasks_completed);
        for (size_t i = 0; i < futures.size(); ++i) {
            EXPECT_EQ(futures[i].wait_for(std::chrono::seconds(0)), std::future_status::ready);
            try {
                EXPECT_EQ(futures[i].get(), static_cast<int>(i));
            } catch (const std::runtime_error&) {
                // Clean rejection during concurrent Stop().
            }
        }
    }
}

// Stress test
TEST(ThreadPoolTest, StressTest) {
    ThreadPool pool(4, false);
    const int kTasks = 10000;
    std::atomic<int> counter {0};

    std::vector<std::future<void>> futures;
    for (int i = 0; i < kTasks; ++i) {
        futures.push_back(pool.Submit([&counter]() {
            counter.fetch_add(1);
            std::this_thread::yield();
        }));
    }

    pool.Stop();

    // All tasks should complete
    EXPECT_EQ(counter.load(), kTasks);
}

TEST(ThreadPoolTest, WorkStealingStressTest) {
    ThreadPool pool(4, true);
    const int kTasks = 10000;
    std::atomic<int> counter {0};

    std::vector<std::future<void>> futures;
    for (int i = 0; i < kTasks; ++i) {
        futures.push_back(pool.Submit([&counter]() {
            counter.fetch_add(1);
            std::this_thread::yield();
        }));
    }

    pool.Stop();
    EXPECT_EQ(counter.load(), kTasks);
}

TEST(ThreadPoolTest, IdleAndPartialLoadWorkersParkWithoutSpinStorm) {
    for (auto mode : {ScheduleMode::kMutexWorkStealing, ScheduleMode::kLockFreeChaseLev}) {
        ThreadPool pool(4, mode);
        std::this_thread::sleep_for(std::chrono::milliseconds(30));
        const auto idle_before = pool.GetStats();
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
        const auto idle_after = pool.GetStats();
        EXPECT_EQ(idle_after.park_count, idle_before.park_count);
        EXPECT_EQ(idle_after.idle_spins, idle_before.idle_spins);
        EXPECT_EQ(idle_after.steal_attempts, idle_before.steal_attempts);

        const auto run_before = pool.GetStats();
        auto fut = pool.Submit([]() {
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
            return 7;
        });
        EXPECT_EQ(fut.get(), 7);
        const auto run_after = pool.GetStats();
        EXPECT_LT(run_after.steal_attempts - run_before.steal_attempts, 5000u);
        pool.Stop();
    }
}

TEST(ThreadPoolTest, WorkerInitiatedStopIsSafeAndIdempotent) {
    for (auto mode : {ScheduleMode::kGlobalQueue, ScheduleMode::kMutexWorkStealing,
                      ScheduleMode::kLockFreeChaseLev}) {
        {
            ThreadPool pool(1, mode);
            auto fut = pool.Submit([&pool]() {
                pool.Stop();
                return pool.IsStopped();
            });
            EXPECT_TRUE(fut.get());
            pool.Stop();
        }
        {
            ThreadPool pool(2, mode);
            std::atomic<int> arrived {0};
            std::atomic<bool> task0_done {false};
            auto f0 = pool.Submit([&]() {
                arrived.fetch_add(1, std::memory_order_acq_rel);
                while (arrived.load(std::memory_order_acquire) < 2) std::this_thread::yield();
                task0_done.store(true, std::memory_order_release);
            });
            auto f1 = pool.Submit([&]() {
                arrived.fetch_add(1, std::memory_order_acq_rel);
                while (!task0_done.load(std::memory_order_acquire)) std::this_thread::yield();
                pool.Stop();
            });
            f0.get();
            pool.Stop();
            f1.get();
        }
    }
}

TEST(ThreadPoolTest, RecursiveForkJoinWaitAvoidsDeadlock) {
    constexpr int kN = 8000;
    std::vector<int> data(kN);
    std::iota(data.begin(), data.end(), 1);
    const long long expected = static_cast<long long>(kN) * (kN + 1) / 2;

    for (auto mode : {ScheduleMode::kGlobalQueue, ScheduleMode::kMutexWorkStealing,
                      ScheduleMode::kLockFreeChaseLev}) {
        for (size_t threads : {size_t {1}, size_t {2}, size_t {4}}) {
            ThreadPool pool(threads, mode);
            std::function<long long(int, int)> parallel_sum = [&](int begin, int end) -> long long {
                int size = end - begin;
                if (size <= 250) {
                    return std::accumulate(data.begin() + begin, data.begin() + end, 0LL);
                }
                int mid = begin + size / 2;
                auto left = pool.Submit(parallel_sum, begin, mid);
                long long right = parallel_sum(mid, end);
                return pool.Wait(left) + right;
            };
            auto fut = pool.Submit(parallel_sum, 0, kN);
            EXPECT_EQ(pool.Wait(fut), expected);
            pool.Stop();
            const auto st = pool.GetStats();
            EXPECT_EQ(st.total_tasks_submitted, st.total_tasks_completed);
        }
    }
}

TEST(ThreadPoolTest, PostUncaughtExceptionDoesNotTerminateOrLeakPending) {
    for (auto mode : {ScheduleMode::kGlobalQueue, ScheduleMode::kMutexWorkStealing,
                      ScheduleMode::kLockFreeChaseLev}) {
        ThreadPool pool(2, mode);
        pool.Post([]() { throw std::runtime_error("uncaught_post_error"); });
        pool.Post([]() { throw 42; });
        std::atomic<bool> nested_posted {false};
        pool.Post([&]() {
            pool.Post([]() { throw std::runtime_error("nested_uncaught_post_error"); });
            nested_posted.store(true, std::memory_order_release);
        });
        while (!nested_posted.load(std::memory_order_acquire)) std::this_thread::yield();

        auto fut = pool.Submit([]() { return 100; });
        EXPECT_EQ(fut.get(), 100);
        pool.Stop();
        const auto st = pool.GetStats();
        EXPECT_EQ(st.total_tasks_submitted, st.total_tasks_completed);
    }
}

namespace {
template <typename Pool, typename F, typename Arg, typename = void>
struct CanSubmitArg : std::false_type {};

template <typename Pool, typename F, typename Arg>
struct CanSubmitArg<
        Pool, F, Arg,
        std::void_t<decltype(std::declval<Pool&>().Submit(std::declval<F>(), std::declval<Arg>()))>>
        : std::true_type {};
} // namespace

TEST(ThreadPoolTest, MultiArgSubmitSupportsMoveOnlyAndStdRefAndRejectsBareRef) {
    auto mutator = [](int& v) {
        v = 77;
        return v;
    };
    static_assert(!CanSubmitArg<ThreadPool, decltype(mutator), int&>::value,
                  "bare lvalue must not bind to T& via silent copy");
    static_assert(CanSubmitArg<ThreadPool, decltype(mutator), std::reference_wrapper<int>>::value,
                  "std::ref must bind to T&");

    for (auto mode : {ScheduleMode::kGlobalQueue, ScheduleMode::kMutexWorkStealing,
                      ScheduleMode::kLockFreeChaseLev}) {
        ThreadPool pool(2, mode);
        auto p1 = std::make_unique<int>(42);
        auto p2 = std::make_unique<int>(84);
        EXPECT_EQ(pool.Submit([](std::unique_ptr<int> p) { return *p; }, std::move(p1)).get(), 42);
        EXPECT_EQ(pool.Submit([](std::unique_ptr<int>&& p) { return *p; }, std::move(p2)).get(),
                  84);

        int value = 10;
        EXPECT_EQ(pool.Submit(mutator, std::ref(value)).get(), 77);
        EXPECT_EQ(value, 77);
        pool.Stop();
    }
}

TEST(ThreadPoolTest, GetStatsAndStealAttemptsInvariants) {
    for (auto mode : {ScheduleMode::kGlobalQueue, ScheduleMode::kMutexWorkStealing,
                      ScheduleMode::kLockFreeChaseLev}) {
        ThreadPool pool(4, mode);
        std::atomic<bool> done {false};
        std::thread producer([&]() {
            for (int i = 0; i < 2000; ++i) pool.Post([]() {});
            done.store(true, std::memory_order_release);
        });
        while (!done.load(std::memory_order_acquire)) {
            const auto st = pool.GetStats();
            EXPECT_LE(st.total_tasks_completed, st.total_tasks_submitted);
            EXPECT_LE(st.successful_steals, st.steal_attempts);
        }
        producer.join();
        pool.Stop();
    }

    ThreadPool pool(2, ScheduleMode::kLockFreeChaseLev);
    std::atomic<bool> busy {false};
    std::atomic<bool> release {false};
    std::atomic<int> completed {0};
    pool.Post([&]() {
        busy.store(true, std::memory_order_release);
        while (!release.load(std::memory_order_acquire)) std::this_thread::yield();
    });
    while (!busy.load(std::memory_order_acquire)) std::this_thread::yield();

    constexpr int kBatch = 300;
    for (int i = 0; i < kBatch; ++i) {
        pool.Post([&]() { completed.fetch_add(1, std::memory_order_release); });
    }
    while (completed.load(std::memory_order_acquire) < kBatch) std::this_thread::yield();
    release.store(true, std::memory_order_release);
    pool.Stop();

    const auto st = pool.GetStats();
    EXPECT_GT(st.successful_steals, 0u);
    EXPECT_GE(st.steal_attempts, 2u * st.successful_steals);
}

TEST(ThreadPoolTest, DefaultHardwareConcurrencyAllModes) {
    for (auto mode : {ScheduleMode::kGlobalQueue, ScheduleMode::kMutexWorkStealing,
                      ScheduleMode::kLockFreeChaseLev}) {
        ThreadPool pool(0, mode);
        EXPECT_GE(pool.NumThreads(), 1u);
        EXPECT_EQ(pool.Submit([]() { return 55; }).get(), 55);
        pool.Stop();
    }
}

} // namespace wstp
