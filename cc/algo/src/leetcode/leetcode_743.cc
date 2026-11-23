#include <limits>
#include <random>
#include <utility>

#include "../include/fwd.h"
/**
743. Network Delay Time（网络延迟时间）    难度：Medium

题意：有 n 个网络节点，times[i] = (u_i, v_i, w_i) 表示信号从 u_i 传到 v_i 需要 w_i 时间。
      从节点 k 发出一个信号，返回让所有节点都收到信号所需的最短时间；有节点收不到则返回 -1。
示例：times = [[2,1,1],[2,3,1],[3,4,1]], n = 4, k = 2 -> 2
      times = [[1,2,1]], n = 2, k = 2                  -> -1（源点就是 2，1 收不到）
约束：1 <= k <= n <= 100；1 <= times.length <= 6000；1 <= w_i <= 100；u_i != v_i
标签：图、单源最短路、Dijkstra、优先队列

Approach：无权图才是一趟 BFS，本题边权为正，必须用 Dijkstra。
  1. 建邻接表；重边全部保留 —— 多余的边只是多一次"松弛失败"的尝试，
     天然按权值取小，不需要在建图时比较；
  2. 小根堆存 (dist, 节点)，每次弹出当前距离最小的节点并松弛其出边；
     弹出时 d > dist[u] 说明是同一节点的过期条目，直接跳过（懒删除）；
  3. 全部松弛结束后统一在 dist[1..n] 上取最大值，任一点仍为 kInf 即返回 -1。
正确性：题面保证边权为正，故 Dijkstra 每次弹出堆顶时该距离已是最终最短距离，
        松弛不会再把任何 dist 改小；因此结束后 dist 集合即为从 k 出发的最短路。
        -1 的判定必须覆盖"从未出队"的节点，这也是把收尾放进统一循环的原因。
复杂度：时间 O((V + E) log V)；空间 O(V + E)。
*/
class Solution {
public:
    int networkDelayTime(vector<vector<int>>& times, int n, int k) {
        // adjacency[u] = {(v, w)}；重边保留全部，让松弛自己挑出较小的那条
        vector<vector<pair<int, int>>> adjacency(n + 1);
        for (const auto& t : times) adjacency[t[0]].push_back({t[1], t[2]});

        // kInf 取 max/2，保证 kInf + w 不会溢出 int
        const int kInf = numeric_limits<int>::max() / 2;
        vector<int> dist(n + 1, kInf);
        dist[k] = 0;

        // 小根堆：(距离, 节点)；同一节点可能有多条过期条目，弹出时再筛
        priority_queue<pair<int, int>, vector<pair<int, int>>, greater<pair<int, int>>> pending;
        pending.push({0, k});

        while (!pending.empty()) {
            auto [d, u] = pending.top();
            pending.pop();
            if (d > dist[u]) continue;  // 过期条目，该节点已用更短距离处理过

            for (auto [v, w] : adjacency[u]) {
                if (d + w < dist[v]) {
                    dist[v] = d + w;
                    pending.push({dist[v], v});
                }
            }
        }

        int ans = 0;
        for (int v = 1; v <= n; v++) {
            if (dist[v] == kInf) return -1;  // 有节点收不到信号
            ans = max(ans, dist[v]);
        }
        return ans;
    }
};

namespace {

constexpr int kRandomRounds = 2000;
constexpr int kMaxRandomN = 7;
constexpr int kMaxRandomEdges = 12;
constexpr int kMaxRandomWeight = 10;

// 独立参照实现：Bellman-Ford，V-1 轮无差别地对所有边松弛一遍，
// 既不用堆，也不依赖任何出队顺序，与主解的状态推进方式完全不同
int BellmanFord(const vector<vector<int>>& times, int n, int k) {
    const int kInf = numeric_limits<int>::max() / 2;
    vector<int> dist(n + 1, kInf);
    dist[k] = 0;

    for (int round = 0; round < n - 1; round++) {
        bool changed = false;
        for (const auto& t : times) {
            if (dist[t[0]] == kInf) continue;
            if (dist[t[0]] + t[2] < dist[t[1]]) {
                dist[t[1]] = dist[t[0]] + t[2];
                changed = true;
            }
        }
        if (!changed) break;  // 本轮没有任何更新，已收敛
    }

    int ans = 0;
    for (int v = 1; v <= n; v++) {
        if (dist[v] == kInf) return -1;
        ans = max(ans, dist[v]);
    }
    return ans;
}

}  // namespace

int main() {
    Solution sol;
    int fail = 0;

    // anchor：题面样例或手算得到的期望值；cross_check：是否再与 Bellman-Ford 对拍
    auto check = [&](const char* name, const vector<vector<int>>& times, int n, int k, int anchor,
                     bool cross_check) {
        vector<vector<int>> input = times;
        int got = sol.networkDelayTime(input, n, k);
        bool ok = (got == anchor) && (input == times);  // 不允许修改调用方入参
        if (cross_check && got != BellmanFord(times, n, k)) ok = false;
        if (!ok) fail++;
        cout << (ok ? "PASS " : "FAIL ") << name << " n=" << n << " k=" << k << " -> " << got
             << endl;
    };

    check("sample1", {{2, 1, 1}, {2, 3, 1}, {3, 4, 1}}, 4, 2, 2, true);
    check("sample2", {{1, 2, 1}}, 2, 1, 1, true);
    check("sample3-source-has-no-edge", {{1, 2, 1}}, 2, 2, -1, true);
    check("single-node", {}, 1, 1, 0, true);
    // 原实现把"从未入队的节点"漏出统计范围，这两个用例专门钉住 -1 分支
    check("isolated-node", {{1, 2, 1}}, 3, 1, -1, true);
    check("reverse-direction", {{1, 2, 1}, {2, 3, 1}}, 3, 3, -1, true);
    // 重边：两种输入顺序都必须取较小权；原实现是直接覆盖，后到的边会盖掉较小的
    check("duplicate-edge-small-last", {{1, 2, 5}, {1, 2, 2}}, 2, 1, 2, true);
    check("duplicate-edge-small-first", {{1, 2, 2}, {1, 2, 5}}, 2, 1, 2, true);
    check("chain", {{1, 2, 3}, {2, 3, 4}, {3, 4, 5}}, 4, 1, 12, true);
    check("multi-hop-beats-direct", {{1, 2, 100}, {1, 3, 1}, {3, 2, 1}}, 3, 1, 2, true);

    vector<vector<int>> long_chain;
    for (int v = 1; v < 100; v++) long_chain.push_back({v, v + 1, 100});
    check("100-node-chain", long_chain, 100, 1, 9900, true);

    // 随机对拍：Dijkstra（优先队列）vs Bellman-Ford（全边松弛）
    mt19937_64 rng(20261110);
    for (int r = 0; r < kRandomRounds && fail == 0; r++) {
        int n = 1 + (int)(rng() % kMaxRandomN);
        int edge_count = (int)(rng() % kMaxRandomEdges);  // 允许重边、允许空图
        vector<vector<int>> times;
        for (int e = 0; e < edge_count; e++) {
            int u = 1 + (int)(rng() % n);
            int v = 1 + (int)(rng() % n);
            if (u == v) continue;  // 题面保证 u_i != v_i
            times.push_back({u, v, 1 + (int)(rng() % kMaxRandomWeight)});
        }
        int k = 1 + (int)(rng() % n);

        vector<vector<int>> input = times;
        int got = sol.networkDelayTime(input, n, k);
        int want = BellmanFord(times, n, k);
        if (got != want || input != times) {
            fail++;
            cout << "FAIL random n=" << n << " k=" << k << " edges=" << times.size()
                 << " want=" << want << " got=" << got << endl;
        }
    }

    cout << (fail == 0 ? "all checks passed" : "checks failed") << endl;
    return fail == 0 ? 0 : 1;
}
