#ifndef WSTP_THREAD_POOL_H_
#define WSTP_THREAD_POOL_H_

#include <atomic>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <future>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <type_traits>
#include <utility>
#include <vector>

#include "wstp/cache_padding.h"
#include "wstp/lockfree_ws_deque.h"
#include "wstp/status.h"
#include "wstp/task.h"
#include "wstp/ws_deque.h"

namespace wstp {

enum class ScheduleMode {
    kGlobalQueue,       // Phase 1: single mutex-protected FIFO queue
    kMutexWorkStealing, // Phase 2: per-worker mutex deques
    kLockFreeChaseLev,  // Phase 3: per-worker lock-free Chase-Lev deque + sharded external inbox
};

class ThreadPool {
public:
    explicit ThreadPool(size_t num_threads = 0, bool use_work_stealing = false);
    ThreadPool(size_t num_threads, ScheduleMode mode);
    ~ThreadPool();

    ThreadPool(const ThreadPool&) = delete;
    ThreadPool& operator=(const ThreadPool&) = delete;
    ThreadPool(ThreadPool&&) = delete;
    ThreadPool& operator=(ThreadPool&&) = delete;

    // Fire-and-forget submission without std::packaged_task / std::future allocation overhead.
    void Post(Task task);

    template <typename F>
    std::future<std::invoke_result_t<F>> Submit(F&& f);

    template <typename F, typename... Args>
    std::future<std::invoke_result_t<F, Args...>> Submit(F&& f, Args&&... args);

    void Stop();

    size_t NumThreads() const { return num_threads_; }
    ScheduleMode Mode() const { return mode_; }
    size_t QueueSize() const;
    bool IsStopped() const { return stopped_.load(std::memory_order_acquire); }

    struct Stats {
        size_t total_tasks_submitted = 0;
        size_t total_tasks_completed = 0;
        size_t local_pops = 0;
        size_t steal_attempts = 0;
        size_t successful_steals = 0;
        size_t failed_cas = 0;
        size_t idle_spins = 0;
        size_t park_count = 0;
    };

    Stats GetStats() const;

private:
    struct WSTP_CACHELINE_ALIGN WorkerCounters {
        std::atomic<size_t> completed {0};
        std::atomic<size_t> local_pops {0};
        std::atomic<size_t> steal_attempts {0};
        std::atomic<size_t> successful_steals {0};
        std::atomic<size_t> failed_cas {0};
        std::atomic<size_t> idle_spins {0};
        std::atomic<size_t> park_count {0};
    };

    void InitWorkers();
    void WorkerLoopGlobalQueue(size_t worker_id);
    void SubmitGlobalQueue(Task task);

    void WorkerLoopWorkStealing(size_t worker_id);
    void SubmitWorkStealing(Task task);

    void WorkerLoopChaseLev(size_t worker_id);
    void SubmitChaseLev(Task task);

    void WakeOneWaiter();

    const size_t num_threads_;
    const ScheduleMode mode_;
    const bool use_work_stealing_;

    std::mutex stop_mutex_;
    WSTP_CACHELINE_ALIGN std::atomic<bool> stopped_ {false};
    WSTP_CACHELINE_ALIGN std::atomic<size_t> submitted_count_ {0};
    WSTP_CACHELINE_ALIGN std::atomic<size_t> pending_tasks_ {0};
    WSTP_CACHELINE_ALIGN std::atomic<size_t> waiting_workers_ {0};

    struct GlobalQueueImpl;
    std::unique_ptr<GlobalQueueImpl> global_queue_;

    // Mutex deques (used directly in kMutexWorkStealing, and as sharded external inbox in Chase-Lev).
    std::vector<WSDequePtr> deques_;
    // Lock-free Chase-Lev deques (used in kLockFreeChaseLev for worker-local push/pop & peer steals).
    std::vector<std::unique_ptr<LockFreeWSDeque>> lf_deques_;

    // Per-worker cache-line-aligned counters.
    std::unique_ptr<WorkerCounters[]> worker_stats_;

    std::vector<std::thread> workers_;
    std::atomic<size_t> round_robin_ {0};

    // Parking synchronization for work-stealing modes (avoids 100us fixed busy-sleep).
    std::mutex park_mutex_;
    std::condition_variable park_cv_;
};

template <typename F>
std::future<std::invoke_result_t<F>> ThreadPool::Submit(F&& f) {
    if (stopped_.load(std::memory_order_acquire)) {
        std::promise<std::invoke_result_t<F>> p;
        p.set_exception(
                std::make_exception_ptr(std::runtime_error("cannot submit to stopped pool")));
        return p.get_future();
    }

    using ReturnType = std::invoke_result_t<F>;
    using PackagedTask = std::packaged_task<ReturnType()>;

    auto task = std::make_shared<PackagedTask>(std::forward<F>(f));
    std::future<ReturnType> future = task->get_future();
    Post([task]() { (*task)(); });
    return future;
}

template <typename F, typename... Args>
std::future<std::invoke_result_t<F, Args...>> ThreadPool::Submit(F&& f, Args&&... args) {
    if (stopped_.load(std::memory_order_acquire)) {
        using ReturnType = std::invoke_result_t<F, Args...>;
        std::promise<ReturnType> p;
        p.set_exception(
                std::make_exception_ptr(std::runtime_error("cannot submit to stopped pool")));
        return p.get_future();
    }

    using ReturnType = std::invoke_result_t<F, Args...>;
    using PackagedTask = std::packaged_task<ReturnType()>;

    auto task = std::make_shared<PackagedTask>(
            std::bind(std::forward<F>(f), std::forward<Args>(args)...));
    std::future<ReturnType> future = task->get_future();
    Post([task]() { (*task)(); });
    return future;
}

} // namespace wstp

#endif // WSTP_THREAD_POOL_H_
