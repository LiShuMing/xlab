#include <gtest/gtest.h>

#include <algorithm>
#include <cstdint>
#include <optional>
#include <random>
#include <stdexcept>
#include <unordered_set>
#include <vector>

#include "utils/window_sum.h"

namespace {

using cclab::MaxSumFixedWindow;
using cclab::MaxSumFixedWindowAtMostMTypes;
using cclab::MaxSumVarWindowAtMostMTypes;
using cclab::MaxSumVarWindowNonNegative;

std::optional<int64_t> BruteFixed(const std::vector<int64_t>& nums, const std::vector<int>& types,
                                  int k, int m) {
    if (k <= 0 || static_cast<size_t>(k) > nums.size() || m <= 0) {
        return std::nullopt;
    }
    std::optional<int64_t> best;
    const size_t k_size = static_cast<size_t>(k);
    for (size_t i = 0; i + k_size <= nums.size(); ++i) {
        std::unordered_set<int> seen;
        int64_t sum = 0;
        for (size_t j = i; j < i + k_size; ++j) {
            seen.insert(types[j]);
            sum += nums[j];
        }
        if (static_cast<int>(seen.size()) <= m && (!best.has_value() || sum > *best)) {
            best = sum;
        }
    }
    return best;
}

std::optional<int64_t> BruteVar(const std::vector<int64_t>& nums, const std::vector<int>& types,
                                int m, bool allow_empty = false) {
    std::optional<int64_t> best = allow_empty ? std::optional<int64_t>(0) : std::nullopt;
    if (m <= 0) {
        return best;
    }
    for (size_t i = 0; i < nums.size(); ++i) {
        std::unordered_set<int> seen;
        int64_t sum = 0;
        for (size_t j = i; j < nums.size(); ++j) {
            seen.insert(types[j]);
            if (static_cast<int>(seen.size()) > m) {
                break;
            }
            sum += nums[j];
            if (!best.has_value() || sum > *best) {
                best = sum;
            }
        }
    }
    return best;
}

TEST(WindowSumTest, FixedWindowEdgeCases) {
    EXPECT_EQ(MaxSumFixedWindow({}, 3), std::nullopt);
    EXPECT_EQ(MaxSumFixedWindow({1, 2}, 3), std::nullopt);
    EXPECT_EQ(MaxSumFixedWindow({1, 2}, 0), std::nullopt);
    EXPECT_EQ(MaxSumFixedWindow({-5, -2, -8, -1}, 2), -7);
    EXPECT_EQ(MaxSumFixedWindow({2, 1, 5, 1, 3, 2}, 3), 9);
}

TEST(WindowSumTest, FixedWindowAtMostMTypesEdgeCases) {
    EXPECT_EQ(MaxSumFixedWindowAtMostMTypes<int>({1, 2, 3}, {1, 2, 3}, 2, 1), std::nullopt);
    EXPECT_EQ(MaxSumFixedWindowAtMostMTypes<int>({1, 2, 3}, {1, 2, 3}, 2, 0), std::nullopt);
    EXPECT_EQ(MaxSumFixedWindowAtMostMTypes<int>({-3, -1, -2, -4}, {1, 1, 2, 2}, 2, 1), -4);
    EXPECT_THROW(MaxSumFixedWindowAtMostMTypes<int>({1, 2}, {1}, 1, 1), std::invalid_argument);
}

TEST(WindowSumTest, VarWindowWithNegativesAndAllNegatives) {
    EXPECT_EQ(MaxSumVarWindowAtMostMTypes<int>({-5, 4}, {1, 1}, 1), 4);
    EXPECT_EQ(MaxSumVarWindowAtMostMTypes<int>({-5, -2, -8}, {1, 2, 1}, 1), -2);
    EXPECT_EQ(MaxSumVarWindowAtMostMTypes<int>({-5, -2, -8}, {1, 2, 1}, 1, true), 0);
    EXPECT_EQ(MaxSumVarWindowAtMostMTypes<int>({1, 2}, {1, 1}, 0), std::nullopt);
    EXPECT_THROW(MaxSumVarWindowNonNegative<int>({-5, 4}, {1, 1}, 1), std::invalid_argument);
}

TEST(WindowSumTest, RandomizedCrossCheckAgainstBruteForce) {
    std::mt19937 rng(2026);
    for (int iter = 0; iter < 200; ++iter) {
        const size_t n = std::uniform_int_distribution<size_t>(0, 25)(rng);
        std::vector<int64_t> nums(n);
        std::vector<int64_t> non_neg(n);
        std::vector<int> types(n);
        for (size_t i = 0; i < n; ++i) {
            nums[i] = std::uniform_int_distribution<int64_t>(-10, 10)(rng);
            non_neg[i] = std::abs(nums[i]);
            types[i] = std::uniform_int_distribution<int>(1, 5)(rng);
        }
        const int k = std::uniform_int_distribution<int>(0, static_cast<int>(n) + 2)(rng);
        const int m = std::uniform_int_distribution<int>(0, 6)(rng);

        EXPECT_EQ(MaxSumFixedWindowAtMostMTypes(nums, types, k, m), BruteFixed(nums, types, k, m));
        EXPECT_EQ(MaxSumVarWindowAtMostMTypes(nums, types, m), BruteVar(nums, types, m));
        EXPECT_EQ(MaxSumVarWindowAtMostMTypes(nums, types, m, true),
                  BruteVar(nums, types, m, true));
        EXPECT_EQ(MaxSumVarWindowNonNegative(non_neg, types, m), BruteVar(non_neg, types, m));
    }
}

} // namespace
