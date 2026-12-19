// Zero-dependency standalone MemTable microbenchmark & correctness smoke runner.
// Compiles offline with GCC 9+ (-std=c++17 -O3 -pthread) without GoogleTest/Google Benchmark
// and emits a strict `bench-report-v1.1` JSON file consumable by `labs/lab-viewer`.

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <map>
#include <numeric>
#include <random>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include "bench_report.hpp"
#include "tinykv/memtable/memtable.hpp"

namespace {

using Clock = std::chrono::steady_clock;

template <class T>
inline void do_not_optimize(const T& value) {
    asm volatile("" : : "r,m"(value) : "memory");
}

struct Stats {
    double median_ns = 0.0;
    double p95_ns = 0.0;
    double p99_ns = 0.0;
    double mops_s = 0.0;
    double spread_pct = 0.0;
};

Stats summarize_samples(std::vector<double> ns_per_op) {
    std::sort(ns_per_op.begin(), ns_per_op.end());
    auto at = [&](double q) {
        const size_t idx = static_cast<size_t>(
                std::min<double>(ns_per_op.size() - 1, q * (ns_per_op.size() - 1)));
        return ns_per_op[idx];
    };
    Stats s;
    s.median_ns = at(0.50);
    s.p95_ns = at(0.95);
    s.p99_ns = at(0.99);
    s.mops_s = s.median_ns > 0.0 ? 1000.0 / s.median_ns : 0.0;
    s.spread_pct = s.median_ns > 0.0
                           ? ((ns_per_op.back() - ns_per_op.front()) / s.median_ns) * 100.0
                           : 0.0;
    return s;
}

template <class Fn>
Stats measure_batch(int warmup, int repeats, int ops_per_repeat, Fn&& fn) {
    for (int w = 0; w < warmup; ++w) fn();
    std::vector<double> samples;
    samples.reserve(static_cast<size_t>(repeats));
    for (int r = 0; r < repeats; ++r) {
        const auto t0 = Clock::now();
        fn();
        const auto t1 = Clock::now();
        const double ns =
                std::chrono::duration<double, std::nano>(t1 - t0).count() / ops_per_repeat;
        samples.push_back(ns);
    }
    return summarize_samples(std::move(samples));
}

std::vector<std::string> make_keys(int n) {
    std::vector<std::string> keys;
    keys.reserve(static_cast<size_t>(n));
    for (int i = 0; i < n; ++i) {
        char buf[32];
        std::snprintf(buf, sizeof(buf), "key_%08d", i);
        keys.emplace_back(buf);
    }
    return keys;
}

std::vector<int> make_order(int n, uint32_t seed) {
    std::vector<int> order(static_cast<size_t>(n));
    std::iota(order.begin(), order.end(), 0);
    std::mt19937 rng(seed);
    std::shuffle(order.begin(), order.end(), rng);
    return order;
}

} // namespace

int main(int argc, char** argv) {
    int n = 20000;
    int repeats = 7;
    std::string json_out;
    std::string git_sha = "unknown";
    std::string cpu_model = "x86_64";
    std::string os_label = "Linux";
    std::string host_fp;

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--n" && i + 1 < argc)
            n = std::atoi(argv[++i]);
        else if (arg == "--repeats" && i + 1 < argc)
            repeats = std::atoi(argv[++i]);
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

    const uint32_t seed = 20261219U;
    const auto keys = make_keys(n);
    const auto put_order = make_order(n, seed);
    const auto get_order = make_order(n, seed + 1);
    const std::string val(32, 'v');

    // Correctness check including iterator SeekToFirst() completeness.
    tinykv::MemTable verify_mt;
    for (int idx : put_order) verify_mt.Put(keys[static_cast<size_t>(idx)], val);
    size_t visited = 0;
    auto it = verify_mt.NewIterator();
    for (it.SeekToFirst(); it.Valid(); it.Next()) {
        ++visited;
    }
    if (visited != static_cast<size_t>(n)) {
        std::cerr << "FAIL: iterator visited " << visited << " expected " << n << "\n";
        return 1;
    }
    const double memtable_bytes_per_entry =
            static_cast<double>(verify_mt.ApproximateMemoryUsage()) / static_cast<double>(n);

    // Put benchmarks
    auto mt_seq_put = measure_batch(2, repeats, n, [&]() {
        tinykv::MemTable mt;
        for (int i = 0; i < n; ++i) mt.Put(keys[static_cast<size_t>(i)], val);
        do_not_optimize(mt.ApproximateMemoryUsage());
    });
    auto mt_rand_put = measure_batch(2, repeats, n, [&]() {
        tinykv::MemTable mt;
        for (int idx : put_order) mt.Put(keys[static_cast<size_t>(idx)], val);
        do_not_optimize(mt.ApproximateMemoryUsage());
    });
    auto stdmap_rand_put = measure_batch(2, repeats, n, [&]() {
        std::map<std::string, std::string> m;
        for (int idx : put_order) m.emplace(keys[static_cast<size_t>(idx)], val);
        do_not_optimize(m.size());
    });

    // Get & Iterator benchmarks
    std::map<std::string, std::string> std_map;
    std::unordered_map<std::string, std::string> std_umap;
    std_umap.reserve(static_cast<size_t>(n));
    for (int idx : put_order) {
        std_map.emplace(keys[static_cast<size_t>(idx)], val);
        std_umap.emplace(keys[static_cast<size_t>(idx)], val);
    }

    auto mt_rand_get = measure_batch(2, repeats, n, [&]() {
        std::string out;
        size_t hits = 0;
        for (int idx : get_order) {
            if (verify_mt.Get(keys[static_cast<size_t>(idx)], &out)) ++hits;
        }
        do_not_optimize(hits);
    });
    auto mt_iter_scan = measure_batch(2, repeats, n, [&]() {
        size_t cnt = 0;
        auto cur = verify_mt.NewIterator();
        for (cur.SeekToFirst(); cur.Valid(); cur.Next()) {
            do_not_optimize(cur.CurrentKey());
            ++cnt;
        }
        do_not_optimize(cnt);
    });
    auto stdmap_rand_get = measure_batch(2, repeats, n, [&]() {
        size_t hits = 0;
        for (int idx : get_order) {
            if (std_map.find(keys[static_cast<size_t>(idx)]) != std_map.end()) ++hits;
        }
        do_not_optimize(hits);
    });
    auto umap_rand_get = measure_batch(2, repeats, n, [&]() {
        size_t hits = 0;
        for (int idx : get_order) {
            if (std_umap.find(keys[static_cast<size_t>(idx)]) != std_umap.end()) ++hits;
        }
        do_not_optimize(hits);
    });

    // 4-thread read-heavy contention (90% Get / 10% Put) under std::shared_mutex
    constexpr int kThreads = 4;
    const int ops_per_thread = n / 2;
    auto mt_concurrent = measure_batch(1, repeats, kThreads * ops_per_thread, [&]() {
        tinykv::MemTable cmt;
        for (int i = 0; i < n / 2; ++i) cmt.Put(keys[static_cast<size_t>(i)], val);
        std::vector<std::thread> workers;
        workers.reserve(kThreads);
        for (int t = 0; t < kThreads; ++t) {
            workers.emplace_back([&, t]() {
                std::string out;
                size_t hits = 0;
                for (int k = 0; k < ops_per_thread; ++k) {
                    const int idx = get_order[static_cast<size_t>((k + t * 997) % n)];
                    if ((k % 10) == 0) {
                        cmt.Put(keys[static_cast<size_t>(idx)], val);
                    } else if (cmt.Get(keys[static_cast<size_t>(idx)], &out)) {
                        ++hits;
                    }
                }
                do_not_optimize(hits);
            });
        }
        for (auto& w : workers) w.join();
    });

    auto print_row = [](const char* name, const Stats& s) {
        std::printf("%-26s median=%8.2f ns/op  p95=%8.2f  p99=%8.2f  mops=%.3f  spread=%.1f%%\n",
                    name, s.median_ns, s.p95_ns, s.p99_ns, s.mops_s, s.spread_pct);
    };
    std::printf("TinyKV MemTable CLI Benchmark (N=%d, repeats=%d, bytes/entry=%.1f)\n", n, repeats,
                memtable_bytes_per_entry);
    print_row("memtable_seq_put", mt_seq_put);
    print_row("memtable_rand_put", mt_rand_put);
    print_row("std_map_rand_put", stdmap_rand_put);
    print_row("memtable_rand_get", mt_rand_get);
    print_row("memtable_iter_scan", mt_iter_scan);
    print_row("std_map_rand_get", stdmap_rand_get);
    print_row("std_umap_rand_get", umap_rand_get);
    print_row("memtable_4t_90r10w", mt_concurrent);

    if (!json_out.empty()) {
        xlab::bench::Report rep("tinykv", "TinyKV MemTable Benchmark (CLI)", seed, "1.1");
        rep.set_env(os_label, cpu_model, git_sha);
        if (!host_fp.empty()) rep.add_env("host_fingerprint", host_fp);
        rep.set_suite("quick");
        rep.add_summary("entries", n);
        rep.add_summary("repeats", repeats);
        rep.add_summary("memtable_bytes_per_entry",
                        std::round(memtable_bytes_per_entry * 10.0) / 10.0);
        rep.add_note("Fixed-size pre-generated keys; MemTable iterator SeekToFirst() verified.");
        rep.add_metric_spec("ns_per_op_p50", {"lower_is_better", "ns", 5.0, 15.0});
        rep.add_metric_spec("mops_s", {"higher_is_better", "Mops/s", 5.0, 15.0});
        rep.add_metric_spec("bytes_per_entry", {"lower_is_better", "B", 5.0, 15.0});

        auto add_stats = [](xlab::bench::Section& sec, const std::string& label, const Stats& s,
                            double bpe = -1.0) {
            auto& row = sec.add_row(label)
                                .set("ns_per_op_p50", std::round(s.median_ns * 100.0) / 100.0)
                                .set("ns_per_op_p95", std::round(s.p95_ns * 100.0) / 100.0)
                                .set("ns_per_op_p99", std::round(s.p99_ns * 100.0) / 100.0)
                                .set("mops_s", std::round(s.mops_s * 1000.0) / 1000.0)
                                .set("spread_pct", std::round(s.spread_pct * 10.0) / 10.0);
            if (bpe >= 0.0) row.set("bytes_per_entry", std::round(bpe * 10.0) / 10.0);
        };

        auto& put_sec = rep.add_section("Put Throughput (N=" + std::to_string(n) + ")");
        add_stats(put_sec, "memtable_seq_put", mt_seq_put, memtable_bytes_per_entry);
        add_stats(put_sec, "memtable_rand_put", mt_rand_put, memtable_bytes_per_entry);
        add_stats(put_sec, "std_map_rand_put", stdmap_rand_put);

        auto& read_sec = rep.add_section("Read / Scan / Contention (N=" + std::to_string(n) + ")");
        add_stats(read_sec, "memtable_rand_get", mt_rand_get);
        add_stats(read_sec, "memtable_iter_scan", mt_iter_scan);
        add_stats(read_sec, "std_map_rand_get", stdmap_rand_get);
        add_stats(read_sec, "std_umap_rand_get", umap_rand_get);
        add_stats(read_sec, "memtable_4t_90r10w", mt_concurrent);

        rep.write_atomic(json_out);
        std::printf("BENCH_REPORT=%s\n", json_out.c_str());
    }
    return 0;
}
