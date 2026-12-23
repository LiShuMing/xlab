#ifndef WSTP_THREAD_POOL_H_
#define WSTP_THREAD_POOL_H_

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <future>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

#include "wstp/cache_padding.h"
#include "wstp/lockfree_ws_deque.h"
#include "wstp/status.h"
#include "wstp/task.h"
#include "wstp/ws_deque.h"

namespace wstp {

namespace detail {

// Mirrors C++20 std::unwrap_ref_decay for C++17 compatibility:
// unwraps std::reference_wrapper<T> to T& while decaying other argument types.
template <typename T>
struct UnwrapRefDecay {
    using type = T;
};

template <typename T>
struct UnwrapRefDecay<std::reference_wrapper<T>> {
    using type = T&;
};

template <typename T>
using UnwrapRefDecayT = typename UnwrapRefDecay<std::decay_t<T>>::type;

} // namespace detail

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
    // Uncaught exceptions thrown by posted tasks are caught inside worker loops.
    void Post(Task task);

    // Submit a callable for execution and return a standard std::future for its result.
    // If the pool is stopped (including races with Stop()), the returned future is immediately
    // ready and throws std::runtime_error("cannot submit to stopped pool").
    //
    // Note for recursive fork-join inside worker tasks: calling raw std::future::get() blocks
    // the worker OS thread and can deadlock if all workers wait on queued subtasks. Use
    // ThreadPool::Wait(future) from inside tasks to perform work-helping while waiting.
    template <typename F>
    std::future<std::invoke_result_t<std::decay_t<F>>> Submit(F&& f);

    // Multi-argument submission with std::async/std::thread decay semantics:
    // supports move-only arguments and std::ref/std::cref, and rejects bare T& at compile time.
    template <typename F, typename... Args, std::enable_if_t<(sizeof...(Args) > 0), int> = 0>
    std::future<std::invoke_result_t<std::decay_t<F>, detail::UnwrapRefDecayT<Args>...>> Submit(
            F&& f, Args&&... args);

    // Execute at most one pending task from the pool on the calling thread.
    // Returns true if a task was dequeued and executed, false if no runnable task was found.
    bool RunOnePendingTask();

    // Wait for `future` to become ready and return its result (or rethrow its exception).
    // When invoked from a worker thread belonging to this pool, helps execute pending tasks
    // (LIFO local deque first, then peer steals / global queue) to avoid fork-join starvation
    // deadlock. When invoked from outside the pool, blocks directly on future.get().
    template <typename T>
    T Wait(std::future<T>& future);

    template <typename T>
    T Wait(std::future<T>&& future);

    // Thread-safe, idempotent shutdown.
    // External callers signal stop, drain all accepted tasks, and join all worker threads.
    // Worker threads calling Stop() on their own pool signal stop asynchronously without
    // joining (avoiding self-join EDEADLK and cross-worker shutdown deadlock); subsequent
    // external Stop() or ~ThreadPool() joins all workers cleanly.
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

    template <typename R>
    static std::future<R> MakeStoppedFuture() {
        std::promise<R> p;
        p.set_exception(
                std::make_exception_ptr(std::runtime_error("cannot submit to stopped pool")));
        return p.get_future();
    }

    bool IsCurrentThreadWorker() const noexcept;
    bool TryPost(Task task);
    void RequestStop();
    void RunTask(Task& task, WorkerCounters* stats) noexcept;

    void InitWorkers();
    void WorkerLoopGlobalQueue(size_t worker_id);
    bool SubmitGlobalQueue(Task task);
    bool TryDequeueGlobalQueue(Task& task);

    void WorkerLoopWorkStealing(size_t worker_id);
    bool SubmitWorkStealing(Task task);
    bool TryDequeueWorkStealing(size_t worker_id, uint32_t& rng_state, Task& task,
                                WorkerCounters* stats);

    void WorkerLoopChaseLev(size_t worker_id);
    bool SubmitChaseLev(Task task);
    bool TryDequeueChaseLev(size_t worker_id, uint32_t& rng_state, Task& task,
                            WorkerCounters* stats);

    void WakeOneWaiter();
    void NotifyAllWaiters();

    const size_t num_threads_;
    const ScheduleMode mode_;
    const bool use_work_stealing_;

    std::mutex stop_mutex_;
    WSTP_CACHELINE_ALIGN std::atomic<bool> stopped_ {false};
    WSTP_CACHELINE_ALIGN std::atomic<size_t> submitted_count_ {0};
    WSTP_CACHELINE_ALIGN std::atomic<size_t> pending_tasks_ {0};
    WSTP_CACHELINE_ALIGN std::atomic<size_t> queued_tasks_ {0};
    WSTP_CACHELINE_ALIGN std::atomic<size_t> waiting_workers_ {0};
    WSTP_CACHELINE_ALIGN std::atomic<size_t> external_completed_ {0};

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

    // Parking synchronization for work-stealing modes (event-driven wakeups, no periodic polling).
    std::mutex park_mutex_;
    std::condition_variable park_cv_;
};

template <typename F>
std::future<std::invoke_result_t<std::decay_t<F>>> ThreadPool::Submit(F&& f) {
    using ReturnType = std::invoke_result_t<std::decay_t<F>>;
    if (stopped_.load(std::memory_order_acquire)) {
        return MakeStoppedFuture<ReturnType>();
    }

    using PackagedTask = std::packaged_task<ReturnType()>;
    auto task = std::make_shared<PackagedTask>(std::forward<F>(f));
    std::future<ReturnType> future = task->get_future();
    if (!TryPost([task = std::move(task)]() { (*task)(); })) {
        return MakeStoppedFuture<ReturnType>();
    }
    return future;
}

template <typename F, typename... Args, std::enable_if_t<(sizeof...(Args) > 0), int>>
std::future<std::invoke_result_t<std::decay_t<F>, detail::UnwrapRefDecayT<Args>...>>
ThreadPool::Submit(F&& f, Args&&... args) {
    using ReturnType = std::invoke_result_t<std::decay_t<F>, detail::UnwrapRefDecayT<Args>...>;
    if (stopped_.load(std::memory_order_acquire)) {
        return MakeStoppedFuture<ReturnType>();
    }

    using PackagedTask = std::packaged_task<ReturnType()>;
    auto task = std::make_shared<PackagedTask>(
            [fn = std::forward<F>(f),
             bound_args = std::make_tuple(std::forward<Args>(args)...)]() mutable -> ReturnType {
                return std::apply(std::move(fn), std::move(bound_args));
            });
    std::future<ReturnType> future = task->get_future();
    if (!TryPost([task = std::move(task)]() { (*task)(); })) {
        return MakeStoppedFuture<ReturnType>();
    }
    return future;
}

template <typename T>
T ThreadPool::Wait(std::future<T>& future) {
    if (IsCurrentThreadWorker()) {
        while (future.wait_for(std::chrono::seconds(0)) != std::future_status::ready) {
            if (!RunOnePendingTask()) {
                std::this_thread::yield();
            }
        }
    }
    return future.get();
}

template <typename T>
T ThreadPool::Wait(std::future<T>&& future) {
    return Wait(future);
}

} // namespace wstp

#endif // WSTP_THREAD_POOL_H_
