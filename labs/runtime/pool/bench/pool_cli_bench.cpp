// Zero-dependency WSTP correctness test + multi-core scaling benchmark comparing:
//   1. GlobalQueue (single mutex FIFO)
//   2. MutexWorkStealing (per-worker mutex deques + thread_local push)
//   3. LockFreeChaseLev (per-worker lock-free Chase-Lev deque + sharded external inbox)
// Emits validated `bench-report-v1.1` JSON consumable by `labs/lab-viewer`.

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <future>
#include <iostream>
#include <memory>
#include <numeric>
#include <stdexcept>
#include <string>
#include <thread>
#include <type_traits>
#include <utility>
#include <vector>

#include "bench_report.hpp"
#include "wstp/cache_padding.h"
#include "wstp/lockfree_ws_deque.h"
#include "wstp/thread_pool.h"

namespace {

using Clock = std::chrono::steady_clock;

void burn_cpu(int iters) {
    volatile uint64_t x = 0x9e3779b97f4a7c15ULL;
    for (int i = 0; i < iters; ++i) {
        x = (x ^ (x >> 13)) * 0xbf58476d1ce4e5b9ULL;
    }
}

void fail_test(const char* msg) {
    std::cerr << "FAIL: " << msg << "\n";
    std::exit(1);
}

#define CHECK_TRUE(cond, msg) \
    do {                      \
        if (!(cond)) {        \
            fail_test(msg);   \
        }                     \
    } while (false)

// Bug 12: External-namespace macro verification (outside namespace wstp).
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

struct ExternalExactMultiple128 {
    char a[128];
    WSTP_CACHELINE_PADDING(sizeof(a));
    int b;
};

struct CopyMoveTracker {
    int value = 0;
    std::atomic<int>* copies = nullptr;
    std::atomic<int>* moves = nullptr;

    CopyMoveTracker(int v, std::atomic<int>* c, std::atomic<int>* m)
            : value(v), copies(c), moves(m) {}
    CopyMoveTracker(const CopyMoveTracker& o)
            : value(o.value), copies(o.copies), moves(o.moves) {
        if (copies) copies->fetch_add(1, std::memory_order_relaxed);
    }
    CopyMoveTracker(CopyMoveTracker&& o) noexcept
            : value(o.value), copies(o.copies), moves(o.moves) {
        if (moves) moves->fetch_add(1, std::memory_order_relaxed);
    }
};

template <typename Pool, typename F, typename Arg, typename = void>
struct CanSubmitWithArg : std::false_type {};

template <typename Pool, typename F, typename Arg>
struct CanSubmitWithArg<
        Pool, F, Arg,
        std::void_t<decltype(std::declval<Pool&>().Submit(std::declval<F>(), std::declval<Arg>()))>>
        : std::true_type {};

void test_cache_padding_macros() {
    static_assert(alignof(ExternalAligned) == wstp::kCacheLineSize,
                  "WSTP_CACHELINE_ALIGN must align to kCacheLineSize outside namespace wstp");
    static_assert(offsetof(ExternalMultiPadded, b) == wstp::kCacheLineSize,
                  "first WSTP_CACHELINE_PADDING(sizeof(int)) must place b at 64");
    static_assert(offsetof(ExternalMultiPadded, c) == 2 * wstp::kCacheLineSize,
                  "second WSTP_CACHELINE_PADDING(sizeof(int)) must place c at 128");
    static_assert(offsetof(ExternalExactMultiple64, b) == 64,
                  "WSTP_CACHELINE_PADDING(64) must not waste 64 bytes");
    static_assert(sizeof(ExternalExactMultiple64) == 68,
                  "ExternalExactMultiple64 size must be 68");
    static_assert(offsetof(ExternalExactMultiple128, b) == 128,
                  "WSTP_CACHELINE_PADDING(128) must not waste 64 bytes");
    static_assert(sizeof(ExternalExactMultiple128) == 132,
                  "ExternalExactMultiple128 size must be 132");
    ExternalAligned al {1};
    ExternalMultiPadded mp {};
    CHECK_TRUE(al.counter == 1 && mp.a == 0 && mp.b == 0 && mp.c == 0,
               "cache padding structs sanity");
}

void test_submit_post_stop_races() {
    // Covers Bug 1 (no orphaned tasks) and Bug 2 (never broken_promise on Stop race).
    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        for (int round = 0; round < 30; ++round) {
            wstp::ThreadPool pool(2, mode);
            constexpr int kProducers = 8;
            constexpr int kOps = 16;
            std::atomic<bool> go {false};
            std::vector<std::vector<std::future<int>>> futs(kProducers);
            std::vector<std::thread> producers;
            producers.reserve(kProducers);

            for (int p = 0; p < kProducers; ++p) {
                futs[static_cast<size_t>(p)].reserve(kOps * 2);
                producers.emplace_back([&, p]() {
                    while (!go.load(std::memory_order_acquire)) {
                        std::this_thread::yield();
                    }
                    for (int k = 0; k < kOps; ++k) {
                        int v = p * 100 + k;
                        futs[static_cast<size_t>(p)].push_back(pool.Submit([v]() { return v; }));
                        futs[static_cast<size_t>(p)].push_back(
                                pool.Submit([](int a, int b) { return a + b; }, v, 1));
                        pool.Post([]() {});
                    }
                });
            }

            go.store(true, std::memory_order_release);
            for (volatile int s = 0; s < (round % 16) * 20; ++s) {
            }
            pool.Stop();
            for (auto& t : producers) t.join();

            CHECK_TRUE(pool.IsStopped(), "Bug 1/2: pool must be stopped");
            CHECK_TRUE(pool.QueueSize() == 0, "Bug 1: QueueSize must be 0 after Stop()");
            const auto st = pool.GetStats();
            CHECK_TRUE(st.total_tasks_submitted == st.total_tasks_completed,
                       "Bug 1: submitted must equal completed after Stop()");

            for (int p = 0; p < kProducers; ++p) {
                auto& vec = futs[static_cast<size_t>(p)];
                for (size_t i = 0; i < vec.size(); ++i) {
                    CHECK_TRUE(vec[i].wait_for(std::chrono::seconds(0)) ==
                                       std::future_status::ready,
                               "Bug 1: future hung after Stop()");
                    const int base = p * 100 + static_cast<int>(i / 2);
                    const int expected = (i % 2 == 0) ? base : (base + 1);
                    try {
                        CHECK_TRUE(vec[i].get() == expected, "Bug 1/2: wrong future result");
                    } catch (const std::runtime_error&) {
                        // Expected rejection on Stop().
                    } catch (const std::future_error&) {
                        fail_test("Bug 2: future threw std::future_error (broken_promise)");
                    }
                }
            }
        }
    }
}

void test_idle_and_partial_load_parking() {
    // Covers Bug 3 (no spin storm during partial load / Stop drain) and Bug 13 (no idle wakeup storm).
    for (auto mode : {wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        {
            wstp::ThreadPool pool(4, mode);
            std::this_thread::sleep_for(std::chrono::milliseconds(30));
            const auto s0 = pool.GetStats();
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
            const auto s1 = pool.GetStats();
            pool.Stop();
            CHECK_TRUE(s1.park_count == s0.park_count, "Bug 13: idle pool must not repark");
            CHECK_TRUE(s1.idle_spins == s0.idle_spins, "Bug 13: idle pool must not spin");
            CHECK_TRUE(s1.steal_attempts == s0.steal_attempts,
                       "Bug 13: idle pool must not churn steal_attempts");
        }
        {
            wstp::ThreadPool pool(4, mode);
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
            const auto s0 = pool.GetStats();
            auto fut = pool.Submit([]() {
                std::this_thread::sleep_for(std::chrono::milliseconds(60));
                return 7;
            });
            CHECK_TRUE(fut.get() == 7, "Bug 3: partial-load task result");
            const auto s1 = pool.GetStats();
            pool.Stop();
            // Without spin storm, steal_attempts during a single 60ms task is tiny (typically < 200).
            CHECK_TRUE(s1.steal_attempts - s0.steal_attempts < 5000,
                       "Bug 3: partial-load idle workers must not enter steal spin storm");
        }
    }
}

void test_worker_initiated_stop() {
    // Covers Bug 5: worker-initiated Stop() must neither throw EDEADLK, deadlock, nor abort.
    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        // Single-worker Submit calling Stop()
        {
            wstp::ThreadPool pool(1, mode);
            auto fut = pool.Submit([&pool]() {
                pool.Stop();
                return pool.IsStopped();
            });
            CHECK_TRUE(fut.get(), "Bug 5: worker Stop() must mark pool stopped without throwing");
            pool.Stop();
        }
        // Two-worker cross-worker Stop() + concurrent external Stop()
        {
            wstp::ThreadPool pool(2, mode);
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
        // Post calling Stop()
        {
            wstp::ThreadPool pool(2, mode);
            std::atomic<bool> called {false};
            pool.Post([&]() {
                pool.Stop();
                called.store(true, std::memory_order_release);
            });
            while (!called.load(std::memory_order_acquire)) std::this_thread::yield();
            pool.Stop();
        }
    }
}

void test_recursive_fork_join_wait() {
    // Covers Bug 6: recursive Submit + pool.Wait() completes without starvation deadlock even on N=1.
    constexpr int kN = 16000;
    std::vector<int> data(kN);
    std::iota(data.begin(), data.end(), 1);
    const long long expected = static_cast<long long>(kN) * (kN + 1) / 2;

    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        for (size_t threads : {size_t {1}, size_t {2}, size_t {4}}) {
            wstp::ThreadPool pool(threads, mode);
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
            CHECK_TRUE(pool.Wait(fut) == expected, "Bug 6: recursive fork-join parallel_sum");
            pool.Stop();
            const auto st = pool.GetStats();
            CHECK_TRUE(st.total_tasks_submitted == st.total_tasks_completed,
                       "Bug 6: submitted == completed after recursive fork-join");
        }
    }
}

void test_post_uncaught_exceptions() {
    // Covers Bug 7: uncaught exceptions in Post() must not terminate or leak pending_tasks_.
    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        wstp::ThreadPool pool(2, mode);
        pool.Post([]() { throw std::runtime_error("post_runtime_error"); });
        pool.Post([]() { throw 12345; });
        // Also force recursive Post throwing on Chase-Lev local lf_deque and peer steal.
        std::atomic<bool> done {false};
        pool.Post([&]() {
            pool.Post([]() { throw std::runtime_error("nested_post_error"); });
            done.store(true, std::memory_order_release);
        });
        while (!done.load(std::memory_order_acquire)) std::this_thread::yield();
        auto follow_up = pool.Submit([]() { return 99; });
        CHECK_TRUE(follow_up.get() == 99, "Bug 7: pool must remain healthy after Post throws");
        pool.Stop();
        const auto st = pool.GetStats();
        CHECK_TRUE(st.total_tasks_submitted == st.total_tasks_completed,
                   "Bug 7: throwing Post tasks must still account completion");
    }
}

void test_multi_arg_submit_forwarding() {
    // Covers Bug 9: move-only args, zero extra copies, std::ref, and compile-time bare T& rejection.
    auto bare_ref_fn = [](int& v) {
        v = 42;
        return v;
    };
    static_assert(!CanSubmitWithArg<wstp::ThreadPool, decltype(bare_ref_fn), int&>::value,
                  "Bug 9: bare lvalue must not bind to T& via silent copy");
    static_assert(
            CanSubmitWithArg<wstp::ThreadPool, decltype(bare_ref_fn),
                             std::reference_wrapper<int>>::value,
            "Bug 9: std::ref must bind to T&");

    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        wstp::ThreadPool pool(2, mode);

        // Move-only by value & by rvalue reference.
        auto p1 = std::make_unique<int>(42);
        auto f1 = pool.Submit([](std::unique_ptr<int> p) { return *p; }, std::move(p1));
        auto p2 = std::make_unique<int>(84);
        auto f2 = pool.Submit([](std::unique_ptr<int>&& p) { return *p; }, std::move(p2));
        CHECK_TRUE(f1.get() == 42 && f2.get() == 84, "Bug 9: move-only Submit arguments");

        // Explicit std::ref mutates caller variable (typed and generic lambda).
        int x = 10;
        pool.Submit(bare_ref_fn, std::ref(x)).get();
        CHECK_TRUE(x == 42, "Bug 9: std::ref mutation");
        pool.Submit([](auto& v) { v += 8; }, std::ref(x)).get();
        CHECK_TRUE(x == 50, "Bug 9: generic lambda std::ref mutation");

        // Moved movable-and-copyable arg incurs zero copies.
        std::atomic<int> copies {0};
        std::atomic<int> moves {0};
        CopyMoveTracker tracker(7, &copies, &moves);
        int rv = pool.Submit([](CopyMoveTracker t) { return t.value; }, std::move(tracker)).get();
        CHECK_TRUE(rv == 7 && copies.load() == 0, "Bug 9: moved rvalue must incur 0 copies");

        pool.Stop();
    }
}

void test_snapshot_and_steal_accounting() {
    // Covers Bug 10: LockFreeWSDeque::Size() bound, GetStats() ordering, Chase-Lev steal_attempts.
    // 1. LockFreeWSDeque::Size() concurrent bound
    {
        constexpr size_t kCap = 4;
        wstp::LockFreeWSDeque deque(kCap);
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
        for (auto& t : readers) t.join();
        CHECK_TRUE(!overflowed.load(), "Bug 10: LockFreeWSDeque::Size() exceeded capacity");
    }

    // 2. GetStats() completed <= submitted and successful_steals <= steal_attempts
    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        wstp::ThreadPool pool(4, mode);
        std::atomic<bool> stop {false};
        std::thread prod([&]() {
            for (int i = 0; i < 4000; ++i) pool.Post([]() {});
            stop.store(true, std::memory_order_release);
        });
        while (!stop.load(std::memory_order_acquire)) {
            const auto st = pool.GetStats();
            CHECK_TRUE(st.total_tasks_completed <= st.total_tasks_submitted,
                       "Bug 10: GetStats() observed completed > submitted");
            CHECK_TRUE(st.successful_steals <= st.steal_attempts,
                       "Bug 10: GetStats() observed successful_steals > steal_attempts");
        }
        prod.join();
        pool.Stop();
    }

    // 3. WorkerLoopChaseLev steal_attempts accounts for both lf_deque and inbox StealTop calls.
    {
        wstp::ThreadPool pool(2, wstp::ScheduleMode::kLockFreeChaseLev);
        std::atomic<bool> busy {false};
        std::atomic<bool> release {false};
        std::atomic<int> done {0};
        pool.Post([&]() {
            busy.store(true, std::memory_order_release);
            while (!release.load(std::memory_order_acquire)) std::this_thread::yield();
        });
        while (!busy.load(std::memory_order_acquire)) std::this_thread::yield();

        constexpr int kBatch = 400;
        for (int i = 0; i < kBatch; ++i) {
            pool.Post([&]() { done.fetch_add(1, std::memory_order_release); });
        }
        while (done.load(std::memory_order_acquire) < kBatch) std::this_thread::yield();
        release.store(true, std::memory_order_release);
        pool.Stop();

        const auto st = pool.GetStats();
        CHECK_TRUE(st.successful_steals > 0, "Bug 10: expected peer inbox steals");
        CHECK_TRUE(st.steal_attempts >= 2 * st.successful_steals,
                   "Bug 10: Chase-Lev inbox fallback must count both StealTop() attempts");
    }
}

void test_default_hw_concurrency_and_deque_growth() {
    // Covers Bug 11 (hardware_concurrency single query) and Bug 8 (LockFreeWSDeque growth cleanup).
    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        wstp::ThreadPool pool(0, mode);
        CHECK_TRUE(pool.NumThreads() >= 1, "Bug 11: default pool must have >= 1 worker");
        auto fut = pool.Submit([]() { return 123; });
        CHECK_TRUE(fut.get() == 123, "Bug 11: default pool task execution");
        pool.Stop();
    }

    std::atomic<int> alive {0};
    {
        wstp::LockFreeWSDeque deque(4);
        for (int i = 0; i < 512; ++i) {
            auto guard = std::shared_ptr<int>(new int(i), [&alive](int* p) {
                alive.fetch_sub(1, std::memory_order_relaxed);
                delete p;
            });
            alive.fetch_add(1, std::memory_order_relaxed);
            deque.PushBottom([guard = std::move(guard)]() { (void)guard; });
        }
        CHECK_TRUE(deque.Size() == 512, "Bug 8: LockFreeWSDeque growth size");
    }
    CHECK_TRUE(alive.load() == 0, "Bug 8: all captured tasks destroyed cleanly");
}

void run_correctness_suite() {
    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        constexpr int kTasks = 4000;
        std::atomic<int> counter {0};
        {
            wstp::ThreadPool pool(4, mode);
            std::vector<std::future<int>> futs;
            futs.reserve(200);
            for (int i = 0; i < 200; ++i) {
                futs.push_back(pool.Submit([i]() { return i * 2; }));
            }
            for (int i = 0; i < 200; ++i) {
                if (futs[static_cast<size_t>(i)].get() != i * 2) {
                    std::cerr << "FAIL: future mismatch\n";
                    std::exit(1);
                }
            }

            // Recursive fork-join fan-out tests internal worker PushBottom + peer StealTop.
            constexpr int kRoots = 16;
            constexpr int kChildrenPerRoot = kTasks / kRoots;
            for (int r = 0; r < kRoots; ++r) {
                pool.Post([&pool, &counter]() {
                    for (int c = 0; c < kChildrenPerRoot; ++c) {
                        pool.Post([&counter]() {
                            burn_cpu(20);
                            counter.fetch_add(1, std::memory_order_relaxed);
                        });
                    }
                });
            }
            while (counter.load(std::memory_order_acquire) < kTasks) {
                std::this_thread::yield();
            }
            pool.Stop();
            const auto st = pool.GetStats();
            if (st.total_tasks_completed != static_cast<size_t>(200 + kRoots + kTasks)) {
                std::cerr << "FAIL: stats completed mismatch: " << st.total_tasks_completed << "\n";
                std::exit(2);
            }
        }
    }

    test_cache_padding_macros();
    test_submit_post_stop_races();
    test_idle_and_partial_load_parking();
    test_worker_initiated_stop();
    test_recursive_fork_join_wait();
    test_post_uncaught_exceptions();
    test_multi_arg_submit_forwarding();
    test_snapshot_and_steal_accounting();
    test_default_hw_concurrency_and_deque_growth();

    std::puts(
            "PASS: WSTP correctness + 13-bug regression suite "
            "(GlobalQueue / MutexWS / LockFreeChaseLev)");
}

struct BenchRow {
    std::string mode_name;
    size_t threads = 0;
    double median_ms = 0.0;
    double ns_per_task = 0.0;
    double kops_s = 0.0;
    size_t local_pops = 0;
    size_t steal_attempts = 0;
    size_t successful_steals = 0;
    size_t failed_cas = 0;
    double steal_success_pct = 0.0;
};

BenchRow bench_fork_join(wstp::ScheduleMode mode, const std::string& mode_name, size_t threads,
                         int roots, int children_per_root, int work_iters, int repeats) {
    const int total_leaf_tasks = roots * children_per_root;
    std::vector<double> ms_samples;
    ms_samples.reserve(static_cast<size_t>(repeats));

    // Steady-state pool constructed OUTSIDE the timed loop!
    wstp::ThreadPool pool(threads, mode);
    auto run_once = [&]() {
        std::atomic<int> remaining {total_leaf_tasks};
        std::mutex done_mu;
        std::condition_variable done_cv;
        for (int r = 0; r < roots; ++r) {
            pool.Post([&pool, &remaining, &done_mu, &done_cv, children_per_root, work_iters]() {
                for (int c = 0; c < children_per_root; ++c) {
                    pool.Post([&remaining, &done_mu, &done_cv, work_iters]() {
                        burn_cpu(work_iters);
                        if (remaining.fetch_sub(1, std::memory_order_acq_rel) == 1) {
                            std::lock_guard lock(done_mu);
                            done_cv.notify_one();
                        }
                    });
                }
            });
        }
        std::unique_lock lock(done_mu);
        done_cv.wait(lock, [&]() { return remaining.load(std::memory_order_acquire) == 0; });
    };

    run_once(); // warmup
    const auto stats_before = pool.GetStats();
    for (int i = 0; i < repeats; ++i) {
        const auto t0 = Clock::now();
        run_once();
        const auto t1 = Clock::now();
        ms_samples.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count());
    }
    const auto stats_after = pool.GetStats();
    pool.Stop();

    std::sort(ms_samples.begin(), ms_samples.end());
    BenchRow row;
    row.mode_name = mode_name;
    row.threads = threads;
    row.median_ms = ms_samples[ms_samples.size() / 2];
    const double total_tasks_per_run = static_cast<double>(roots + total_leaf_tasks);
    row.ns_per_task = (row.median_ms * 1e6) / total_tasks_per_run;
    row.kops_s = row.median_ms > 0.0 ? total_tasks_per_run / row.median_ms : 0.0;
    row.local_pops = stats_after.local_pops - stats_before.local_pops;
    row.steal_attempts = stats_after.steal_attempts - stats_before.steal_attempts;
    row.successful_steals = stats_after.successful_steals - stats_before.successful_steals;
    row.failed_cas = stats_after.failed_cas - stats_before.failed_cas;
    row.steal_success_pct = row.steal_attempts > 0
                                    ? (100.0 * static_cast<double>(row.successful_steals) /
                                       static_cast<double>(row.steal_attempts))
                                    : 0.0;
    return row;
}

} // namespace

int main(int argc, char** argv) {
    bool test_only = false;
    std::string json_out;
    std::string git_sha = "unknown";
    std::string cpu_model = "x86_64";
    std::string os_label = "Linux";
    std::string host_fp;

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--test-only")
            test_only = true;
        else if (arg == "--json" && i + 1 < argc)
            json_out = argv[++i];
        else if (arg == "--git-sha" && i + 1 < argc)
            git_sha = argv[++i];
        else if (arg == "--cpu" && i + 1 < argc)
            cpu_model = argv[++i];
        else if (arg == "--os" && i + 1 < argc)
            os_label = argv[++i];
        else if (arg == "--host-fp" && i + 1 < argc)
            host_fp = argv[++i];
    }

    run_correctness_suite();
    if (test_only) return 0;

    const std::vector<size_t> thread_counts = {1, 2, 4, 8, 16};
    const std::vector<std::pair<wstp::ScheduleMode, std::string>> modes = {
            {wstp::ScheduleMode::kGlobalQueue, "global_queue"},
            {wstp::ScheduleMode::kMutexWorkStealing, "mutex_ws"},
            {wstp::ScheduleMode::kLockFreeChaseLev, "chase_lev_lf"},
    };

    // Unbalanced fork-join: 8 roots each spawning 4000 fine-grained tasks (32,008 tasks/round).
    constexpr int kRoots = 8;
    constexpr int kChildren = 4000;
    constexpr int kWorkIters = 40;
    constexpr int kRepeats = 5;

    std::vector<BenchRow> rows;
    std::printf("WSTP Fork-Join Scaling (roots=%d, children=%d, work=%d, repeats=%d)\n", kRoots,
                kChildren, kWorkIters, kRepeats);
    for (size_t t : thread_counts) {
        for (const auto& [mode, name] : modes) {
            auto r = bench_fork_join(mode, name, t, kRoots, kChildren, kWorkIters, kRepeats);
            std::printf(
                    "threads=%2zu  %-14s  med=%6.2fms  ns/task=%7.1f  kops/s=%8.1f  "
                    "local=%6zu  steals=%5zu/%6zu  cas_fail=%zu\n",
                    r.threads, r.mode_name.c_str(), r.median_ms, r.ns_per_task, r.kops_s,
                    r.local_pops, r.successful_steals, r.steal_attempts, r.failed_cas);
            rows.push_back(std::move(r));
        }
    }

    if (!json_out.empty()) {
        xlab::bench::Report rep(
                "runtime", "WSTP ThreadPool Fork-Join Scaling (Global vs MutexWS vs Chase-Lev)",
                20261219, "1.1");
        rep.set_env(os_label, cpu_model, git_sha);
        if (!host_fp.empty()) rep.add_env("host_fingerprint", host_fp);
        rep.set_suite("pool-scaling");
        rep.add_summary("roots", kRoots);
        rep.add_summary("children_per_root", kChildren);
        rep.add_summary("repeats", kRepeats);
        rep.add_note(
                "Steady-state pools outside timed loop; internal worker submission hits "
                "thread_local deque.");
        rep.add_metric_spec("ns_per_task", {"lower_is_better", "ns", 5.0, 15.0});
        rep.add_metric_spec("kops_s", {"higher_is_better", "kops/s", 5.0, 15.0});

        for (size_t t : thread_counts) {
            auto& sec = rep.add_section("Fork-Join Scaling (threads=" + std::to_string(t) + ")");
            for (const auto& r : rows) {
                if (r.threads != t) continue;
                sec.add_row(r.mode_name)
                        .set("median_ms", std::round(r.median_ms * 100.0) / 100.0)
                        .set("ns_per_task", std::round(r.ns_per_task * 10.0) / 10.0)
                        .set("kops_s", std::round(r.kops_s * 10.0) / 10.0)
                        .set("local_pops", static_cast<int64_t>(r.local_pops))
                        .set("successful_steals", static_cast<int64_t>(r.successful_steals))
                        .set("steal_attempts", static_cast<int64_t>(r.steal_attempts))
                        .set("failed_cas", static_cast<int64_t>(r.failed_cas));
            }
        }
        rep.write_atomic(json_out);
        std::printf("BENCH_REPORT=%s\n", json_out.c_str());
    }
    return 0;
}
