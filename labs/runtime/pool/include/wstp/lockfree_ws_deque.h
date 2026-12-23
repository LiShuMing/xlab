#ifndef WSTP_LOCKFREE_WS_DEQUE_H_
#define WSTP_LOCKFREE_WS_DEQUE_H_

#include <atomic>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <memory>
#include <stdexcept>
#include <utility>
#include <vector>

#include "wstp/cache_padding.h"
#include "wstp/task.h"

namespace wstp {

// Lock-free Chase-Lev work-stealing deque (Chase & Lev 2005; Le et al. PPoPP 2013 memory orders).
//
// Ownership invariants:
//   - PushBottom / PopBottom MUST only be called by the single owning worker thread.
//   - StealTop may be called concurrently by any number of thief threads.
//   - Grown circular buffers are retained in `retired_` until destruction so concurrent thieves
//     never suffer use-after-free when reading an older array pointer.
class LockFreeWSDeque {
public:
    enum class StealStatus { kSuccess, kEmpty, kAbort };

    explicit LockFreeWSDeque(size_t initial_capacity = 1024) {
        if (initial_capacity == 0 || (initial_capacity & (initial_capacity - 1)) != 0) {
            throw std::invalid_argument("deque capacity must be a nonzero power of 2");
        }
        auto arr = std::make_unique<CircularArray>(initial_capacity);
        array_.store(arr.release(), std::memory_order_relaxed);
    }

    ~LockFreeWSDeque() {
        // Drain any remaining unexecuted task pointers on destruction.
        int64_t t = top_.load(std::memory_order_relaxed);
        int64_t b = bottom_.load(std::memory_order_relaxed);
        CircularArray* arr = array_.load(std::memory_order_relaxed);
        for (int64_t i = t; i < b; ++i) {
            delete arr->Get(i);
        }
        delete arr;
        for (CircularArray* old : retired_) {
            delete old;
        }
    }

    LockFreeWSDeque(const LockFreeWSDeque&) = delete;
    LockFreeWSDeque& operator=(const LockFreeWSDeque&) = delete;

    // Owner thread only (LIFO push).
    void PushBottom(Task task) {
        int64_t b = bottom_.load(std::memory_order_relaxed);
        int64_t t = top_.load(std::memory_order_acquire);
        CircularArray* arr = array_.load(std::memory_order_relaxed);
        if (b - t >= static_cast<int64_t>(arr->capacity) - 1) {
            arr = Grow(arr, t, b);
        }
        auto ptr = std::make_unique<Task>(std::move(task));
        arr->Put(b, ptr.release());
        bottom_.store(b + 1, std::memory_order_release);
    }

    // Owner thread only (LIFO pop). Returns empty Task if empty or lost race to a thief.
    Task PopBottom(size_t* cas_failures = nullptr) {
        int64_t b = bottom_.load(std::memory_order_relaxed) - 1;
        CircularArray* arr = array_.load(std::memory_order_relaxed);
        bottom_.store(b, std::memory_order_relaxed);
        std::atomic_thread_fence(std::memory_order_seq_cst);
        int64_t t = top_.load(std::memory_order_relaxed);
        Task result;
        if (t <= b) {
            Task* ptr = arr->Get(b);
            if (t == b) {
                if (!top_.compare_exchange_strong(t, t + 1, std::memory_order_seq_cst,
                                                  std::memory_order_relaxed)) {
                    if (cas_failures) ++(*cas_failures);
                    ptr = nullptr;
                }
                bottom_.store(b + 1, std::memory_order_relaxed);
            }
            if (ptr != nullptr) {
                std::unique_ptr<Task> owned(ptr);
                result = std::move(*owned);
            }
        } else {
            bottom_.store(b + 1, std::memory_order_relaxed);
        }
        return result;
    }

    // Any thief thread (FIFO steal). Distinguishes empty vs CAS contention abort.
    StealStatus StealTop(Task& out, size_t* cas_failures = nullptr) {
        int64_t t = top_.load(std::memory_order_acquire);
        std::atomic_thread_fence(std::memory_order_seq_cst);
        int64_t b = bottom_.load(std::memory_order_acquire);
        if (t < b) {
            CircularArray* arr = array_.load(std::memory_order_acquire);
            Task* ptr = arr->Get(t);
            if (!top_.compare_exchange_strong(t, t + 1, std::memory_order_seq_cst,
                                              std::memory_order_relaxed)) {
                if (cas_failures) ++(*cas_failures);
                return StealStatus::kAbort;
            }
            std::unique_ptr<Task> owned(ptr);
            out = std::move(*owned);
            return StealStatus::kSuccess;
        }
        return StealStatus::kEmpty;
    }

    bool Empty() const { return Size() == 0; }

    // Read bottom_ before top_ separated by a seq_cst fence: because top_ only moves
    // forward monotonically, b - t can never inflate across preemption windows.
    size_t Size() const {
        int64_t b = bottom_.load(std::memory_order_acquire);
        std::atomic_thread_fence(std::memory_order_seq_cst);
        int64_t t = top_.load(std::memory_order_acquire);
        return b > t ? static_cast<size_t>(b - t) : 0;
    }

private:
    struct CircularArray {
        size_t capacity;
        size_t mask;
        std::unique_ptr<std::atomic<Task*>[]> buffer;

        explicit CircularArray(size_t cap)
                : capacity(cap),
                  mask(cap - 1),
                  buffer(std::make_unique<std::atomic<Task*>[]>(cap)) {
            for (size_t i = 0; i < cap; ++i) {
                buffer[i].store(nullptr, std::memory_order_relaxed);
            }
        }

        void Put(int64_t index, Task* val) {
            buffer[static_cast<size_t>(index) & mask].store(val, std::memory_order_release);
        }

        Task* Get(int64_t index) const {
            return buffer[static_cast<size_t>(index) & mask].load(std::memory_order_acquire);
        }
    };

    CircularArray* Grow(CircularArray* old, int64_t top, int64_t bottom) {
        if (old->capacity > std::numeric_limits<size_t>::max() / 2 ||
            old->capacity > static_cast<size_t>(std::numeric_limits<int64_t>::max()) / 2) {
            throw std::length_error("deque capacity overflow");
        }
        auto grown = std::make_unique<CircularArray>(old->capacity * 2);
        for (int64_t i = top; i < bottom; ++i) {
            grown->Put(i, old->Get(i));
        }
        retired_.push_back(old);
        CircularArray* raw = grown.release();
        array_.store(raw, std::memory_order_release);
        return raw;
    }

    // Separate top_ and bottom_ onto distinct cache lines to avoid owner/thief false sharing.
    WSTP_CACHELINE_ALIGN std::atomic<int64_t> top_ {0};
    WSTP_CACHELINE_ALIGN std::atomic<int64_t> bottom_ {0};
    WSTP_CACHELINE_ALIGN std::atomic<CircularArray*> array_ {nullptr};
    std::vector<CircularArray*> retired_;
};

} // namespace wstp

#endif // WSTP_LOCKFREE_WS_DEQUE_H_
