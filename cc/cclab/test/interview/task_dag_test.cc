#include "utils/task_dag.h"

#include <gtest/gtest.h>

#include <cstdint>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace {

using cclab::CriticalPathDuration;
using cclab::CycleDetectedError;
using cclab::DownstreamImpact;
using cclab::FindCycle;
using cclab::ScheduleLayers;
using cclab::TopoSort;

TEST(TaskDagTest, TopoSortAndDeterministicOrder) {
    std::vector<std::string> tasks = {"extract_b", "extract_a", "join", "mv_refresh"};
    std::vector<std::pair<std::string, std::string>> edges = {
            {"extract_b", "join"},
            {"extract_a", "join"},
            {"join", "mv_refresh"},
    };

    auto order = TopoSort(tasks, edges);
    std::unordered_map<std::string, size_t> pos;
    for (size_t i = 0; i < order.size(); ++i) {
        pos[order[i]] = i;
    }
    for (const auto& [u, v] : edges) {
        EXPECT_LT(pos[u], pos[v]);
    }

    auto det = TopoSort(tasks, edges, /*deterministic=*/true);
    std::vector<std::string> expected = {"extract_a", "extract_b", "join", "mv_refresh"};
    EXPECT_EQ(det, expected);
}

TEST(TaskDagTest, CycleDetectionExcludesDownstreamBlockedNodes) {
    std::vector<std::string> tasks = {"a", "b", "c", "d"};
    std::vector<std::pair<std::string, std::string>> edges = {
            {"a", "b"},
            {"b", "c"},
            {"c", "b"},
            {"c", "d"},
    };

    auto cycle = FindCycle(tasks, edges);
    ASSERT_TRUE(cycle.has_value());
    EXPECT_EQ(cycle->front(), cycle->back());
    std::unordered_set<std::string> cycle_nodes(cycle->begin(), cycle->end());
    EXPECT_EQ(cycle_nodes, (std::unordered_set<std::string> {"b", "c"}));
    EXPECT_FALSE(cycle_nodes.contains("d"));

    EXPECT_THROW(TopoSort(tasks, edges), CycleDetectedError);
}

TEST(TaskDagTest, SelfLoopDetected) {
    std::vector<std::string> tasks = {"retry_task"};
    std::vector<std::pair<std::string, std::string>> edges = {{"retry_task", "retry_task"}};

    auto cycle = FindCycle(tasks, edges);
    ASSERT_TRUE(cycle.has_value());
    EXPECT_EQ(*cycle, (std::vector<std::string> {"retry_task", "retry_task"}));
    EXPECT_THROW(TopoSort(tasks, edges), CycleDetectedError);
}

TEST(TaskDagTest, ScheduleLayersAndCriticalPath) {
    std::vector<std::string> tasks = {"a", "b", "c", "d", "e"};
    std::vector<std::pair<std::string, std::string>> edges = {
            {"a", "c"},
            {"b", "c"},
            {"c", "d"},
            {"c", "e"},
    };

    auto layers = ScheduleLayers(tasks, edges);
    std::vector<std::vector<std::string>> expected_layers = {{"a", "b"}, {"c"}, {"d", "e"}};
    EXPECT_EQ(layers, expected_layers);

    std::unordered_map<std::string, int64_t> durations = {
            {"a", 2}, {"b", 5}, {"c", 3}, {"d", 4}, {"e", 1}};
    EXPECT_EQ(CriticalPathDuration(tasks, edges, durations), 12);
}

TEST(TaskDagTest, DownstreamImpactForFailureCancellation) {
    std::vector<std::string> tasks = {"src1", "src2", "stg1", "stg2", "mart", "unrelated"};
    std::vector<std::pair<std::string, std::string>> edges = {
            {"src1", "stg1"},
            {"stg1", "mart"},
            {"src2", "stg2"},
            {"stg2", "mart"},
    };

    auto impacted = DownstreamImpact(tasks, edges, std::vector<std::string> {"src1"});
    EXPECT_EQ(impacted, (std::unordered_set<std::string> {"stg1", "mart"}));
    EXPECT_TRUE(DownstreamImpact(tasks, edges, std::vector<std::string> {"unrelated"}).empty());
}

} // namespace
