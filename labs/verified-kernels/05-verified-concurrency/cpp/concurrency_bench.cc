// Phase 2/3 C++20 counterpart for Lock-Free Concurrency:
// 1. Chase-Lev Work-Stealing Deque (1 owner + 3 thieves, Exactly-Once ownership check)
// 2. Perfbook 05_lim_atomic Packed Atomic Exact Limit Counter (4 threads, exact budget conservation)

#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <optional>
#include <thread>
#include <vector>

namespace {

inline void Check(bool cond, const char* msg) {
    if (!cond) {
        std::fprintf(stderr, "CHECK failed: %s\n", msg);
        std::abort();
    }
}

constexpr size_t kDequeCap = 4096;
constexpr size_t kDequeMask = kDequeCap - 1;

class ChaseLevDeque {
public:
    ChaseLevDeque() : buffer_(kDequeCap) {
        for (auto& slot : buffer_) {
            slot.store(0, std::memory_order_relaxed);
        }
    }

    bool Push(uint64_t task) {
        const ptrdiff_t b = bottom_.load(std::memory_order_relaxed);
        const ptrdiff_t t = top_.load(std::memory_order_acquire);
        if (static_cast<size_t>(b - t) >= kDequeCap) {
            return false;
        }
        buffer_[static_cast<size_t>(b) & kDequeMask].store(task, std::memory_order_relaxed);
        std::atomic_thread_fence(std::memory_order_release);
        bottom_.store(b + 1, std::memory_order_relaxed);
        return true;
    }

    std::optional<uint64_t> Pop() {
        const ptrdiff_t b = bottom_.load(std::memory_order_relaxed) - 1;
        bottom_.store(b, std::memory_order_relaxed);
        std::atomic_thread_fence(std::memory_order_seq_cst);
        ptrdiff_t t = top_.load(std::memory_order_relaxed);
        if (t <= b) {
            const uint64_t task =
                buffer_[static_cast<size_t>(b) & kDequeMask].load(std::memory_order_relaxed);
            if (t == b) {
                const bool won = top_.compare_exchange_strong(t, t + 1, std::memory_order_seq_cst,
                                                              std::memory_order_relaxed);
                bottom_.store(b + 1, std::memory_order_relaxed);
                if (won) {
                    return task;
                }
                return std::nullopt;
            }
            return task;
        }
        bottom_.store(b + 1, std::memory_order_relaxed);
        return std::nullopt;
    }

    std::optional<uint64_t> Steal() {
        ptrdiff_t t = top_.load(std::memory_order_acquire);
        std::atomic_thread_fence(std::memory_order_seq_cst);
        const ptrdiff_t b = bottom_.load(std::memory_order_acquire);
        if (t < b) {
            const uint64_t task =
                buffer_[static_cast<size_t>(t) & kDequeMask].load(std::memory_order_relaxed);
            if (top_.compare_exchange_strong(t, t + 1, std::memory_order_seq_cst,
                                             std::memory_order_relaxed)) {
                return task;
            }
        }
        return std::nullopt;
    }

private:
    alignas(64) std::atomic<ptrdiff_t> top_{0};
    alignas(64) std::atomic<ptrdiff_t> bottom_{0};
    std::vector<std::atomic<uint64_t>> buffer_;
};

constexpr uint64_t kMaxLocalPacked = 0x7FFFFFFFULL;

inline uint64_t PackCm(uint32_t c, uint32_t cmax) {
    return (static_cast<uint64_t>(cmax) << 32) | static_cast<uint64_t>(c);
}

inline void UnpackCm(uint64_t v, uint32_t& c, uint32_t& cmax) {
    c = static_cast<uint32_t>(v & 0xFFFFFFFFULL);
    cmax = static_cast<uint32_t>(v >> 32);
}

struct alignas(64) LimitSlot {
    std::atomic<uint64_t> cm{0};
};

class AtomicLimitCounter {
public:
    AtomicLimitCounter(size_t num_threads, uint64_t limit, uint64_t batch_max)
        : slots_(num_threads),
          global_max_(limit),
          batch_max_(batch_max > kMaxLocalPacked ? kMaxLocalPacked : batch_max) {}

    bool Add(size_t tid, uint64_t delta) {
        if (delta <= kMaxLocalPacked) {
            uint64_t old = slots_[tid].cm.load(std::memory_order_relaxed);
            for (;;) {
                uint32_t c = 0;
                uint32_t cmax = 0;
                UnpackCm(old, c, cmax);
                if (static_cast<uint64_t>(cmax - c) < delta) {
                    break;
                }
                const uint64_t next = PackCm(c + static_cast<uint32_t>(delta), cmax);
                if (slots_[tid].cm.compare_exchange_weak(old, next, std::memory_order_relaxed,
                                                         std::memory_order_relaxed)) {
                    return true;
                }
            }
        }
        std::lock_guard<std::mutex> lock(mu_);
        GlobalizeLocked(tid);
        if (global_max_ - global_count_ - global_reserve_ < delta) {
            FlushAllLocked();
            if (global_max_ - global_count_ - global_reserve_ < delta) {
                return false;
            }
        }
        global_count_ += delta;
        BalanceLocked(tid);
        return true;
    }

    bool Sub(size_t tid, uint64_t delta) {
        if (delta <= kMaxLocalPacked) {
            uint64_t old = slots_[tid].cm.load(std::memory_order_relaxed);
            for (;;) {
                uint32_t c = 0;
                uint32_t cmax = 0;
                UnpackCm(old, c, cmax);
                if (static_cast<uint64_t>(c) < delta) {
                    break;
                }
                const uint64_t next = PackCm(c - static_cast<uint32_t>(delta), cmax);
                if (slots_[tid].cm.compare_exchange_weak(old, next, std::memory_order_relaxed,
                                                         std::memory_order_relaxed)) {
                    return true;
                }
            }
        }
        std::lock_guard<std::mutex> lock(mu_);
        GlobalizeLocked(tid);
        if (global_count_ < delta) {
            FlushAllLocked();
            if (global_count_ < delta) {
                return false;
            }
        }
        global_count_ -= delta;
        BalanceLocked(tid);
        return true;
    }

    uint64_t ExactRead() {
        std::lock_guard<std::mutex> lock(mu_);
        FlushAllLocked();
        return global_count_;
    }

private:
    void GlobalizeLocked(size_t tid) {
        const uint64_t old = slots_[tid].cm.exchange(0, std::memory_order_acq_rel);
        uint32_t c = 0;
        uint32_t cmax = 0;
        UnpackCm(old, c, cmax);
        global_count_ += c;
        global_reserve_ -= cmax;
    }

    void FlushAllLocked() {
        for (auto& slot : slots_) {
            const uint64_t old = slot.cm.exchange(0, std::memory_order_acq_rel);
            if (old != 0) {
                uint32_t c = 0;
                uint32_t cmax = 0;
                UnpackCm(old, c, cmax);
                global_count_ += c;
                global_reserve_ -= cmax;
            }
        }
    }

    void BalanceLocked(size_t tid) {
        const uint64_t avail = global_max_ - global_count_ - global_reserve_;
        uint64_t new_max = avail / 2;
        if (new_max > batch_max_) {
            new_max = batch_max_;
        }
        if (new_max > kMaxLocalPacked) {
            new_max = kMaxLocalPacked;
        }
        global_reserve_ += new_max;
        uint64_t move_cnt = new_max / 2;
        if (move_cnt > global_count_) {
            move_cnt = global_count_;
        }
        global_count_ -= move_cnt;
        slots_[tid].cm.store(PackCm(static_cast<uint32_t>(move_cnt), static_cast<uint32_t>(new_max)),
                             std::memory_order_release);
    }

    std::vector<LimitSlot> slots_;
    std::mutex mu_;
    uint64_t global_count_ = 0;
    uint64_t global_reserve_ = 0;
    uint64_t global_max_ = 0;
    uint64_t batch_max_ = 0;
};

struct DequeSummary {
    uint64_t sum = 0;
    uint64_t owner_pop = 0;
    uint64_t stolen = 0;
};

DequeSummary RunDequeWorkload(size_t num_tasks) {
    ChaseLevDeque deque;
    std::vector<std::atomic<uint64_t>> seen(num_tasks + 1);
    for (auto& s : seen) {
        s.store(0, std::memory_order_relaxed);
    }
    std::atomic<bool> done{false};
    std::atomic<uint64_t> total_sum{0};
    std::atomic<uint64_t> owner_popped{0};
    std::atomic<uint64_t> stolen_total{0};

    std::vector<std::thread> thieves;
    thieves.reserve(3);
    for (int t = 0; t < 3; ++t) {
        thieves.emplace_back([&]() {
            uint64_t local_sum = 0;
            uint64_t local_cnt = 0;
            for (;;) {
                if (auto id = deque.Steal(); id.has_value()) {
                    seen[*id].fetch_add(1, std::memory_order_relaxed);
                    local_sum += *id;
                    ++local_cnt;
                } else if (done.load(std::memory_order_acquire)) {
                    if (auto id = deque.Steal(); id.has_value()) {
                        seen[*id].fetch_add(1, std::memory_order_relaxed);
                        local_sum += *id;
                        ++local_cnt;
                    } else {
                        break;
                    }
                } else {
                    std::this_thread::yield();
                }
            }
            total_sum.fetch_add(local_sum, std::memory_order_relaxed);
            stolen_total.fetch_add(local_cnt, std::memory_order_relaxed);
        });
    }

    uint64_t local_sum = 0;
    uint64_t local_cnt = 0;
    size_t next_id = 1;
    while (next_id <= num_tasks) {
        const size_t burst_end = (next_id + 16 <= num_tasks + 1) ? next_id + 16 : num_tasks + 1;
        while (next_id < burst_end) {
            if (deque.Push(static_cast<uint64_t>(next_id))) {
                ++next_id;
            } else if (auto id = deque.Pop(); id.has_value()) {
                seen[*id].fetch_add(1, std::memory_order_relaxed);
                local_sum += *id;
                ++local_cnt;
            }
        }
        for (int p = 0; p < 4; ++p) {
            if (auto id = deque.Pop(); id.has_value()) {
                seen[*id].fetch_add(1, std::memory_order_relaxed);
                local_sum += *id;
                ++local_cnt;
            } else {
                break;
            }
        }
    }
    while (auto id = deque.Pop()) {
        seen[*id].fetch_add(1, std::memory_order_relaxed);
        local_sum += *id;
        ++local_cnt;
    }
    done.store(true, std::memory_order_release);
    total_sum.fetch_add(local_sum, std::memory_order_relaxed);
    owner_popped.fetch_add(local_cnt, std::memory_order_relaxed);

    for (auto& th : thieves) {
        th.join();
    }

    const uint64_t expected_sum =
        static_cast<uint64_t>(num_tasks) * (static_cast<uint64_t>(num_tasks) + 1ULL) / 2ULL;
    const uint64_t got_sum = total_sum.load(std::memory_order_acquire);
    Check(got_sum == expected_sum, "deque sum");
    const uint64_t op = owner_popped.load(std::memory_order_acquire);
    const uint64_t st = stolen_total.load(std::memory_order_acquire);
    Check(op + st == num_tasks, "deque total count");
    for (size_t id = 1; id <= num_tasks; ++id) {
        Check(seen[id].load(std::memory_order_relaxed) == 1, "deque exact once");
    }
    return {got_sum, op, st};
}

struct LimitSummary {
    uint64_t admitted = 0;
    uint64_t rejected = 0;
    uint64_t final_val = 0;
};

LimitSummary RunLimitCounterWorkload(uint64_t limit, uint64_t attempts_per_thread) {
    constexpr size_t kThreads = 4;
    AtomicLimitCounter counter(kThreads, limit, 256);
    std::atomic<uint64_t> admitted{0};
    std::atomic<uint64_t> rejected{0};

    {
        std::vector<std::thread> workers;
        workers.reserve(kThreads);
        for (size_t tid = 0; tid < kThreads; ++tid) {
            workers.emplace_back([&, tid]() {
                uint64_t ok = 0;
                uint64_t rej = 0;
                for (uint64_t i = 0; i < attempts_per_thread; ++i) {
                    if (counter.Add(tid, 1)) {
                        ++ok;
                    } else {
                        ++rej;
                    }
                }
                admitted.fetch_add(ok, std::memory_order_relaxed);
                rejected.fetch_add(rej, std::memory_order_relaxed);
            });
        }
        for (auto& w : workers) {
            w.join();
        }
    }

    const uint64_t got_admitted = admitted.load(std::memory_order_acquire);
    const uint64_t got_rejected = rejected.load(std::memory_order_acquire);
    Check(got_admitted == limit, "limit exact admitted");
    Check(got_admitted + got_rejected == attempts_per_thread * kThreads, "limit total attempts");
    Check(counter.ExactRead() == limit, "limit exact read");
    Check(!counter.Add(0, 1), "limit overflow blocked");

    std::atomic<uint64_t> drained_ok{0};
    {
        std::vector<std::thread> workers;
        workers.reserve(kThreads);
        for (size_t tid = 0; tid < kThreads; ++tid) {
            workers.emplace_back([&, tid]() {
                uint64_t ok = 0;
                for (uint64_t i = 0; i < attempts_per_thread; ++i) {
                    if (counter.Sub(tid, 1)) {
                        ++ok;
                    }
                }
                drained_ok.fetch_add(ok, std::memory_order_relaxed);
            });
        }
        for (auto& w : workers) {
            w.join();
        }
    }
    Check(drained_ok.load(std::memory_order_acquire) == limit, "limit drain count");
    const uint64_t final_val = counter.ExactRead();
    Check(final_val == 0, "limit drained to zero");
    Check(!counter.Sub(0, 1), "limit underflow blocked");
    return {got_admitted, got_rejected, final_val};
}

}  // namespace

int main() {
    constexpr size_t kNumTasks = 200000;
    constexpr uint64_t kLimit = 100000;
    constexpr uint64_t kAttemptsPerThread = 100000;

    const auto start = std::chrono::steady_clock::now();
    const auto dq = RunDequeWorkload(kNumTasks);
    const auto lm = RunLimitCounterWorkload(kLimit, kAttemptsPerThread);
    const double elapsed_s =
        std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    const double elapsed_ms = elapsed_s * 1000.0;

    const uint64_t total_ops = static_cast<uint64_t>(kNumTasks) + kAttemptsPerThread * 4ULL;
    const double mops =
        elapsed_s > 0.0 ? static_cast<double>(total_ops) / (elapsed_s * 1000000.0) : 0.0;
    const uint64_t checksum = dq.sum ^ (lm.admitted * 1000003ULL);

    std::printf("concurrency: deque_tasks=%zu owner_pop=%llu stolen=%llu exact_once=ok\n",
                kNumTasks, static_cast<unsigned long long>(dq.owner_pop),
                static_cast<unsigned long long>(dq.stolen));
    std::printf(
        "concurrency: limit_cap=%llu admitted=%llu rejected=%llu drained=%llu exact_limit=ok\n",
        static_cast<unsigned long long>(kLimit), static_cast<unsigned long long>(lm.admitted),
        static_cast<unsigned long long>(lm.rejected),
        static_cast<unsigned long long>(lm.final_val));
    std::printf("concurrency: ops=%llu checksum=%llu elapsed_ms=%.3f mops=%.2f\n",
                static_cast<unsigned long long>(total_ops),
                static_cast<unsigned long long>(checksum), elapsed_ms, mops);
    return 0;
}
