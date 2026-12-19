#include "utils/singleflight.h"

#include <gtest/gtest.h>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace {

using cclab::ReentrantKeyError;
using cclab::SingleFlight;
using cclab::WaitTimeoutError;

TEST(SingleFlightTest, CoalescesConcurrentRequestsAndClearsCache) {
    SingleFlight<std::string, std::string> sf;
    std::atomic<int> calls {0};

    std::mutex gate_mu;
    std::condition_variable gate_cv;
    bool open = false;

    auto compute = [&]() -> std::string {
        int id = calls.fetch_add(1, std::memory_order_relaxed) + 1;
        std::unique_lock<std::mutex> lk(gate_mu);
        gate_cv.wait(lk, [&] { return open; });
        return "value-" + std::to_string(id);
    };

    constexpr int kThreads = 12;
    std::vector<std::string> results(kThreads);
    std::vector<std::thread> threads;
    threads.reserve(kThreads);
    for (int i = 0; i < kThreads; ++i) {
        threads.emplace_back([&, i] { results[i] = sf.Do("k1", compute); });
    }

    std::this_thread::sleep_for(std::chrono::milliseconds(20));
    {
        std::lock_guard<std::mutex> lk(gate_mu);
        open = true;
    }
    gate_cv.notify_all();
    for (auto& t : threads) {
        t.join();
    }

    EXPECT_EQ(calls.load(), 1);
    for (const auto& r : results) {
        EXPECT_EQ(r, "value-1");
    }

    // No cache retained after completion.
    EXPECT_EQ(sf.Do("k1", compute), "value-2");
    EXPECT_EQ(calls.load(), 2);
}

TEST(SingleFlightTest, PropagatesExceptionAndCleansUp) {
    SingleFlight<std::string, int> sf;
    std::atomic<int> calls {0};

    std::mutex gate_mu;
    std::condition_variable gate_cv;
    bool open = false;

    auto flaky = [&]() -> int {
        int id = calls.fetch_add(1, std::memory_order_relaxed) + 1;
        std::unique_lock<std::mutex> lk(gate_mu);
        gate_cv.wait(lk, [&] { return open; });
        if (id == 1) {
            throw std::runtime_error("boom");
        }
        return 42;
    };

    constexpr int kThreads = 4;
    std::atomic<int> errors {0};
    std::vector<std::thread> threads;
    threads.reserve(kThreads);
    for (int i = 0; i < kThreads; ++i) {
        threads.emplace_back([&] {
            try {
                sf.Do("k1", flaky);
            } catch (const std::runtime_error& e) {
                if (std::string(e.what()) == "boom") {
                    errors.fetch_add(1, std::memory_order_relaxed);
                }
            }
        });
    }

    std::this_thread::sleep_for(std::chrono::milliseconds(20));
    {
        std::lock_guard<std::mutex> lk(gate_mu);
        open = true;
    }
    gate_cv.notify_all();
    for (auto& t : threads) {
        t.join();
    }

    EXPECT_EQ(calls.load(), 1);
    EXPECT_EQ(errors.load(), kThreads);

    // Subsequent call succeeds.
    EXPECT_EQ(sf.Do("k1", flaky), 42);
    EXPECT_EQ(calls.load(), 2);
}

TEST(SingleFlightTest, WaiterTimeoutDoesNotAffectLeader) {
    SingleFlight<std::string, std::string> sf;
    std::mutex gate_mu;
    std::condition_variable gate_cv;
    bool open = false;

    auto slow = [&]() -> std::string {
        std::unique_lock<std::mutex> lk(gate_mu);
        gate_cv.wait(lk, [&] { return open; });
        return "done";
    };

    std::string leader_result;
    std::thread leader([&] { leader_result = sf.Do("k1", slow); });

    std::this_thread::sleep_for(std::chrono::milliseconds(15));
    EXPECT_THROW(sf.Do("k1", slow, std::chrono::milliseconds(10)), WaitTimeoutError);

    {
        std::lock_guard<std::mutex> lk(gate_mu);
        open = true;
    }
    gate_cv.notify_all();
    leader.join();
    EXPECT_EQ(leader_result, "done");
}

TEST(SingleFlightTest, DetectsRecursiveSelfRequest) {
    SingleFlight<std::string, int> sf;
    std::function<int()> recursive = [&]() -> int { return sf.Do("self", recursive); };

    EXPECT_THROW(sf.Do("self", recursive), ReentrantKeyError);
}

} // namespace
