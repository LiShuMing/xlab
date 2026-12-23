#include "wstp/thread_pool.h"

#include <algorithm>
#include <condition_variable>
#include <cstdlib>
#include <mutex>
#include <queue>
#include <stdexcept>

namespace wstp {

namespace {

// Identifies the active worker thread so nested Submit/Post stays on the worker's own deque,
// Stop() detects worker self-calls, and Wait() performs work-helping safely.
thread_local const ThreadPool* g_tls_pool = nullptr;
thread_local size_t g_tls_worker_id = 0;
thread_local uint32_t g_tls_rng_state = 0;

struct WorkerTlsGuard {
    const ThreadPool* prev_pool;
    size_t prev_id;
    uint32_t prev_rng;
    WorkerTlsGuard(const ThreadPool* pool, size_t id, uint32_t seed)
            : prev_pool(g_tls_pool), prev_id(g_tls_worker_id), prev_rng(g_tls_rng_state) {
        g_tls_pool = pool;
        g_tls_worker_id = id;
        g_tls_rng_state = seed != 0 ? seed : 0x9e3779b9U;
    }
    ~WorkerTlsGuard() {
        g_tls_pool = prev_pool;
        g_tls_worker_id = prev_id;
        g_tls_rng_state = prev_rng;
    }
};

// Lightweight xorshift32 PRNG for victim selection without heap allocation or large stack state.
uint32_t NextRand(uint32_t& state) noexcept {
    uint32_t x = state != 0 ? state : 0x9e3779b9U;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    state = x;
    return x;
}

// Query std::thread::hardware_concurrency() at most once so num_threads_ and worker_stats_
// can never disagree if reported concurrency changes between calls.
size_t ResolveThreadCount(size_t requested) {
    if (requested > 0) {
        return requested;
    }
    const size_t detected = static_cast<size_t>(std::thread::hardware_concurrency());
    return detected > 0 ? detected : 1;
}

} // namespace

struct ThreadPool::GlobalQueueImpl {
    std::mutex mu;
    std::condition_variable cv;
    std::queue<Task> queue;
    bool shutting_down = false;
};

ThreadPool::ThreadPool(size_t num_threads, bool use_work_stealing)
        : ThreadPool(num_threads, use_work_stealing ? ScheduleMode::kMutexWorkStealing
                                                    : ScheduleMode::kGlobalQueue) {}

ThreadPool::ThreadPool(size_t num_threads, ScheduleMode mode)
        : num_threads_(ResolveThreadCount(num_threads)),
          mode_(mode),
          use_work_stealing_(mode != ScheduleMode::kGlobalQueue),
          stopped_(false),
          global_queue_(std::make_unique<GlobalQueueImpl>()),
          worker_stats_(std::make_unique<WorkerCounters[]>(num_threads_)) {
    InitWorkers();
}

void ThreadPool::InitWorkers() {
    try {
        if (mode_ == ScheduleMode::kLockFreeChaseLev) {
            deques_.reserve(num_threads_);
            lf_deques_.reserve(num_threads_);
            for (size_t i = 0; i < num_threads_; ++i) {
                deques_.push_back(std::make_shared<WSDeque>(1024));
                lf_deques_.push_back(std::make_unique<LockFreeWSDeque>(1024));
            }
            workers_.reserve(num_threads_);
            for (size_t i = 0; i < num_threads_; ++i) {
                workers_.emplace_back([this, i]() {
                    try {
                        WorkerLoopChaseLev(i);
                    } catch (...) {
                    }
                });
            }
        } else if (mode_ == ScheduleMode::kMutexWorkStealing) {
            deques_.reserve(num_threads_);
            for (size_t i = 0; i < num_threads_; ++i) {
                deques_.push_back(std::make_shared<WSDeque>(1024));
            }
            workers_.reserve(num_threads_);
            for (size_t i = 0; i < num_threads_; ++i) {
                workers_.emplace_back([this, i]() {
                    try {
                        WorkerLoopWorkStealing(i);
                    } catch (...) {
                    }
                });
            }
        } else {
            workers_.reserve(num_threads_);
            for (size_t i = 0; i < num_threads_; ++i) {
                workers_.emplace_back([this, i]() {
                    try {
                        WorkerLoopGlobalQueue(i);
                    } catch (...) {
                    }
                });
            }
        }
    } catch (...) {
        Stop();
        throw;
    }
}

ThreadPool::~ThreadPool() {
    try {
        Stop();
    } catch (...) {
    }
}

bool ThreadPool::IsCurrentThreadWorker() const noexcept {
    return g_tls_pool == this;
}

void ThreadPool::RequestStop() {
    {
        std::lock_guard<std::mutex> submission_lock(global_queue_->mu);
        if (!stopped_.exchange(true, std::memory_order_seq_cst)) {
            global_queue_->shutting_down = true;
        }
    }
    global_queue_->cv.notify_all();
    NotifyAllWaiters();
}

void ThreadPool::Stop() {
    RequestStop();

    // A worker thread belonging to this pool cannot join itself (EDEADLK), cannot join peers
    // waiting on this worker's in-flight pending_tasks_ (circular deadlock), and must not wait
    // on stop_mutex_ (an external Stop() may already hold stop_mutex_ while joining this worker).
    // Stop has been signaled asynchronously; an external Stop() or ~ThreadPool() will join.
    if (g_tls_pool == this) {
        return;
    }

    std::lock_guard<std::mutex> stop_lock(stop_mutex_);
    // Decoupled from the one-shot stopped_ transition so all joinable workers are always joined
    // even if a worker thread initiated RequestStop() earlier.
    for (auto& worker : workers_) {
        if (worker.joinable()) {
            worker.join();
        }
    }
}

void ThreadPool::WakeOneWaiter() {
    if (waiting_workers_.load(std::memory_order_seq_cst) > 0) {
        std::lock_guard<std::mutex> lock(park_mutex_);
        park_cv_.notify_one();
    }
}

void ThreadPool::NotifyAllWaiters() {
    std::lock_guard<std::mutex> lock(park_mutex_);
    park_cv_.notify_all();
}

void ThreadPool::RunTask(Task& task, WorkerCounters* stats) noexcept {
    try {
        task();
    } catch (...) {
        // Swallow uncaught exceptions from fire-and-forget Post() tasks so worker threads
        // remain healthy and never abort the process via std::terminate().
        // Submit() tasks are wrapped in std::packaged_task and propagate exceptions to futures.
    }
    // Release task captures before publishing completion or waking shutdown drain.
    try {
        task = nullptr;
    } catch (...) {
    }
    if (stats != nullptr) {
        stats->completed.fetch_add(1, std::memory_order_release);
    } else {
        external_completed_.fetch_add(1, std::memory_order_release);
    }
    const size_t remaining = pending_tasks_.fetch_sub(1, std::memory_order_seq_cst) - 1;
    if (remaining == 0 && stopped_.load(std::memory_order_seq_cst) &&
        mode_ != ScheduleMode::kGlobalQueue) {
        if (waiting_workers_.load(std::memory_order_seq_cst) > 0) {
            NotifyAllWaiters();
        }
    }
}

void ThreadPool::Post(Task task) {
    (void)TryPost(std::move(task));
}

bool ThreadPool::TryPost(Task task) {
    if (!task || stopped_.load(std::memory_order_acquire)) {
        return false;
    }
    if (mode_ == ScheduleMode::kLockFreeChaseLev) {
        return SubmitChaseLev(std::move(task));
    }
    if (mode_ == ScheduleMode::kMutexWorkStealing) {
        return SubmitWorkStealing(std::move(task));
    }
    return SubmitGlobalQueue(std::move(task));
}

bool ThreadPool::SubmitGlobalQueue(Task task) {
    if (stopped_.load(std::memory_order_acquire)) {
        return false;
    }
    {
        std::lock_guard<std::mutex> lock(global_queue_->mu);
        if (stopped_.load(std::memory_order_acquire)) {
            return false;
        }
        global_queue_->queue.push(std::move(task));
        submitted_count_.fetch_add(1, std::memory_order_release);
        pending_tasks_.fetch_add(1, std::memory_order_release);
    }
    global_queue_->cv.notify_one();
    return true;
}

bool ThreadPool::TryDequeueGlobalQueue(Task& task) {
    std::lock_guard<std::mutex> lock(global_queue_->mu);
    if (global_queue_->queue.empty()) {
        return false;
    }
    task = std::move(global_queue_->queue.front());
    global_queue_->queue.pop();
    return static_cast<bool>(task);
}

void ThreadPool::WorkerLoopGlobalQueue(size_t worker_id) {
    WorkerTlsGuard tls(this, worker_id, static_cast<uint32_t>(worker_id * 2654435761U + 13U));
    WorkerCounters& stats = worker_stats_[worker_id];
    while (true) {
        Task task;
        {
            std::unique_lock<std::mutex> lock(global_queue_->mu);
            if (global_queue_->queue.empty() && !stopped_.load(std::memory_order_acquire)) {
                stats.park_count.fetch_add(1, std::memory_order_relaxed);
            }
            global_queue_->cv.wait(lock, [this]() {
                return !global_queue_->queue.empty() || stopped_.load(std::memory_order_acquire);
            });
            if (global_queue_->queue.empty()) {
                break;
            }
            task = std::move(global_queue_->queue.front());
            global_queue_->queue.pop();
        }
        if (task) {
            RunTask(task, &stats);
        }
    }
}

bool ThreadPool::SubmitWorkStealing(Task task) {
    if (stopped_.load(std::memory_order_acquire)) {
        return false;
    }
    // Dekker seq_cst ordering against RequestStop() + worker exit check prevents accepted
    // tasks from ever being orphaned after workers finish draining.
    pending_tasks_.fetch_add(1, std::memory_order_seq_cst);
    if (stopped_.load(std::memory_order_seq_cst)) {
        if (pending_tasks_.fetch_sub(1, std::memory_order_seq_cst) == 1 &&
            waiting_workers_.load(std::memory_order_seq_cst) > 0) {
            NotifyAllWaiters();
        }
        return false;
    }

    bool committed = false;
    submitted_count_.fetch_add(1, std::memory_order_release);
    queued_tasks_.fetch_add(1, std::memory_order_seq_cst);
    struct RollbackGuard {
        ThreadPool* pool;
        bool* committed;
        ~RollbackGuard() {
            if (!*committed) {
                pool->queued_tasks_.fetch_sub(1, std::memory_order_seq_cst);
                pool->submitted_count_.fetch_sub(1, std::memory_order_relaxed);
                if (pool->pending_tasks_.fetch_sub(1, std::memory_order_seq_cst) == 1 &&
                    pool->stopped_.load(std::memory_order_seq_cst) &&
                    pool->waiting_workers_.load(std::memory_order_seq_cst) > 0) {
                    pool->NotifyAllWaiters();
                }
            }
        }
    } guard {this, &committed};

    // No global mutex lock: push directly to worker's own deque on internal fork-join,
    // or round-robin across per-worker deques on external submission.
    const size_t idx = (g_tls_pool == this)
                               ? g_tls_worker_id
                               : (round_robin_.fetch_add(1, std::memory_order_relaxed) %
                                  num_threads_);
    deques_[idx]->PushBottom(std::move(task));
    committed = true;
    WakeOneWaiter();
    return true;
}

bool ThreadPool::TryDequeueWorkStealing(size_t worker_id, uint32_t& rng_state, Task& task,
                                        WorkerCounters* stats) {
    task = deques_[worker_id]->PopBottom();
    if (task) {
        queued_tasks_.fetch_sub(1, std::memory_order_acq_rel);
        if (stats != nullptr) {
            stats->local_pops.fetch_add(1, std::memory_order_relaxed);
        }
        return true;
    }

    if (num_threads_ > 1) {
        const size_t n_peers = num_threads_ - 1;
        const size_t start = static_cast<size_t>(NextRand(rng_state)) % n_peers;
        for (size_t k = 0; k < n_peers; ++k) {
            const size_t raw = (start + k) % n_peers;
            const size_t victim = (raw >= worker_id) ? (raw + 1) : raw;
            if (stats != nullptr) {
                stats->steal_attempts.fetch_add(1, std::memory_order_release);
            }
            Task stolen = deques_[victim]->StealTop();
            if (stolen) {
                queued_tasks_.fetch_sub(1, std::memory_order_acq_rel);
                if (stats != nullptr) {
                    stats->successful_steals.fetch_add(1, std::memory_order_release);
                }
                task = std::move(stolen);
                return true;
            }
        }
    }
    return false;
}

void ThreadPool::WorkerLoopWorkStealing(size_t worker_id) {
    WorkerTlsGuard tls(this, worker_id, static_cast<uint32_t>(worker_id * 2654435761U + 17U));
    WorkerCounters& stats = worker_stats_[worker_id];

    size_t empty_rounds = 0;
    while (true) {
        Task task;
        if (TryDequeueWorkStealing(worker_id, g_tls_rng_state, task, &stats)) {
            empty_rounds = 0;
            RunTask(task, &stats);
            continue;
        }

        if (stopped_.load(std::memory_order_seq_cst) &&
            pending_tasks_.load(std::memory_order_seq_cst) == 0) {
            bool any_left = std::any_of(deques_.begin(), deques_.end(),
                                        [](const auto& d) { return !d->Empty(); });
            if (!any_left) {
                break;
            }
            continue;
        }

        if (++empty_rounds <= 16) {
            stats.idle_spins.fetch_add(1, std::memory_order_relaxed);
            std::this_thread::yield();
            continue;
        }

        bool transient_push_in_flight = false;
        {
            std::unique_lock<std::mutex> lock(park_mutex_);
            waiting_workers_.fetch_add(1, std::memory_order_seq_cst);
            if (queued_tasks_.load(std::memory_order_seq_cst) > 0) {
                transient_push_in_flight = true;
            } else if (!(stopped_.load(std::memory_order_seq_cst) &&
                         pending_tasks_.load(std::memory_order_seq_cst) == 0)) {
                stats.park_count.fetch_add(1, std::memory_order_relaxed);
                park_cv_.wait(lock, [this]() {
                    return queued_tasks_.load(std::memory_order_acquire) > 0 ||
                           (stopped_.load(std::memory_order_acquire) &&
                            pending_tasks_.load(std::memory_order_acquire) == 0);
                });
            }
            waiting_workers_.fetch_sub(1, std::memory_order_seq_cst);
        }
        empty_rounds = 0;
        if (transient_push_in_flight) {
            std::this_thread::yield();
        }
    }
}

bool ThreadPool::SubmitChaseLev(Task task) {
    if (stopped_.load(std::memory_order_acquire)) {
        return false;
    }
    pending_tasks_.fetch_add(1, std::memory_order_seq_cst);
    if (stopped_.load(std::memory_order_seq_cst)) {
        if (pending_tasks_.fetch_sub(1, std::memory_order_seq_cst) == 1 &&
            waiting_workers_.load(std::memory_order_seq_cst) > 0) {
            NotifyAllWaiters();
        }
        return false;
    }

    bool committed = false;
    submitted_count_.fetch_add(1, std::memory_order_release);
    queued_tasks_.fetch_add(1, std::memory_order_seq_cst);
    struct RollbackGuard {
        ThreadPool* pool;
        bool* committed;
        ~RollbackGuard() {
            if (!*committed) {
                pool->queued_tasks_.fetch_sub(1, std::memory_order_seq_cst);
                pool->submitted_count_.fetch_sub(1, std::memory_order_relaxed);
                if (pool->pending_tasks_.fetch_sub(1, std::memory_order_seq_cst) == 1 &&
                    pool->stopped_.load(std::memory_order_seq_cst) &&
                    pool->waiting_workers_.load(std::memory_order_seq_cst) > 0) {
                    pool->NotifyAllWaiters();
                }
            }
        }
    } guard {this, &committed};

    if (g_tls_pool == this) {
        // Hot path: lock-free local push directly to this worker's Chase-Lev deque.
        lf_deques_[g_tls_worker_id]->PushBottom(std::move(task));
    } else {
        // External producer: push into sharded per-worker inbox (no global lock).
        const size_t idx = round_robin_.fetch_add(1, std::memory_order_relaxed) % num_threads_;
        deques_[idx]->PushBottom(std::move(task));
    }
    committed = true;
    WakeOneWaiter();
    return true;
}

bool ThreadPool::TryDequeueChaseLev(size_t worker_id, uint32_t& rng_state, Task& task,
                                    WorkerCounters* stats) {
    // 1. Fastest path: lock-free LIFO pop from own Chase-Lev deque.
    size_t local_cas_fail = 0;
    task = lf_deques_[worker_id]->PopBottom(&local_cas_fail);
    if (local_cas_fail && stats != nullptr) {
        stats->failed_cas.fetch_add(local_cas_fail, std::memory_order_relaxed);
    }
    if (task) {
        queued_tasks_.fetch_sub(1, std::memory_order_acq_rel);
        if (stats != nullptr) {
            stats->local_pops.fetch_add(1, std::memory_order_relaxed);
        }
        return true;
    }

    // 2. Drain own sharded external inbox.
    task = deques_[worker_id]->PopBottom();
    if (task) {
        queued_tasks_.fetch_sub(1, std::memory_order_acq_rel);
        if (stats != nullptr) {
            stats->local_pops.fetch_add(1, std::memory_order_relaxed);
        }
        return true;
    }

    // 3. Lock-free FIFO steal from peer Chase-Lev deques, then peer inboxes.
    if (num_threads_ > 1) {
        const size_t n_peers = num_threads_ - 1;
        const size_t start = static_cast<size_t>(NextRand(rng_state)) % n_peers;
        for (size_t k = 0; k < n_peers; ++k) {
            const size_t raw = (start + k) % n_peers;
            const size_t victim = (raw >= worker_id) ? (raw + 1) : raw;

            if (stats != nullptr) {
                stats->steal_attempts.fetch_add(1, std::memory_order_release);
            }
            size_t steal_cas_fail = 0;
            auto status = lf_deques_[victim]->StealTop(task, &steal_cas_fail);
            if (steal_cas_fail && stats != nullptr) {
                stats->failed_cas.fetch_add(steal_cas_fail, std::memory_order_relaxed);
            }
            if (status == LockFreeWSDeque::StealStatus::kSuccess) {
                queued_tasks_.fetch_sub(1, std::memory_order_acq_rel);
                if (stats != nullptr) {
                    stats->successful_steals.fetch_add(1, std::memory_order_release);
                }
                return true;
            }

            if (stats != nullptr) {
                stats->steal_attempts.fetch_add(1, std::memory_order_release);
            }
            Task inbox_stolen = deques_[victim]->StealTop();
            if (inbox_stolen) {
                queued_tasks_.fetch_sub(1, std::memory_order_acq_rel);
                if (stats != nullptr) {
                    stats->successful_steals.fetch_add(1, std::memory_order_release);
                }
                task = std::move(inbox_stolen);
                return true;
            }
        }
    }
    return false;
}

void ThreadPool::WorkerLoopChaseLev(size_t worker_id) {
    WorkerTlsGuard tls(this, worker_id, static_cast<uint32_t>(worker_id * 2654435761U + 31U));
    WorkerCounters& stats = worker_stats_[worker_id];

    size_t empty_rounds = 0;
    while (true) {
        Task task;
        if (TryDequeueChaseLev(worker_id, g_tls_rng_state, task, &stats)) {
            empty_rounds = 0;
            RunTask(task, &stats);
            continue;
        }

        if (stopped_.load(std::memory_order_seq_cst) &&
            pending_tasks_.load(std::memory_order_seq_cst) == 0) {
            bool any_left = std::any_of(lf_deques_.begin(), lf_deques_.end(),
                                        [](const auto& d) { return !d->Empty(); }) ||
                            std::any_of(deques_.begin(), deques_.end(),
                                        [](const auto& d) { return !d->Empty(); });
            if (!any_left) {
                break;
            }
            continue;
        }

        if (++empty_rounds <= 16) {
            stats.idle_spins.fetch_add(1, std::memory_order_relaxed);
            std::this_thread::yield();
            continue;
        }

        bool transient_push_in_flight = false;
        {
            std::unique_lock<std::mutex> lock(park_mutex_);
            waiting_workers_.fetch_add(1, std::memory_order_seq_cst);
            if (queued_tasks_.load(std::memory_order_seq_cst) > 0) {
                transient_push_in_flight = true;
            } else if (!(stopped_.load(std::memory_order_seq_cst) &&
                         pending_tasks_.load(std::memory_order_seq_cst) == 0)) {
                stats.park_count.fetch_add(1, std::memory_order_relaxed);
                park_cv_.wait(lock, [this]() {
                    return queued_tasks_.load(std::memory_order_acquire) > 0 ||
                           (stopped_.load(std::memory_order_acquire) &&
                            pending_tasks_.load(std::memory_order_acquire) == 0);
                });
            }
            waiting_workers_.fetch_sub(1, std::memory_order_seq_cst);
        }
        empty_rounds = 0;
        if (transient_push_in_flight) {
            std::this_thread::yield();
        }
    }
}

bool ThreadPool::RunOnePendingTask() {
    Task task;
    if (g_tls_pool == this) {
        WorkerCounters& stats = worker_stats_[g_tls_worker_id];
        bool got = false;
        if (mode_ == ScheduleMode::kLockFreeChaseLev) {
            got = TryDequeueChaseLev(g_tls_worker_id, g_tls_rng_state, task, &stats);
        } else if (mode_ == ScheduleMode::kMutexWorkStealing) {
            got = TryDequeueWorkStealing(g_tls_worker_id, g_tls_rng_state, task, &stats);
        } else {
            got = TryDequeueGlobalQueue(task);
        }
        if (!got) {
            return false;
        }
        RunTask(task, &stats);
        return true;
    }

    // External caller: never invoke owner-only LockFreeWSDeque::PopBottom(); only steal or pop
    // from synchronized queues.
    if (mode_ == ScheduleMode::kGlobalQueue) {
        if (!TryDequeueGlobalQueue(task)) {
            return false;
        }
        RunTask(task, nullptr);
        return true;
    }

    const size_t start = static_cast<size_t>(NextRand(g_tls_rng_state)) % num_threads_;
    for (size_t k = 0; k < num_threads_; ++k) {
        const size_t idx = (start + k) % num_threads_;
        if (mode_ == ScheduleMode::kLockFreeChaseLev) {
            auto status = lf_deques_[idx]->StealTop(task);
            if (status == LockFreeWSDeque::StealStatus::kSuccess) {
                queued_tasks_.fetch_sub(1, std::memory_order_acq_rel);
                RunTask(task, nullptr);
                return true;
            }
        }
        task = deques_[idx]->StealTop();
        if (task) {
            queued_tasks_.fetch_sub(1, std::memory_order_acq_rel);
            RunTask(task, nullptr);
            return true;
        }
    }
    return false;
}

size_t ThreadPool::QueueSize() const {
    if (mode_ == ScheduleMode::kGlobalQueue) {
        std::lock_guard<std::mutex> lock(global_queue_->mu);
        return global_queue_->queue.size();
    }
    return queued_tasks_.load(std::memory_order_acquire);
}

ThreadPool::Stats ThreadPool::GetStats() const {
    Stats out;
    // Read completions (acquire) BEFORE submitted_count_ (acquire) so every completed task's
    // earlier release-increment to submitted_count_ is guaranteed visible (completed <= submitted).
    // Likewise read successful_steals before steal_attempts per worker (successful <= attempts).
    for (size_t i = 0; i < num_threads_; ++i) {
        out.total_tasks_completed += worker_stats_[i].completed.load(std::memory_order_acquire);
        out.local_pops += worker_stats_[i].local_pops.load(std::memory_order_relaxed);
        out.successful_steals +=
                worker_stats_[i].successful_steals.load(std::memory_order_acquire);
        out.steal_attempts += worker_stats_[i].steal_attempts.load(std::memory_order_acquire);
        out.failed_cas += worker_stats_[i].failed_cas.load(std::memory_order_relaxed);
        out.idle_spins += worker_stats_[i].idle_spins.load(std::memory_order_relaxed);
        out.park_count += worker_stats_[i].park_count.load(std::memory_order_relaxed);
    }
    out.total_tasks_completed += external_completed_.load(std::memory_order_acquire);
    out.total_tasks_submitted = submitted_count_.load(std::memory_order_acquire);
    return out;
}

} // namespace wstp
