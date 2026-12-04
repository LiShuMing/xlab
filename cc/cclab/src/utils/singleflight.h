#pragma once

#include <chrono>
#include <condition_variable>
#include <exception>
#include <memory>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <unordered_map>
#include <unordered_set>
#include <utility>

namespace cclab {

class ReentrantKeyError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

class WaitTimeoutError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

// In-process request coalescer (singleflight):
// - Concurrent requests for the same key share a single execution and result/exception.
// - No cache is retained after completion.
// - Waiter timeouts do not cancel or affect the leader or other waiters.
// - Same-thread recursive requests for an active key fail fast via ReentrantKeyError.
template <typename Key, typename T>
class SingleFlight {
    struct Call {
        std::mutex mu;
        std::condition_variable cv;
        bool done = false;
        std::optional<T> value;
        std::exception_ptr exc;
    };

    static std::unordered_set<Key>& ThreadActiveKeys() {
        thread_local std::unordered_set<Key> active;
        return active;
    }

    struct ActiveKeyGuard {
        const Key& key;
        explicit ActiveKeyGuard(const Key& k) : key(k) {
            ThreadActiveKeys().insert(key);
        }
        ~ActiveKeyGuard() {
            ThreadActiveKeys().erase(key);
        }
        ActiveKeyGuard(const ActiveKeyGuard&) = delete;
        ActiveKeyGuard& operator=(const ActiveKeyGuard&) = delete;
    };

public:
    template <typename Fn>
    T Do(const Key& key, Fn&& fn,
         std::optional<std::chrono::milliseconds> timeout = std::nullopt) {
        if (ThreadActiveKeys().contains(key)) {
            throw ReentrantKeyError("Recursive request detected for active key");
        }

        std::shared_ptr<Call> call;
        bool is_leader = false;
        {
            std::lock_guard<std::mutex> lk(mu_);
            if (auto it = inflight_.find(key); it != inflight_.end()) {
                call = it->second;
            } else {
                call = std::make_shared<Call>();
                inflight_.emplace(key, call);
                is_leader = true;
            }
        }

        if (!is_leader) {
            std::unique_lock<std::mutex> lk(call->mu);
            if (timeout.has_value()) {
                if (!call->cv.wait_for(lk, *timeout, [&] { return call->done; })) {
                    throw WaitTimeoutError("Timed out waiting for singleflight key");
                }
            } else {
                call->cv.wait(lk, [&] { return call->done; });
            }
            if (call->exc) {
                std::rethrow_exception(call->exc);
            }
            return *call->value;
        }

        ActiveKeyGuard key_guard(key);
        try {
            T result = std::forward<Fn>(fn)();
            {
                std::lock_guard<std::mutex> lk(call->mu);
                call->value.emplace(std::move(result));
                call->done = true;
            }
            call->cv.notify_all();
            EraseIfSame(key, call);
            return *call->value;
        } catch (...) {
            {
                std::lock_guard<std::mutex> lk(call->mu);
                call->exc = std::current_exception();
                call->done = true;
            }
            call->cv.notify_all();
            EraseIfSame(key, call);
            throw;
        }
    }

private:
    void EraseIfSame(const Key& key, const std::shared_ptr<Call>& call) {
        std::lock_guard<std::mutex> lk(mu_);
        if (auto it = inflight_.find(key); it != inflight_.end() && it->second == call) {
            inflight_.erase(it);
        }
    }

    std::mutex mu_;
    std::unordered_map<Key, std::shared_ptr<Call>> inflight_;
};

} // namespace cclab
