// Zero-dependency WSTP correctness test + multi-core scaling benchmark comparing:
//   1. GlobalQueue (single mutex FIFO)
//   2. MutexWorkStealing (per-worker mutex deques + thread_local push)
//   3. LockFreeChaseLev (per-worker lock-free Chase-Lev deque + sharded external inbox)
// Emits validated `bench-report-v1.1` JSON consumable by `labs/lab-viewer`.

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <numeric>
#include <string>
#include <thread>
#include <vector>

#include "bench_report.hpp"
#include "wstp/thread_pool.h"

namespace {

using Clock = std::chrono::steady_clock;

void burn_cpu(int iters) {
    volatile uint64_t x = 0x9e3779b97f4a7c15ULL;
    for (int i = 0; i < iters; ++i) {
        x = (x ^ (x >> 13)) * 0xbf58476d1ce4e5b9ULL;
    }
}

void run_correctness_suite() {
    for (auto mode : {wstp::ScheduleMode::kGlobalQueue, wstp::ScheduleMode::kMutexWorkStealing,
                      wstp::ScheduleMode::kLockFreeChaseLev}) {
        constexpr int kTasks = 4000;
        std::atomic<int> counter {0};
        {
            wstp::ThreadPool pool(4, mode);
            std::vector<std::future<int>> futs;
            futs.reserve(200);
            for (int i = 0; i < 200; ++i) {
                futs.push_back(pool.Submit([i]() { return i * 2; }));
            }
            for (int i = 0; i < 200; ++i) {
                if (futs[static_cast<size_t>(i)].get() != i * 2) {
                    std::cerr << "FAIL: future mismatch\n";
                    std::exit(1);
                }
            }

            // Recursive fork-join fan-out tests internal worker PushBottom + peer StealTop.
            constexpr int kRoots = 16;
            constexpr int kChildrenPerRoot = kTasks / kRoots;
            for (int r = 0; r < kRoots; ++r) {
                pool.Post([&pool, &counter]() {
                    for (int c = 0; c < kChildrenPerRoot; ++c) {
                        pool.Post([&counter]() {
                            burn_cpu(20);
                            counter.fetch_add(1, std::memory_order_relaxed);
                        });
                    }
                });
            }
            while (counter.load(std::memory_order_acquire) < kTasks) {
                std::this_thread::yield();
            }
            pool.Stop();
            const auto st = pool.GetStats();
            if (st.total_tasks_completed != static_cast<size_t>(200 + kRoots + kTasks)) {
                std::cerr << "FAIL: stats completed mismatch: " << st.total_tasks_completed << "\n";
                std::exit(2);
            }
        }
    }
    std::puts("PASS: WSTP correctness suite (GlobalQueue / MutexWS / LockFreeChaseLev)");
}

struct BenchRow {
    std::string mode_name;
    size_t threads = 0;
    double median_ms = 0.0;
    double ns_per_task = 0.0;
    double kops_s = 0.0;
    size_t local_pops = 0;
    size_t steal_attempts = 0;
    size_t successful_steals = 0;
    size_t failed_cas = 0;
    double steal_success_pct = 0.0;
};

BenchRow bench_fork_join(wstp::ScheduleMode mode, const std::string& mode_name, size_t threads,
                         int roots, int children_per_root, int work_iters, int repeats) {
    const int total_leaf_tasks = roots * children_per_root;
    std::vector<double> ms_samples;
    ms_samples.reserve(static_cast<size_t>(repeats));

    // Steady-state pool constructed OUTSIDE the timed loop!
    wstp::ThreadPool pool(threads, mode);
    auto run_once = [&]() {
        std::atomic<int> remaining {total_leaf_tasks};
        std::mutex done_mu;
        std::condition_variable done_cv;
        for (int r = 0; r < roots; ++r) {
            pool.Post([&pool, &remaining, &done_mu, &done_cv, children_per_root, work_iters]() {
                for (int c = 0; c < children_per_root; ++c) {
                    pool.Post([&remaining, &done_mu, &done_cv, work_iters]() {
                        burn_cpu(work_iters);
                        if (remaining.fetch_sub(1, std::memory_order_acq_rel) == 1) {
                            std::lock_guard lock(done_mu);
                            done_cv.notify_one();
                        }
                    });
                }
            });
        }
        std::unique_lock lock(done_mu);
        done_cv.wait(lock, [&]() { return remaining.load(std::memory_order_acquire) == 0; });
    };

    run_once(); // warmup
    const auto stats_before = pool.GetStats();
    for (int i = 0; i < repeats; ++i) {
        const auto t0 = Clock::now();
        run_once();
        const auto t1 = Clock::now();
        ms_samples.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count());
    }
    const auto stats_after = pool.GetStats();
    pool.Stop();

    std::sort(ms_samples.begin(), ms_samples.end());
    BenchRow row;
    row.mode_name = mode_name;
    row.threads = threads;
    row.median_ms = ms_samples[ms_samples.size() / 2];
    const double total_tasks_per_run = static_cast<double>(roots + total_leaf_tasks);
    row.ns_per_task = (row.median_ms * 1e6) / total_tasks_per_run;
    row.kops_s = row.median_ms > 0.0 ? total_tasks_per_run / row.median_ms : 0.0;
    row.local_pops = stats_after.local_pops - stats_before.local_pops;
    row.steal_attempts = stats_after.steal_attempts - stats_before.steal_attempts;
    row.successful_steals = stats_after.successful_steals - stats_before.successful_steals;
    row.failed_cas = stats_after.failed_cas - stats_before.failed_cas;
    row.steal_success_pct = row.steal_attempts > 0
                                    ? (100.0 * static_cast<double>(row.successful_steals) /
                                       static_cast<double>(row.steal_attempts))
                                    : 0.0;
    return row;
}

} // namespace

int main(int argc, char** argv) {
    bool test_only = false;
    std::string json_out;
    std::string git_sha = "unknown";
    std::string cpu_model = "x86_64";
    std::string os_label = "Linux";
    std::string host_fp;

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--test-only")
            test_only = true;
        else if (arg == "--json" && i + 1 < argc)
            json_out = argv[++i];
        else if (arg == "--git-sha" && i + 1 < argc)
            git_sha = argv[++i];
        else if (arg == "--cpu" && i + 1 < argc)
            cpu_model = argv[++i];
        else if (arg == "--os" && i + 1 < argc)
            os_label = argv[++i];
        else if (arg == "--host-fp" && i + 1 < argc)
            host_fp = argv[++i];
    }

    run_correctness_suite();
    if (test_only) return 0;

    const std::vector<size_t> thread_counts = {1, 2, 4, 8, 16};
    const std::vector<std::pair<wstp::ScheduleMode, std::string>> modes = {
            {wstp::ScheduleMode::kGlobalQueue, "global_queue"},
            {wstp::ScheduleMode::kMutexWorkStealing, "mutex_ws"},
            {wstp::ScheduleMode::kLockFreeChaseLev, "chase_lev_lf"},
    };

    // Unbalanced fork-join: 8 roots each spawning 4000 fine-grained tasks (32,008 tasks/round).
    constexpr int kRoots = 8;
    constexpr int kChildren = 4000;
    constexpr int kWorkIters = 40;
    constexpr int kRepeats = 5;

    std::vector<BenchRow> rows;
    std::printf("WSTP Fork-Join Scaling (roots=%d, children=%d, work=%d, repeats=%d)\n", kRoots,
                kChildren, kWorkIters, kRepeats);
    for (size_t t : thread_counts) {
        for (const auto& [mode, name] : modes) {
            auto r = bench_fork_join(mode, name, t, kRoots, kChildren, kWorkIters, kRepeats);
            std::printf(
                    "threads=%2zu  %-14s  med=%6.2fms  ns/task=%7.1f  kops/s=%8.1f  "
                    "local=%6zu  steals=%5zu/%6zu  cas_fail=%zu\n",
                    r.threads, r.mode_name.c_str(), r.median_ms, r.ns_per_task, r.kops_s,
                    r.local_pops, r.successful_steals, r.steal_attempts, r.failed_cas);
            rows.push_back(std::move(r));
        }
    }

    if (!json_out.empty()) {
        xlab::bench::Report rep(
                "runtime", "WSTP ThreadPool Fork-Join Scaling (Global vs MutexWS vs Chase-Lev)",
                20261219, "1.1");
        rep.set_env(os_label, cpu_model, git_sha);
        if (!host_fp.empty()) rep.add_env("host_fingerprint", host_fp);
        rep.set_suite("pool-scaling");
        rep.add_summary("roots", kRoots);
        rep.add_summary("children_per_root", kChildren);
        rep.add_summary("repeats", kRepeats);
        rep.add_note(
                "Steady-state pools outside timed loop; internal worker submission hits "
                "thread_local deque.");
        rep.add_metric_spec("ns_per_task", {"lower_is_better", "ns", 5.0, 15.0});
        rep.add_metric_spec("kops_s", {"higher_is_better", "kops/s", 5.0, 15.0});

        for (size_t t : thread_counts) {
            auto& sec = rep.add_section("Fork-Join Scaling (threads=" + std::to_string(t) + ")");
            for (const auto& r : rows) {
                if (r.threads != t) continue;
                sec.add_row(r.mode_name)
                        .set("median_ms", std::round(r.median_ms * 100.0) / 100.0)
                        .set("ns_per_task", std::round(r.ns_per_task * 10.0) / 10.0)
                        .set("kops_s", std::round(r.kops_s * 10.0) / 10.0)
                        .set("local_pops", static_cast<int64_t>(r.local_pops))
                        .set("successful_steals", static_cast<int64_t>(r.successful_steals))
                        .set("steal_attempts", static_cast<int64_t>(r.steal_attempts))
                        .set("failed_cas", static_cast<int64_t>(r.failed_cas));
            }
        }
        rep.write_atomic(json_out);
        std::printf("BENCH_REPORT=%s\n", json_out.c_str());
    }
    return 0;
}
