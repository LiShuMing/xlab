#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <optional>
#include <stdexcept>
#include <unordered_map>
#include <vector>

namespace cclab {

// Fixed-length window max sum of size k (handles negative numbers).
// Returns std::nullopt when k <= 0 or k > nums.size().
inline std::optional<int64_t> MaxSumFixedWindow(const std::vector<int64_t>& nums, int k) {
    if (k <= 0 || static_cast<size_t>(k) > nums.size()) {
        return std::nullopt;
    }

    int64_t window_sum = 0;
    for (int i = 0; i < k; ++i) {
        window_sum += nums[static_cast<size_t>(i)];
    }

    int64_t best = window_sum;
    for (size_t i = static_cast<size_t>(k); i < nums.size(); ++i) {
        window_sum += nums[i] - nums[i - static_cast<size_t>(k)];
        best = std::max(best, window_sum);
    }
    return best;
}

// Fixed-length window max sum of size k with at most m distinct types.
// Returns std::nullopt when no valid window exists.
template <typename TypeTag>
std::optional<int64_t> MaxSumFixedWindowAtMostMTypes(const std::vector<int64_t>& nums,
                                                     const std::vector<TypeTag>& types, int k,
                                                     int m) {
    if (nums.size() != types.size()) {
        throw std::invalid_argument("nums and types must have the same length");
    }
    if (k <= 0 || static_cast<size_t>(k) > nums.size() || m <= 0) {
        return std::nullopt;
    }

    std::unordered_map<TypeTag, int> counts;
    int distinct = 0;
    int64_t window_sum = 0;
    std::optional<int64_t> best;

    const size_t k_size = static_cast<size_t>(k);
    for (size_t i = 0; i < nums.size(); ++i) {
        window_sum += nums[i];
        if (++counts[types[i]] == 1) {
            ++distinct;
        }

        if (i >= k_size) {
            const size_t out_idx = i - k_size;
            window_sum -= nums[out_idx];
            auto it = counts.find(types[out_idx]);
            if (--(it->second) == 0) {
                counts.erase(it);
                --distinct;
            }
        }

        if (i >= k_size - 1 && distinct <= m) {
            if (!best.has_value() || window_sum > *best) {
                best = window_sum;
            }
        }
    }
    return best;
}

// Variable-length window max sum with at most m distinct types for non-negative nums.
// O(n) time, O(min(n, distinct_types)) space. Throws if any element is negative.
template <typename TypeTag>
std::optional<int64_t> MaxSumVarWindowNonNegative(const std::vector<int64_t>& nums,
                                                  const std::vector<TypeTag>& types, int m,
                                                  bool allow_empty = false) {
    if (nums.size() != types.size()) {
        throw std::invalid_argument("nums and types must have the same length");
    }
    if (m <= 0 || nums.empty()) {
        return allow_empty ? std::optional<int64_t>(0) : std::nullopt;
    }

    std::unordered_map<TypeTag, int> counts;
    int distinct = 0;
    size_t left = 0;
    int64_t window_sum = 0;
    std::optional<int64_t> best = allow_empty ? std::optional<int64_t>(0) : std::nullopt;

    for (size_t right = 0; right < nums.size(); ++right) {
        if (nums[right] < 0) {
            throw std::invalid_argument(
                    "MaxSumVarWindowNonNegative requires non-negative elements");
        }
        window_sum += nums[right];
        if (++counts[types[right]] == 1) {
            ++distinct;
        }

        while (distinct > m) {
            window_sum -= nums[left];
            auto it = counts.find(types[left]);
            if (--(it->second) == 0) {
                counts.erase(it);
                --distinct;
            }
            ++left;
        }

        if (left <= right && (!best.has_value() || window_sum > *best)) {
            best = window_sum;
        }
    }
    return best;
}

// Variable-length window max sum with at most m distinct types (general nums,
// supports negative numbers). Uses two pointers for the leftmost valid bound +
// prefix sums + monotonic increasing deque in O(n) time and O(n) space.
template <typename TypeTag>
std::optional<int64_t> MaxSumVarWindowAtMostMTypes(const std::vector<int64_t>& nums,
                                                   const std::vector<TypeTag>& types, int m,
                                                   bool allow_empty = false) {
    if (nums.size() != types.size()) {
        throw std::invalid_argument("nums and types must have the same length");
    }
    if (m <= 0 || nums.empty()) {
        return allow_empty ? std::optional<int64_t>(0) : std::nullopt;
    }

    std::unordered_map<TypeTag, int> counts;
    int distinct = 0;
    size_t left = 0;

    std::vector<int64_t> prefix(nums.size() + 1, 0);
    std::deque<size_t> dq;
    std::optional<int64_t> best = allow_empty ? std::optional<int64_t>(0) : std::nullopt;

    for (size_t right = 0; right < nums.size(); ++right) {
        prefix[right + 1] = prefix[right] + nums[right];

        if (++counts[types[right]] == 1) {
            ++distinct;
        }
        while (distinct > m) {
            auto it = counts.find(types[left]);
            if (--(it->second) == 0) {
                counts.erase(it);
                --distinct;
            }
            ++left;
        }

        while (!dq.empty() && prefix[dq.back()] >= prefix[right]) {
            dq.pop_back();
        }
        dq.push_back(right);

        while (!dq.empty() && dq.front() < left) {
            dq.pop_front();
        }

        if (!dq.empty()) {
            const int64_t cand = prefix[right + 1] - prefix[dq.front()];
            if (!best.has_value() || cand > *best) {
                best = cand;
            }
        }
    }
    return best;
}

} // namespace cclab
