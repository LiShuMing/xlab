#include "wstp/thread_pool.h"

#include <algorithm>
#include <condition_variable>
#include <cstdlib>
#include <mutex>
#include <queue>
#include <random>
#include <stdexcept>

namespace wstp {

namespace {
// Identifies the active worker thread so nested Submit/Post stays on the worker's own deque.
thread_local const ThreadPool* g_tls_pool = nullptr;
thread_local size_t g_tls_worker_id = 0;

struct WorkerTlsGuard {
    const ThreadPool* prev_pool;
    size_t prev_id;
    WorkerTlsGuard(const ThreadPool* pool, size_t id)
            : prev_pool(g_tls_pool), prev_id(g_tls_worker_id) {
        g_tls_pool = pool;
        g_tls_worker_id = id;
    }
    ~WorkerTlsGuard() {
        g_tls_pool = prev_pool;
        g_tls_worker_id = prev_id;
    }
};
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
        : num_threads_(num_threads == 0 ? std::thread::hardware_concurrency() : num_threads),
          mode_(mode),
          use_work_stealing_(mode != ScheduleMode::kGlobalQueue),
          stopped_(false),
          global_queue_(std::make_unique<GlobalQueueImpl>()),
          worker_stats_(std::make_unique<WorkerCounters[]>(
                  num_threads == 0 ? std::thread::hardware_concurrency() : num_threads)) {
    if (num_threads_ == 0) {
        throw std::invalid_argument("num_threads must be > 0");
    }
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
                workers_.emplace_back([this, i]() { WorkerLoopChaseLev(i); });
            }
        } else if (mode_ == ScheduleMode::kMutexWorkStealing) {
            deques_.reserve(num_threads_);
            for (size_t i = 0; i < num_threads_; ++i) {
                deques_.push_back(std::make_shared<WSDeque>(1024));
            }
            workers_.reserve(num_threads_);
            for (size_t i = 0; i < num_threads_; ++i) {
                workers_.emplace_back([this, i]() { WorkerLoopWorkStealing(i); });
            }
        } else {
            workers_.reserve(num_threads_);
            for (size_t i = 0; i < num_threads_; ++i) {
                workers_.emplace_back([this, i]() { WorkerLoopGlobalQueue(i); });
            }
        }
    } catch (...) {
        Stop();
        throw;
    }
}

ThreadPool::~ThreadPool() {
    Stop();
}

void ThreadPool::Stop() {
    std::lock_guard stop_lock(stop_mutex_);
    bool expected = false;
    std::unique_lock submission_lock(global_queue_->mu);
    if (stopped_.compare_exchange_strong(expected, true, std::memory_order_acq_rel,
                                         std::memory_order_acquire)) {
        global_queue_->shutting_down = true;
        submission_lock.unlock();
        global_queue_->cv.notify_all();
        {
            std::lock_guard park_lock(park_mutex_);
        }
        park_cv_.notify_all();

        for (auto& worker : workers_) {
            if (worker.joinable()) {
                worker.join();
            }
        }
    }
}

void ThreadPool::WakeOneWaiter() {
    if (waiting_workers_.load(std::memory_order_acquire) > 0) {
        std::lock_guard lock(park_mutex_);
        park_cv_.notify_one();
    }
}

void ThreadPool::Post(Task task) {
    if (!task || stopped_.load(std::memory_order_acquire)) {
        return;
    }
    if (mode_ == ScheduleMode::kLockFreeChaseLev) {
        SubmitChaseLev(std::move(task));
    } else if (mode_ == ScheduleMode::kMutexWorkStealing) {
        SubmitWorkStealing(std::move(task));
    } else {
        SubmitGlobalQueue(std::move(task));
    }
}

void ThreadPool::SubmitGlobalQueue(Task task) {
    if (stopped_.load(std::memory_order_acquire)) {
        return;
    }
    {
        std::lock_guard<std::mutex> lock(global_queue_->mu);
        if (stopped_.load(std::memory_order_acquire)) {
            return;
        }
        global_queue_->queue.push(std::move(task));
        submitted_count_.fetch_add(1, std::memory_order_relaxed);
        pending_tasks_.fetch_add(1, std::memory_order_release);
    }
    global_queue_->cv.notify_one();
}

void ThreadPool::WorkerLoopGlobalQueue(size_t worker_id) {
    WorkerTlsGuard tls(this, worker_id);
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
            task();
            pending_tasks_.fetch_sub(1, std::memory_order_release);
            stats.completed.fetch_add(1, std::memory_order_relaxed);
        }
    }
}

void ThreadPool::SubmitWorkStealing(Task task) {
    if (stopped_.load(std::memory_order_acquire)) {
        return;
    }
    // No global mutex lock! Push directly to worker's own deque on internal fork-join,
    // or round-robin across per-worker deques on external submission.
    size_t idx = (g_tls_pool == this)
                         ? g_tls_worker_id
                         : (round_robin_.fetch_add(1, std::memory_order_relaxed) % num_threads_);
    submitted_count_.fetch_add(1, std::memory_order_relaxed);
    pending_tasks_.fetch_add(1, std::memory_order_release);
    deques_[idx]->PushBottom(std::move(task));
    WakeOneWaiter();
}

void ThreadPool::WorkerLoopWorkStealing(size_t worker_id) {
    WorkerTlsGuard tls(this, worker_id);
    WorkerCounters& stats = worker_stats_[worker_id];
    std::mt19937 rng(static_cast<uint32_t>(worker_id * 2654435761U + 17U));
    WSDeque& my_deque = *deques_[worker_id];

    std::vector<size_t> candidates;
    candidates.reserve(num_threads_ > 0 ? num_threads_ - 1 : 0);
    for (size_t i = 0; i < num_threads_; ++i) {
        if (i != worker_id) candidates.push_back(i);
    }

    size_t empty_rounds = 0;
    while (true) {
        Task task = my_deque.PopBottom();
        if (task) {
            empty_rounds = 0;
            stats.local_pops.fetch_add(1, std::memory_order_relaxed);
            task();
            pending_tasks_.fetch_sub(1, std::memory_order_release);
            stats.completed.fetch_add(1, std::memory_order_relaxed);
            continue;
        }

        if (!candidates.empty()) {
            const size_t start = static_cast<size_t>(rng()) % candidates.size();
            for (size_t k = 0; k < candidates.size(); ++k) {
                const size_t victim = candidates[(start + k) % candidates.size()];
                stats.steal_attempts.fetch_add(1, std::memory_order_relaxed);
                Task stolen = deques_[victim]->StealTop();
                if (stolen) {
                    stats.successful_steals.fetch_add(1, std::memory_order_relaxed);
                    task = std::move(stolen);
                    break;
                }
            }
        }

        if (task) {
            empty_rounds = 0;
            task();
            pending_tasks_.fetch_sub(1, std::memory_order_release);
            stats.completed.fetch_add(1, std::memory_order_relaxed);
            continue;
        }

        if (stopped_.load(std::memory_order_acquire) &&
            pending_tasks_.load(std::memory_order_acquire) == 0) {
            bool any_left = std::any_of(deques_.begin(), deques_.end(),
                                        [](const auto& d) { return !d->Empty(); });
            if (!any_left) break;
            continue;
        }

        if (++empty_rounds <= 16) {
            stats.idle_spins.fetch_add(1, std::memory_order_relaxed);
            std::this_thread::yield();
            continue;
        }

        std::unique_lock lock(park_mutex_);
        if (pending_tasks_.load(std::memory_order_acquire) > 0 ||
            stopped_.load(std::memory_order_acquire)) {
            continue;
        }
        waiting_workers_.fetch_add(1, std::memory_order_acq_rel);
        stats.park_count.fetch_add(1, std::memory_order_relaxed);
        park_cv_.wait_for(lock, std::chrono::microseconds(200), [this]() {
            return pending_tasks_.load(std::memory_order_acquire) > 0 ||
                   stopped_.load(std::memory_order_acquire);
        });
        waiting_workers_.fetch_sub(1, std::memory_order_acq_rel);
        empty_rounds = 0;
    }
}

void ThreadPool::SubmitChaseLev(Task task) {
    if (stopped_.load(std::memory_order_acquire)) {
        return;
    }
    submitted_count_.fetch_add(1, std::memory_order_relaxed);
    pending_tasks_.fetch_add(1, std::memory_order_release);
    if (g_tls_pool == this) {
        // Hot path: lock-free local push directly to this worker's Chase-Lev deque!
        lf_deques_[g_tls_worker_id]->PushBottom(std::move(task));
    } else {
        // External producer: push into sharded per-worker inbox (no global lock).
        const size_t idx = round_robin_.fetch_add(1, std::memory_order_relaxed) % num_threads_;
        deques_[idx]->PushBottom(std::move(task));
    }
    WakeOneWaiter();
}

void ThreadPool::WorkerLoopChaseLev(size_t worker_id) {
    WorkerTlsGuard tls(this, worker_id);
    WorkerCounters& stats = worker_stats_[worker_id];
    std::mt19937 rng(static_cast<uint32_t>(worker_id * 2654435761U + 31U));

    LockFreeWSDeque& my_lf = *lf_deques_[worker_id];
    WSDeque& my_inbox = *deques_[worker_id];

    std::vector<size_t> candidates;
    candidates.reserve(num_threads_ > 0 ? num_threads_ - 1 : 0);
    for (size_t i = 0; i < num_threads_; ++i) {
        if (i != worker_id) candidates.push_back(i);
    }

    size_t empty_rounds = 0;
    while (true) {
        size_t local_cas_fail = 0;
        // 1. Fastest path: lock-free LIFO pop from own Chase-Lev deque.
        Task task = my_lf.PopBottom(&local_cas_fail);
        if (local_cas_fail) stats.failed_cas.fetch_add(local_cas_fail, std::memory_order_relaxed);

        if (task) {
            empty_rounds = 0;
            stats.local_pops.fetch_add(1, std::memory_order_relaxed);
            task();
            pending_tasks_.fetch_sub(1, std::memory_order_release);
            stats.completed.fetch_add(1, std::memory_order_relaxed);
            continue;
        }

        // 2. Drain own sharded external inbox.
        task = my_inbox.PopBottom();
        if (task) {
            empty_rounds = 0;
            stats.local_pops.fetch_add(1, std::memory_order_relaxed);
            task();
            pending_tasks_.fetch_sub(1, std::memory_order_release);
            stats.completed.fetch_add(1, std::memory_order_relaxed);
            continue;
        }

        // 3. Lock-free FIFO steal from peer Chase-Lev deques, then peer inboxes.
        if (!candidates.empty()) {
            const size_t start = static_cast<size_t>(rng()) % candidates.size();
            for (size_t k = 0; k < candidates.size(); ++k) {
                const size_t victim = candidates[(start + k) % candidates.size()];
                stats.steal_attempts.fetch_add(1, std::memory_order_relaxed);
                size_t steal_cas_fail = 0;
                auto status = lf_deques_[victim]->StealTop(task, &steal_cas_fail);
                if (steal_cas_fail) {
                    stats.failed_cas.fetch_add(steal_cas_fail, std::memory_order_relaxed);
                }
                if (status == LockFreeWSDeque::StealStatus::kSuccess) {
                    stats.successful_steals.fetch_add(1, std::memory_order_relaxed);
                    break;
                }
                Task inbox_stolen = deques_[victim]->StealTop();
                if (inbox_stolen) {
                    stats.successful_steals.fetch_add(1, std::memory_order_relaxed);
                    task = std::move(inbox_stolen);
                    break;
                }
            }
        }

        if (task) {
            empty_rounds = 0;
            task();
            pending_tasks_.fetch_sub(1, std::memory_order_release);
            stats.completed.fetch_add(1, std::memory_order_relaxed);
            continue;
        }

        if (stopped_.load(std::memory_order_acquire) &&
            pending_tasks_.load(std::memory_order_acquire) == 0) {
            bool any_left = std::any_of(lf_deques_.begin(), lf_deques_.end(),
                                        [](const auto& d) { return !d->Empty(); }) ||
                            std::any_of(deques_.begin(), deques_.end(),
                                        [](const auto& d) { return !d->Empty(); });
            if (!any_left) break;
            continue;
        }

        if (++empty_rounds <= 16) {
            stats.idle_spins.fetch_add(1, std::memory_order_relaxed);
            std::this_thread::yield();
            continue;
        }

        std::unique_lock lock(park_mutex_);
        if (pending_tasks_.load(std::memory_order_acquire) > 0 ||
            stopped_.load(std::memory_order_acquire)) {
            continue;
        }
        waiting_workers_.fetch_add(1, std::memory_order_acq_rel);
        stats.park_count.fetch_add(1, std::memory_order_relaxed);
        park_cv_.wait_for(lock, std::chrono::microseconds(200), [this]() {
            return pending_tasks_.load(std::memory_order_acquire) > 0 ||
                   stopped_.load(std::memory_order_acquire);
        });
        waiting_workers_.fetch_sub(1, std::memory_order_acq_rel);
        empty_rounds = 0;
    }
}

size_t ThreadPool::QueueSize() const {
    if (mode_ == ScheduleMode::kLockFreeChaseLev) {
        size_t total = 0;
        for (const auto& d : lf_deques_) total += d->Size();
        for (const auto& d : deques_) total += d->Size();
        return total;
    }
    if (mode_ == ScheduleMode::kMutexWorkStealing) {
        size_t total = 0;
        for (const auto& d : deques_) total += d->Size();
        return total;
    }
    std::lock_guard<std::mutex> lock(global_queue_->mu);
    return global_queue_->queue.size();
}

ThreadPool::Stats ThreadPool::GetStats() const {
    Stats out;
    out.total_tasks_submitted = submitted_count_.load(std::memory_order_relaxed);
    for (size_t i = 0; i < num_threads_; ++i) {
        out.total_tasks_completed += worker_stats_[i].completed.load(std::memory_order_relaxed);
        out.local_pops += worker_stats_[i].local_pops.load(std::memory_order_relaxed);
        out.steal_attempts += worker_stats_[i].steal_attempts.load(std::memory_order_relaxed);
        out.successful_steals +=
                worker_stats_[i].successful_steals.load(std::memory_order_relaxed);
        out.failed_cas += worker_stats_[i].failed_cas.load(std::memory_order_relaxed);
        out.idle_spins += worker_stats_[i].idle_spins.load(std::memory_order_relaxed);
        out.park_count += worker_stats_[i].park_count.load(std::memory_order_relaxed);
    }
    return out;
}

} // namespace wstp
