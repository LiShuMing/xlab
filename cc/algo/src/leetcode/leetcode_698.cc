#include <random>

#include "../include/fwd.h"
/**
698. Partition to K Equal Sum Subsets（划分为 k 个相等的子集）    难度：Medium

题意：给定只含正整数的数组 nums 和整数 k，判断能否把 nums 划分成 k 个非空子集，
      使每个子集的元素和都相等。
示例：nums = [4,3,2,3,5,2,1], k = 4 -> true   （4 | 3+1 | 2+2 | 5）
      nums = [1,2,3,4], k = 3            -> false （总和 10 不能被 3 整除）
约束：1 <= k <= nums.length <= 16；1 <= nums[i] <= 10^4
标签：回溯、剪枝

Approach：每个子集的和被固定为 target = sum / k，于是原问题等价于把元素逐个扔进
k 个容量为 target 的桶。按元素降序投放（大元素先落桶，最快触发"放不下"），
配合三条剪枝：
  1. 桶内已装和 + x > target 时跳过；
  2. 当前桶与上一个桶的已装和相同：两桶等价，只试第一个；
  3. x 放进空桶后回溯失败，则 x 放进任何其他空桶同样失败，直接 break。
正确性：剪枝 2、3 只排除"按对称性必然同结果"的分支，不排除任何可行解；
        元素按任意顺序投放都覆盖了所有划分方案，因此首个成功的分配即为答案。
复杂度：最坏 O(k^n)（每个元素最多 k 个去处），剪枝后远低于该上界；
        空间 O(n + k)（降序副本 + 桶数组），递归深度为 n。
*/
class Solution {
public:
    bool canPartitionKSubsets(vector<int>& nums, int k) {
        int n = nums.size();
        if (k < 1 || n < k) return false;  // 子集非空，元素个数少于 k 时无解

        long long sum = accumulate(nums.begin(), nums.end(), 0LL);
        if (sum % k != 0) return false;

        int target = (int)(sum / k);
        // 降序：单独拷一份，不修改调用方入参
        vector<int> elems(nums.begin(), nums.end());
        sort(elems.begin(), elems.end(), greater<int>());
        if (elems[0] > target) return false;  // 单个元素比桶容量还大

        vector<int> bucket_sums(k, 0);
        return FillBuckets(elems, bucket_sums, 0, target);
    }

private:
    // 把 elems[pos...] 依次放进 k 个桶，bucket_sums 记录每桶已装和
    bool FillBuckets(const vector<int>& elems, vector<int>& bucket_sums, int pos, int target) {
        if (pos == (int)elems.size()) return true;  // 全部元素都放完且无桶超容

        int x = elems[pos];
        int k = (int)bucket_sums.size();
        for (int b = 0; b < k; b++) {
            if (bucket_sums[b] + x > target) continue;
            // 已装和相同的桶互相等价，只试最左边的那个
            if (b > 0 && bucket_sums[b] == bucket_sums[b - 1]) continue;

            bucket_sums[b] += x;
            if (FillBuckets(elems, bucket_sums, pos + 1, target)) return true;
            bucket_sums[b] -= x;

            // 放进空桶都救不回来，说明 x 与任何剩余元素都凑不出 target
            if (bucket_sums[b] == 0) break;
        }
        return false;
    }
};

namespace {

constexpr int kRandomRounds = 800;
constexpr int kMaxRandomN = 7;
constexpr int kMaxRandomValue = 6;
constexpr int kMaxRandomK = 3;

// 独立参照实现：把每个元素分配给 k 个"带标签"的桶，除容量上界外不做任何剪枝
// （不排序、不利用桶的对称性），与主解的状态空间完全不同
bool AssignEach(const vector<int>& nums, vector<int>& bucket, int pos, int target) {
    if (pos == (int)nums.size()) {
        for (int s : bucket) {
            if (s != target) return false;
        }
        return true;
    }
    for (int b = 0; b < (int)bucket.size(); b++) {
        if (bucket[b] + nums[pos] > target) continue;
        bucket[b] += nums[pos];
        bool ok = AssignEach(nums, bucket, pos + 1, target);
        bucket[b] -= nums[pos];
        if (ok) return true;
    }
    return false;
}

bool BruteForce(const vector<int>& nums, int k) {
    int n = nums.size();
    if (k < 1 || n < k) return false;
    long long sum = accumulate(nums.begin(), nums.end(), 0LL);
    if (sum % k != 0) return false;
    vector<int> bucket(k, 0);
    return AssignEach(nums, bucket, 0, (int)(sum / k));
}

}  // namespace

int main() {
    Solution sol;
    int fail = 0;

    // anchor：题面样例或手算得到的期望值；cross_check：是否再与朴素穷举对拍
    auto check = [&](const char* name, const vector<int>& nums, int k, bool anchor,
                     bool cross_check) {
        vector<int> input = nums;
        bool got = sol.canPartitionKSubsets(input, k);
        bool ok = (got == anchor) && (input == nums);  // 不允许修改调用方入参
        if (cross_check && got != BruteForce(nums, k)) ok = false;
        if (!ok) fail++;
        cout << (ok ? "PASS " : "FAIL ") << name << " k=" << k
             << " -> " << (got ? "true" : "false") << endl;
    };

    check("sample1", {4, 3, 2, 3, 5, 2, 1}, 4, true, true);
    check("sample2", {1, 2, 3, 4}, 3, false, true);   // 总和 10 不是 3 的倍数
    check("sample3", {2, 2, 2, 2, 3, 4, 5}, 4, false, true);
    check("single", {1}, 1, true, true);
    check("all-ones", {1, 1, 1, 1}, 4, true, true);
    check("k-greater-than-n", {1, 1, 1}, 4, false, true);
    check("element-exceeds-target", {5, 1, 1, 1, 2}, 5, false, true);  // target = 2 < 5
    check("pair-wise", {2, 2, 1, 1}, 2, true, true);
    check("zero-sum-impossible", {1, 1, 1, 1, 1}, 2, false, true);
    check("16-same", vector<int>(16, 5), 8, true, false);  // 8 组 5+5；k^n 过大，跳过对拍

    // 随机对拍：主解（降序 + 桶对称剪枝）vs 朴素带标签穷举
    mt19937_64 rng(20261110);
    for (int r = 0; r < kRandomRounds && fail == 0; r++) {
        int n = 1 + (int)(rng() % kMaxRandomN);
        int k = 1 + (int)(rng() % std::min(n, kMaxRandomK));
        vector<int> nums(n);
        for (int& v : nums) v = 1 + (int)(rng() % kMaxRandomValue);

        vector<int> input = nums;
        bool got = sol.canPartitionKSubsets(input, k);
        bool want = BruteForce(nums, k);
        if (got != want || input != nums) {
            fail++;
            cout << "FAIL random n=" << n << " k=" << k << " nums=" << strJoin(nums, ",")
                 << " want=" << (want ? "true" : "false") << " got=" << (got ? "true" : "false")
                 << endl;
        }
    }

    cout << (fail == 0 ? "all checks passed" : "checks failed") << endl;
    return fail == 0 ? 0 : 1;
}
