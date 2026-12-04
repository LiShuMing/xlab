#include "../include/fwd.h"
#include <random>  // fwd.h 没有带入随机数设施，对拍需要

/**
1．编程：按字节授予额度的 FIFO 调度器｜中高，25 分钟，20 分

实现单线程资源额度管理器，总预算为 B：
request(id, bytes) → GRANTED / WAITING / TOO_LARGE
cancel(id)         → 是否成功取消等待请求
release(id)        → 是否成功释放已授予额度
约束：
- 请求 ID 全局唯一，权重大于零。
- 严格 FIFO：队首放不下时，后续请求不能越过。
- 取消只作用于等待请求；已授予额度必须通过 release 释放。
- 重复释放不能增加可用额度。
- 授予等待请求时，生成通知事件。
例子：`B=10`，A 请求 7、B 请求 6、C 请求 2。A 获准，B、C 等待；释放 A 后，B、C 均获准。

目标：索引查找、删除为均摊 O(1)；一次操作额外授予 k 个请求时，总处理为 O(k+1)；空间与当前活跃请求数成正比。

追问：
1. 如何支持取消队列中间的请求？
2. 严格 FIFO 的队首阻塞有什么代价？换成可越过策略后怎样防止饥饿？
3. 额度依据估计内存授予，实际占用超出时，这个机制还能保证什么？
必测：超预算请求、取消队首、重复释放、恰好用满、释放未知 ID、长期运行。

对应经历：Query Queue、资源调度、执行期内存管理

实现说明
--------
直觉：等待队列是一条双向链表，再用一张哈希表把 id 映射到链表迭代器，
"按 id 找位置"就从线性扫描的 O(n) 降到 O(1)。链表节点只在出队时销毁，
且销毁与哈希表条目删除同时发生，所以树里的迭代器不会悬空。

  waiting_（FIFO，front 是最早的请求）
  ┌──────┬──────┬──────┐
  │  A   │  B   │  C   │     链表：O(1) 头删
  └──────┴──────┴──────┘
     ↑      ↑      ↑
  waiting_index_: id -> iterator，O(1) 定位到任意位置的请求

不变量（每次操作后都必须成立，自验证里逐步检查）：
  I1  0 <= available_ <= budget_
  I2  available_ + 已授予额度之和 == budget_   等待中的请求不占额度
  I3  等待队列非空时，队首一定放不下             否则说明漏了 Drain
  I4  同一个 id 不会同时出现在等待队列与已授予集合里

复杂度：
  Request  O(1) 摊还；可能触发 k 次授予，合计 O(k+1)
  Cancel   O(1) 定位 + O(1) 链表删除；可能触发 Drain，合计 O(k+1)
  Release  O(1) 哈希查找 + Drain，合计 O(k+1)
  空间     O(当前活跃请求数)

为什么 TOO_LARGE 优先于入队：单条请求超过总预算时它永远等不到，
若排进队列就会永久堵住队首，让后面所有更小的请求一起饿死。
这是"语义上不可能被满足"，不归 FIFO 裁决，所以直接拒绝且不入队。
 */

// 一次 Request 的结果。独立成文件级枚举，参照实现与主实现共用同一套取值。
enum class GrantStatus { kGranted, kWaiting, kTooLarge };

// 等待队列里的一条请求。等待中的请求不占用额度。
struct PendingRequest {
    int id;
    long long bytes;
};

class QuotaScheduler {
public:
    explicit QuotaScheduler(long long budget) : budget_(budget), available_(budget) {}

    // 新请求入场：只有队列为空、且额度立刻够，才算 GRANTED；
    // 否则一律排队，哪怕它比队首小。
    GrantStatus Request(int id, long long bytes);

    // 只作用于仍在等待的请求。已授予的必须走 Release。
    bool Cancel(int id);

    // 只作用于已授予的请求。未知 id 与重复释放都返回 false，且不改账面。
    bool Release(int id);

    long long budget() const { return budget_; }
    long long available() const { return available_; }
    const std::vector<int>& notifications() const { return notifications_; }

    // 只读视图，供自验证比对使用。
    std::vector<int> WaitingIds() const;
    std::vector<int> GrantedIds() const;
    long long GrantedBytes() const;
    long long NextWaitingBytes() const;  // 队列为空时返回 -1

private:
    // 队首只要还放得下就连续授予，每授予一个请求追加一条通知。
    void Drain();

    long long budget_;
    long long available_;
    std::list<PendingRequest> waiting_;
    std::unordered_map<int, std::list<PendingRequest>::iterator> waiting_index_;
    std::unordered_map<int, long long> granted_;
    std::vector<int> notifications_;
};

GrantStatus QuotaScheduler::Request(int id, long long bytes) {
    // 前置条件（题面保证）：id 全局唯一、bytes > 0。这里不做运行期校验。
    if (bytes > budget_) {
        return GrantStatus::kTooLarge;
    }
    if (waiting_.empty() && bytes <= available_) {
        available_ -= bytes;
        granted_[id] = bytes;
        return GrantStatus::kGranted;
    }
    // 严格 FIFO：队列非空时，即使当前额度够，新请求也不许越过队首。
    waiting_.push_back(PendingRequest{id, bytes});
    waiting_index_[id] = std::prev(waiting_.end());
    return GrantStatus::kWaiting;
}

bool QuotaScheduler::Cancel(int id) {
    auto index = waiting_index_.find(id);
    if (index == waiting_index_.end()) {
        return false;  // 已授予，或从未出现过的 id
    }
    waiting_.erase(index->second);
    waiting_index_.erase(index);
    // 队首被抽走后，原本排在后面的小请求可能立刻放得下。
    // 队首仍然放不下时 Drain 第一次判断就返回，代价是 O(1)，所以这里不必特判。
    Drain();
    return true;
}

bool QuotaScheduler::Release(int id) {
    auto granted = granted_.find(id);
    if (granted == granted_.end()) {
        return false;  // 未知 id，或同一条请求被重复释放
    }
    available_ += granted->second;
    granted_.erase(granted);
    Drain();
    return true;
}

void QuotaScheduler::Drain() {
    while (!waiting_.empty() && waiting_.front().bytes <= available_) {
        const PendingRequest head = waiting_.front();
        waiting_.pop_front();
        waiting_index_.erase(head.id);
        available_ -= head.bytes;
        granted_[head.id] = head.bytes;
        notifications_.push_back(head.id);
    }
}

std::vector<int> QuotaScheduler::WaitingIds() const {
    std::vector<int> ids;
    ids.reserve(waiting_.size());
    for (const PendingRequest& request : waiting_) {
        ids.push_back(request.id);
    }
    return ids;  // 保持 FIFO 顺序，对拍时要比较的正是这个顺序
}

std::vector<int> QuotaScheduler::GrantedIds() const {
    std::vector<int> ids;
    ids.reserve(granted_.size());
    for (const auto& entry : granted_) {
        ids.push_back(entry.first);
    }
    std::sort(ids.begin(), ids.end());  // 哈希表无序，排序后便于比对
    return ids;
}

long long QuotaScheduler::GrantedBytes() const {
    long long total = 0;
    for (const auto& entry : granted_) {
        total += entry.second;
    }
    return total;
}

long long QuotaScheduler::NextWaitingBytes() const {
    if (waiting_.empty()) {
        return -1;
    }
    return waiting_.front().bytes;
}

namespace {

constexpr long long kRandomBudget = 10;
constexpr int kRandomOperations = 20000;
constexpr int kRandomMaxBytes = 12;
constexpr int kRandomMaxId = 4000;

// 参照实现：故意用顺序表 + 线性扫描，只求语义朴素，不追求复杂度。
// 它和主实现共用容器之外的每一步判断，用来暴露索引维护与顺序维护上的错误。
class BruteForceQuota {
public:
    explicit BruteForceQuota(long long budget) : budget_(budget), available_(budget) {}

    GrantStatus Request(int id, long long bytes) {
        if (bytes > budget_) {
            return GrantStatus::kTooLarge;
        }
        if (pending_.empty() && bytes <= available_) {
            available_ -= bytes;
            granted_[id] = bytes;
            return GrantStatus::kGranted;
        }
        pending_.push_back(PendingRequest{id, bytes});
        return GrantStatus::kWaiting;
    }

    bool Cancel(int id) {
        for (size_t i = 0; i < pending_.size(); ++i) {
            if (pending_[i].id == id) {
                pending_.erase(pending_.begin() + static_cast<std::ptrdiff_t>(i));
                Drain();
                return true;
            }
        }
        return false;
    }

    bool Release(int id) {
        auto granted = granted_.find(id);
        if (granted == granted_.end()) {
            return false;
        }
        available_ += granted->second;
        granted_.erase(granted);
        Drain();
        return true;
    }

    long long budget() const { return budget_; }
    long long available() const { return available_; }
    const std::vector<int>& notifications() const { return notifications_; }

    std::vector<int> WaitingIds() const {
        std::vector<int> ids;
        ids.reserve(pending_.size());
        for (const PendingRequest& request : pending_) {
            ids.push_back(request.id);
        }
        return ids;
    }

    std::vector<int> GrantedIds() const {
        std::vector<int> ids;
        ids.reserve(granted_.size());
        for (const auto& entry : granted_) {
            ids.push_back(entry.first);
        }
        std::sort(ids.begin(), ids.end());
        return ids;
    }

private:
    void Drain() {
        while (!pending_.empty() && pending_.front().bytes <= available_) {
            const PendingRequest head = pending_.front();
            pending_.erase(pending_.begin());
            available_ -= head.bytes;
            granted_[head.id] = head.bytes;
            notifications_.push_back(head.id);
        }
    }

    long long budget_;
    long long available_;
    std::vector<PendingRequest> pending_;
    std::unordered_map<int, long long> granted_;
    std::vector<int> notifications_;
};

std::string ToString(GrantStatus status) {
    switch (status) {
        case GrantStatus::kGranted:
            return "GRANTED";
        case GrantStatus::kWaiting:
            return "WAITING";
        case GrantStatus::kTooLarge:
            return "TOO_LARGE";
    }
    return "UNKNOWN";
}

std::string JoinIds(const std::vector<int>& ids) {
    std::ostringstream out;
    out << "[";
    for (size_t i = 0; i < ids.size(); ++i) {
        if (i != 0) {
            out << ", ";
        }
        out << ids[i];
    }
    out << "]";
    return out.str();
}

// 逐条检查类注释里声明的不变量。对拍每一步都跑一次，所以只做线性或线性以内的工作。
bool CheckInvariants(const QuotaScheduler& scheduler, std::string* reason) {
    if (scheduler.available() < 0 || scheduler.available() > scheduler.budget()) {
        *reason = "I1 available 越界";
        return false;
    }
    if (scheduler.available() + scheduler.GrantedBytes() != scheduler.budget()) {
        *reason = "I2 可用额度与已授予额度之和不再是总预算";
        return false;
    }
    const long long head = scheduler.NextWaitingBytes();
    if (head >= 0 && head <= scheduler.available()) {
        *reason = "I3 队首放得下却没有被授予";
        return false;
    }
    const std::vector<int> granted_ids = scheduler.GrantedIds();
    const std::unordered_set<int> granted_set(granted_ids.begin(), granted_ids.end());
    for (const int id : scheduler.WaitingIds()) {
        if (granted_set.count(id) != 0) {
            *reason = "I4 同一个 id 同时出现在等待队列与已授予集合里";
            return false;
        }
    }
    return true;
}

// 一半概率挑一个真实活跃的 id，另一半随机取，用来同时覆盖合法操作与未知 id。
int PickId(const QuotaScheduler& scheduler, std::mt19937* rng) {
    std::uniform_int_distribution<int> coin(0, 1);
    std::uniform_int_distribution<int> any_id(1, kRandomMaxId);
    if (coin(*rng) != 0) {
        return any_id(*rng);
    }
    std::vector<int> candidates = scheduler.WaitingIds();
    const std::vector<int> granted_ids = scheduler.GrantedIds();
    candidates.insert(candidates.end(), granted_ids.begin(), granted_ids.end());
    if (candidates.empty()) {
        return any_id(*rng);
    }
    std::uniform_int_distribution<size_t> pick(0, candidates.size() - 1);
    return candidates[pick(*rng)];
}

}  // namespace

int main() {
    int failures = 0;
    const auto expect = [&failures](bool ok, const std::string& label) {
        std::cout << (ok ? "PASS" : "FAIL") << "  " << label << "\n";
        if (!ok) {
            ++failures;
        }
    };

    {
        std::cout << "[case 1] 题面例子：B=10，A 请求 7、B 请求 6、C 请求 2\n";
        constexpr long long kBudget = 10;
        QuotaScheduler scheduler(kBudget);
        expect(scheduler.Request(1, 7) == GrantStatus::kGranted, "A(7) 拿到额度");
        expect(scheduler.Request(2, 6) == GrantStatus::kWaiting, "B(6) 排队：可用 3 < 6");
        expect(scheduler.Request(3, 2) == GrantStatus::kWaiting,
               "C(2) 排队：虽然 2 <= 3，但严格 FIFO 不许越过 B");
        expect(scheduler.available() == 3, "可用额度仍是 3");
        expect(scheduler.WaitingIds() == std::vector<int>({2, 3}), "等待队列顺序为 [B, C]");

        expect(scheduler.Release(1), "释放 A 成功");
        expect(scheduler.available() == 2, "B、C 都被授予后可用额度剩 2");
        expect(scheduler.GrantedIds() == std::vector<int>({2, 3}), "B、C 都转为已授予");
        expect(scheduler.WaitingIds().empty(), "等待队列清空");
        expect(scheduler.notifications() == std::vector<int>({2, 3}), "通知顺序为 [B, C]");

        expect(!scheduler.Release(1), "重复释放 A 返回 false");
        expect(scheduler.available() == 2, "重复释放不增加可用额度");
        expect(!scheduler.Release(999), "释放未知 id 返回 false");
        expect(!scheduler.Cancel(1), "已授予的 A 不能通过 cancel 收回");
        expect(!scheduler.Cancel(999), "取消未知 id 返回 false");
        std::cout << "\n";
    }

    {
        std::cout << "[case 2] TOO_LARGE 与恰好用满\n";
        constexpr long long kBudget = 10;
        QuotaScheduler scheduler(kBudget);
        expect(scheduler.Request(1, 11) == GrantStatus::kTooLarge, "请求 11 超过总预算 10");
        expect(scheduler.available() == 10, "TOO_LARGE 不消耗额度");
        expect(scheduler.WaitingIds().empty(), "TOO_LARGE 不入队，否则会永久堵住队首");

        expect(scheduler.Request(2, 10) == GrantStatus::kGranted, "恰好用满 10/10 直接授予");
        expect(scheduler.available() == 0, "可用额度归零");
        expect(scheduler.Request(3, 1) == GrantStatus::kWaiting, "剩余 0，再请求 1 只能等待");
        expect(scheduler.Request(4, 11) == GrantStatus::kTooLarge, "队列非空时超预算仍是 TOO_LARGE");
        std::cout << "\n";
    }

    {
        std::cout << "[case 3] 取消队首后立刻推进\n";
        constexpr long long kBudget = 10;
        QuotaScheduler scheduler(kBudget);
        expect(scheduler.Request(1, 8) == GrantStatus::kGranted, "A(8) 授予，可用 2");
        expect(scheduler.Request(2, 6) == GrantStatus::kWaiting, "B(6) 等待");
        expect(scheduler.Request(3, 2) == GrantStatus::kWaiting, "C(2) 等待");

        expect(scheduler.Cancel(2), "取消队首 B 成功");
        expect(scheduler.GrantedIds() == std::vector<int>({1, 3}), "队首换成 C 后立刻放得下");
        expect(scheduler.notifications() == std::vector<int>({3}), "只给 C 记一次通知");
        expect(scheduler.available() == 0, "8 + 2 恰好用完");
        expect(!scheduler.Cancel(2), "重复取消 B 返回 false");
        std::cout << "\n";
    }

    {
        std::cout << "[case 4] 取消队列中间：O(1) 定位且不动额度\n";
        constexpr long long kBudget = 5;
        QuotaScheduler scheduler(kBudget);
        expect(scheduler.Request(1, 5) == GrantStatus::kGranted, "A(5) 授予，可用 0");
        expect(scheduler.Request(2, 3) == GrantStatus::kWaiting, "B(3) 等待");
        expect(scheduler.Request(3, 2) == GrantStatus::kWaiting, "C(2) 等待");

        expect(scheduler.Cancel(3), "取消队中的 C 成功");
        expect(scheduler.available() == 0, "取消等待请求不归还额度");
        expect(scheduler.WaitingIds() == std::vector<int>({2}), "队列只剩 B");
        expect(scheduler.Release(1), "释放 A");
        expect(scheduler.GrantedIds() == std::vector<int>({2}), "A 出账，B 补位成为唯一已授予");
        expect(scheduler.available() == 2, "5 - 3 = 2");
        std::cout << "\n";
    }

    {
        std::cout << "[case 5] 队首阻塞与一次操作连续授予\n";
        constexpr long long kBudget = 10;
        QuotaScheduler scheduler(kBudget);
        expect(scheduler.Request(1, 8) == GrantStatus::kGranted, "A(8) 授予，可用 2");
        expect(scheduler.Request(2, 9) == GrantStatus::kWaiting, "B(9) 等待");
        expect(scheduler.Request(3, 1) == GrantStatus::kWaiting, "C(1) 明明放得下也要排在 B 后面");
        expect(scheduler.WaitingIds() == std::vector<int>({2, 3}), "顺序仍是 [B, C]");

        expect(scheduler.Release(1), "释放 A 后可用 10");
        expect(scheduler.notifications() == std::vector<int>({2, 3}), "一次 Drain 连续授予 B、C");
        expect(scheduler.available() == 0, "10 - 9 - 1 = 0");
        std::cout << "\n";
    }

    {
        std::cout << "[case 6] 随机对拍：主实现 vs 顺序表参照实现\n";
        QuotaScheduler fast(kRandomBudget);
        BruteForceQuota slow(kRandomBudget);
        std::mt19937 rng(20261113);
        std::uniform_int_distribution<int> action_dist(0, 9);
        std::uniform_int_distribution<int> byte_dist(1, kRandomMaxBytes);

        int next_id = 1;
        int mismatches = 0;
        std::string reason;
        for (int step = 0; step < kRandomOperations && mismatches < 5; ++step) {
            const size_t fast_before = fast.notifications().size();
            const size_t slow_before = slow.notifications().size();
            const int action = action_dist(rng);
            bool same = true;
            std::string what;

            if (action < 6) {
                const int id = next_id++;
                const long long bytes = byte_dist(rng);
                const GrantStatus fast_status = fast.Request(id, bytes);
                const GrantStatus slow_status = slow.Request(id, bytes);
                same = fast_status == slow_status;
                what = "Request(" + std::to_string(id) + ", " + std::to_string(bytes) + ") " +
                       ToString(fast_status) + " vs " + ToString(slow_status);
            } else if (action < 8) {
                const int id = PickId(fast, &rng);
                const bool fast_ok = fast.Cancel(id);
                const bool slow_ok = slow.Cancel(id);
                same = fast_ok == slow_ok;
                what = "Cancel(" + std::to_string(id) + ")";
            } else {
                const int id = PickId(fast, &rng);
                const bool fast_ok = fast.Release(id);
                const bool slow_ok = slow.Release(id);
                same = fast_ok == slow_ok;
                what = "Release(" + std::to_string(id) + ")";
            }

            if (same && fast.available() != slow.available()) {
                same = false;
                what += " 可用额度不一致";
            }
            if (same && fast.WaitingIds() != slow.WaitingIds()) {
                same = false;
                what += " 等待队列不一致";
            }
            if (same && fast.GrantedIds() != slow.GrantedIds()) {
                same = false;
                what += " 已授予集合不一致";
            }
            if (same && fast.notifications().size() != slow.notifications().size()) {
                same = false;
                what += " 通知数量不一致";
            }
            if (same && fast.notifications().size() != fast_before) {
                same = std::equal(fast.notifications().begin() + fast_before,
                                  fast.notifications().end(),
                                  slow.notifications().begin() + slow_before);
                if (!same) {
                    what += " 新增通知不一致";
                }
            }
            if (!same) {
                std::cout << "FAIL  step " << step << ": " << what << "\n";
                std::cout << "      fast available=" << fast.available()
                          << " waiting=" << JoinIds(fast.WaitingIds())
                          << " granted=" << JoinIds(fast.GrantedIds()) << "\n";
                std::cout << "      slow available=" << slow.available()
                          << " waiting=" << JoinIds(slow.WaitingIds())
                          << " granted=" << JoinIds(slow.GrantedIds()) << "\n";
                ++mismatches;
            }

            if (mismatches == 0 && !CheckInvariants(fast, &reason)) {
                std::cout << "FAIL  step " << step << ": " << reason << "\n";
                ++mismatches;
            }
        }
        expect(mismatches == 0, std::to_string(kRandomOperations) +
                                    " 步随机操作与参照实现逐步一致，且四条不变量始终成立");
        std::cout << "\n";
    }

    if (failures == 0) {
        std::cout << "o2.cc: all checks passed\n";
        return 0;
    }
    std::cout << "o2.cc: " << failures << " check(s) failed\n";
    return 1;
}
