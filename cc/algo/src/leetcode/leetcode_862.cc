#include <random> // fwd.h 没有带入随机数设施，对拍需要

#include "../include/fwd.h"

/**
LC 862. Shortest Subarray with Sum at Least K（和至少为 K 的最短子数组）

难度：Hard

给定整数数组 nums（可含负数）与正整数 k，返回和 >= k 的最短非空子数组长度，
不存在则返回 -1。

示例：
  nums = [1],                k = 1   -> 1
  nums = [1, 2],             k = 4   -> -1
  nums = [2, -1, 2],         k = 3   -> 3
  nums = [84, -37, 32, 40, 95], k = 167 -> 3

约束：1 <= nums.length <= 1e5，-1e5 <= nums[i] <= 1e5，1 <= k <= 1e9

标签：前缀和、单调队列、双端队列

思路
----
1. 前缀和。令 pre[i] = nums[0] + ... + nums[i-1]，则
   nums[j..i-1] 的和 = pre[i] - pre[j]。问题变成找一对 j < i，
   满足 pre[i] - pre[j] >= k，且 i - j 最小。

2. 为什么不能滑窗。nums 含负数，右扩不一定让和变大，左缩不一定让和变小，
   双指针赖以推进的单调性不存在。反例 nums = [2, -1, 2] 取 k = 3：
   窗口 [0,3) 和为 3，但再纳进一个负数后和会掉下去。

3. 单调队列。维护一张「候选起点」的下标表，表内 pre 值严格递增。
   对每个 i 依次做两件事：
   规则一：若 pre[i] - pre[front] >= k，则 front 是一个合法起点。
           记录 i - front 之后把它永久弹出——对任何未来的 i' > i，
           用同一个 front 算出的长度只会更长，它的价值已经用尽。
   规则二：入队前把所有 pre[back] >= pre[i] 的队尾弹掉。
           对任何未来的 i'，用 i 比用 back 既更短（i 更靠后），
           又不更难满足（pre[i] 更小），back 被完全支配。

   两条规则合起来说明：队列就是候选起点的帕累托前沿，
   下标递增、前缀和也递增，中间被支配的候选全部剔除。

复杂度：时间 O(n)，每个下标进出队列各至多一次；空间 O(n)。

坑：pre 最大可达 1e5 * 1e5 = 1e10，必须用 long long，
用 int 会静默回绕成负数，答案错但不报错。
 */

class Solution {
public:
    int shortestSubarray(vector<int>& nums, int k) {
        const int n = static_cast<int>(nums.size());
        vector<long long> pre(n + 1, 0);
        for (int i = 0; i < n; ++i) {
            pre[i + 1] = pre[i] + nums[i];
        }

        int best = n + 1;
        deque<int> cand; // 候选起点的下标，保证 pre[cand] 严格递增
        cand.push_back(0);
        for (int i = 1; i <= n; ++i) {
            // 规则一：队首能结算就结算，结算完永久出队。
            // 必须用 while：队列里靠后的候选也可能满足，且给出更短的长度。
            while (!cand.empty() && pre[i] - pre[cand.front()] >= k) {
                best = min(best, i - cand.front());
                cand.pop_front();
            }
            // 规则二：i 又新又小，队尾被支配。
            // 顺序不能与规则一互换，否则 i 会先把自己塞进队列再参与结算。
            while (!cand.empty() && pre[cand.back()] >= pre[i]) {
                cand.pop_back();
            }
            cand.push_back(i);
        }
        return best <= n ? best : -1;
    }
};

namespace {

// O(n^2) 暴力，语义与题目逐字对应，只用于小规模对拍。
// 注意它同样需要 long long 前缀和，否则对拍本身就会错。
int BruteForce(const vector<int>& nums, int k) {
    const int n = static_cast<int>(nums.size());
    vector<long long> pre(n + 1, 0);
    for (int i = 0; i < n; ++i) {
        pre[i + 1] = pre[i] + nums[i];
    }
    int best = n + 1;
    for (int i = 0; i < n; ++i) {
        for (int j = i + 1; j <= n; ++j) {
            if (pre[j] - pre[i] >= k) {
                best = min(best, j - i);
            }
        }
    }
    return best <= n ? best : -1;
}

} // namespace

int main() {
    int failures = 0;
    const auto expect = [&failures](bool ok, const std::string& label) {
        std::cout << (ok ? "PASS" : "FAIL") << "  " << label << "\n";
        if (!ok) {
            ++failures;
        }
    };

    Solution solution;

    {
        std::cout << "[case 1] 官方样例\n";
        {
            vector<int> nums = {1};
            expect(solution.shortestSubarray(nums, 1) == 1, "[1], k=1 -> 1");
        }
        {
            vector<int> nums = {1, 2};
            expect(solution.shortestSubarray(nums, 4) == -1, "[1,2], k=4 -> -1");
        }
        {
            vector<int> nums = {2, -1, 2};
            expect(solution.shortestSubarray(nums, 3) == 3, "[2,-1,2], k=3 -> 3");
        }
        {
            vector<int> nums = {84, -37, 32, 40, 95};
            expect(solution.shortestSubarray(nums, 167) == 3, "[84,-37,32,40,95], k=167 -> 3");
        }
        std::cout << "\n";
    }

    {
        std::cout << "[case 2] 边界：单元素、全负、负数抵消后刚好够\n";
        {
            vector<int> nums = {5};
            expect(solution.shortestSubarray(nums, 5) == 1, "单元素恰好等于 k -> 1");
        }
        {
            vector<int> nums = {1, 2, 3};
            expect(solution.shortestSubarray(nums, 100) == -1, "总和不足 k -> -1");
        }
        {
            vector<int> nums = {-1, -2, -3};
            expect(solution.shortestSubarray(nums, 1) == -1, "全负数 -> -1");
        }
        {
            vector<int> nums = {10, -5, -5, 3, 3};
            // 后两个 3 加起来 6 不够 k=10，必须整段；整段和 6 也不够，故无解
            expect(solution.shortestSubarray(nums, 10) == 1, "首元素自己就够 k -> 1");
        }
        {
            vector<int> nums = {2, -1, 1, 1, 1};
            // [0,4) 和 4，但 [2,5) 和 3 更短；k=3 时答案是 3
            expect(solution.shortestSubarray(nums, 3) == 3, "跳过前缀的负数后更短 -> 3");
        }
        std::cout << "\n";
    }

    {
        std::cout << "[case 3] 随机对拍：单调队列 vs O(n^2) 暴力\n";
        std::mt19937 rng(20261113);
        std::uniform_int_distribution<int> len_dist(1, 40);
        std::uniform_int_distribution<int> val_dist(-20, 20);
        std::uniform_int_distribution<int> k_dist(1, 60);
        constexpr int kTrials = 5000;

        int mismatches = 0;
        for (int trial = 0; trial < kTrials && mismatches < 3; ++trial) {
            const int n = len_dist(rng);
            vector<int> nums(n);
            for (int& value : nums) {
                value = val_dist(rng);
            }
            const int k = k_dist(rng);
            const int fast_ans = solution.shortestSubarray(nums, k);
            const int slow_ans = BruteForce(nums, k);
            if (fast_ans != slow_ans) {
                ++mismatches;
                std::cout << "FAIL  nums = [";
                for (size_t i = 0; i < nums.size(); ++i) {
                    std::cout << (i == 0 ? "" : ", ") << nums[i];
                }
                std::cout << "], k = " << k << " -> 快解 " << fast_ans << "，暴力 " << slow_ans
                          << "\n";
            }
        }
        expect(mismatches == 0, std::to_string(kTrials) + " 组随机小规模与暴力解一致");
        std::cout << "\n";
    }

    {
        std::cout << "[case 4] 规模上限：O(n) 能否扛住 1e5\n";
        // 全 1 且 k = n：队列在整个过程中都不收缩，是单调队列的最坏形态；
        // 若实现退化为 O(n^2)，这里会直接超时。
        constexpr int kBig = 100000;
        vector<int> nums(kBig, 1);
        const auto start = std::chrono::steady_clock::now();
        const int ans = solution.shortestSubarray(nums, kBig);
        const auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
                                     std::chrono::steady_clock::now() - start)
                                     .count();
        expect(ans == kBig, "n=1e5 全 1、k=1e5 -> 应返回 1e5");
        expect(elapsed < 100, "最坏形态耗时 " + std::to_string(elapsed) + "ms，应小于 100ms");
        std::cout << "\n";
    }

    if (failures == 0) {
        std::cout << "leetcode_862.cc: all checks passed\n";
        return 0;
    }
    std::cout << "leetcode_862.cc: " << failures << " check(s) failed\n";
    return 1;
}
