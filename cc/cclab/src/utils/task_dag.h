#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <optional>
#include <queue>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace cclab {

class CycleDetectedError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

namespace detail {

template <typename TaskId>
struct TaskGraph {
    std::vector<TaskId> nodes;
    std::unordered_map<TaskId, std::vector<TaskId>> adj;
    std::unordered_map<TaskId, int> indegree;
};

template <typename TaskId>
TaskGraph<TaskId> BuildTaskGraph(const std::vector<TaskId>& tasks,
                                 const std::vector<std::pair<TaskId, TaskId>>& edges) {
    TaskGraph<TaskId> g;
    std::unordered_set<TaskId> seen;
    auto ensure_node = [&](const TaskId& id) {
        if (seen.insert(id).second) {
            g.nodes.push_back(id);
            g.adj[id];
            g.indegree[id] = 0;
        }
    };

    for (const auto& t : tasks) {
        ensure_node(t);
    }
    for (const auto& [u, v] : edges) {
        ensure_node(u);
        ensure_node(v);
        g.adj[u].push_back(v);
        ++g.indegree[v];
    }
    return g;
}

} // namespace detail

// Finds one directed cycle [v0, v1, ..., v0] using iterative 3-color DFS.
// Returns std::nullopt if the graph is a DAG.
template <typename TaskId>
std::optional<std::vector<TaskId>> FindCycle(const std::vector<TaskId>& tasks,
                                             const std::vector<std::pair<TaskId, TaskId>>& edges) {
    auto g = detail::BuildTaskGraph(tasks, edges);
    // 0 = unvisited, 1 = visiting (on stack), 2 = done
    std::unordered_map<TaskId, int> state;
    std::unordered_map<TaskId, TaskId> parent;
    for (const auto& u : g.nodes) {
        state[u] = 0;
    }

    struct Frame {
        TaskId node;
        size_t next_idx = 0;
    };

    for (const auto& start : g.nodes) {
        if (state[start] != 0) {
            continue;
        }

        std::vector<Frame> stack;
        stack.push_back(Frame {start, 0});
        state[start] = 1;

        while (!stack.empty()) {
            auto& top = stack.back();
            const auto& neighbors = g.adj[top.node];
            if (top.next_idx < neighbors.size()) {
                const TaskId& v = neighbors[top.next_idx++];
                if (state[v] == 1) {
                    std::vector<TaskId> cycle;
                    cycle.push_back(v);
                    TaskId cur = top.node;
                    while (cur != v) {
                        cycle.push_back(cur);
                        cur = parent[cur];
                    }
                    cycle.push_back(v);
                    std::reverse(cycle.begin(), cycle.end());
                    return cycle;
                }
                if (state[v] == 0) {
                    parent[v] = top.node;
                    state[v] = 1;
                    stack.push_back(Frame {v, 0});
                }
            } else {
                state[top.node] = 2;
                stack.pop_back();
            }
        }
    }
    return std::nullopt;
}

// Kahn's topological sort. When deterministic is true, breaks ties with a min-heap.
// Throws CycleDetectedError if a cycle exists.
template <typename TaskId>
std::vector<TaskId> TopoSort(const std::vector<TaskId>& tasks,
                             const std::vector<std::pair<TaskId, TaskId>>& edges,
                             bool deterministic = false) {
    auto g = detail::BuildTaskGraph(tasks, edges);
    std::vector<TaskId> order;
    order.reserve(g.nodes.size());

    if (deterministic) {
        std::priority_queue<TaskId, std::vector<TaskId>, std::greater<TaskId>> pq;
        for (const auto& u : g.nodes) {
            if (g.indegree[u] == 0) {
                pq.push(u);
            }
        }
        while (!pq.empty()) {
            TaskId u = pq.top();
            pq.pop();
            order.push_back(u);
            for (const auto& v : g.adj[u]) {
                if (--g.indegree[v] == 0) {
                    pq.push(v);
                }
            }
        }
    } else {
        std::queue<TaskId> q;
        for (const auto& u : g.nodes) {
            if (g.indegree[u] == 0) {
                q.push(u);
            }
        }
        while (!q.empty()) {
            TaskId u = std::move(q.front());
            q.pop();
            order.push_back(u);
            for (const auto& v : g.adj[u]) {
                if (--g.indegree[v] == 0) {
                    q.push(v);
                }
            }
        }
    }

    if (order.size() != g.nodes.size()) {
        throw CycleDetectedError("Dependency cycle detected in task DAG");
    }
    return order;
}

// Groups tasks into parallelizable topological layers (Kahn level-order BFS).
// Throws CycleDetectedError if a cycle exists.
template <typename TaskId>
std::vector<std::vector<TaskId>> ScheduleLayers(
        const std::vector<TaskId>& tasks, const std::vector<std::pair<TaskId, TaskId>>& edges) {
    auto g = detail::BuildTaskGraph(tasks, edges);
    std::queue<TaskId> q;
    for (const auto& u : g.nodes) {
        if (g.indegree[u] == 0) {
            q.push(u);
        }
    }

    std::vector<std::vector<TaskId>> layers;
    size_t visited = 0;
    while (!q.empty()) {
        const size_t layer_size = q.size();
        std::vector<TaskId> layer;
        layer.reserve(layer_size);
        for (size_t i = 0; i < layer_size; ++i) {
            TaskId u = std::move(q.front());
            q.pop();
            ++visited;
            for (const auto& v : g.adj[u]) {
                if (--g.indegree[v] == 0) {
                    q.push(v);
                }
            }
            layer.push_back(std::move(u));
        }
        layers.push_back(std::move(layer));
    }

    if (visited != g.nodes.size()) {
        throw CycleDetectedError("Dependency cycle detected in task DAG");
    }
    return layers;
}

// Computes the critical path completion time for weighted tasks in a DAG.
template <typename TaskId>
int64_t CriticalPathDuration(const std::vector<TaskId>& tasks,
                             const std::vector<std::pair<TaskId, TaskId>>& edges,
                             const std::unordered_map<TaskId, int64_t>& durations) {
    auto order = TopoSort(tasks, edges);
    if (order.empty()) {
        return 0;
    }

    auto g = detail::BuildTaskGraph(order, edges);
    std::unordered_map<TaskId, int64_t> earliest_start;
    int64_t best = 0;

    for (const auto& u : order) {
        int64_t dur = 0;
        if (auto it = durations.find(u); it != durations.end()) {
            dur = it->second;
        }
        if (dur < 0) {
            throw std::invalid_argument("Task duration must be non-negative");
        }
        const int64_t finish = earliest_start[u] + dur;
        best = std::max(best, finish);
        for (const auto& v : g.adj[u]) {
            earliest_start[v] = std::max(earliest_start[v], finish);
        }
    }
    return best;
}

// Returns all downstream tasks reachable from failed_tasks (excluding failed_tasks).
template <typename TaskId>
std::unordered_set<TaskId> DownstreamImpact(const std::vector<TaskId>& tasks,
                                            const std::vector<std::pair<TaskId, TaskId>>& edges,
                                            const std::vector<TaskId>& failed_tasks) {
    auto g = detail::BuildTaskGraph(tasks, edges);
    std::unordered_set<TaskId> failed_set(failed_tasks.begin(), failed_tasks.end());
    std::unordered_set<TaskId> impacted;
    std::queue<TaskId> q;

    for (const auto& u : failed_set) {
        if (g.adj.contains(u)) {
            q.push(u);
        }
    }

    while (!q.empty()) {
        TaskId u = std::move(q.front());
        q.pop();
        for (const auto& v : g.adj[u]) {
            if (!failed_set.contains(v) && impacted.insert(v).second) {
                q.push(v);
            }
        }
    }
    return impacted;
}

} // namespace cclab
