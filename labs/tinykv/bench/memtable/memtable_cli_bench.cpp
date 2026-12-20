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
#include "tinykv/db/lsm_store.hpp"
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

    // LSM Phase 2 benchmarks (WAL + SSTable + Bloom filter + Compaction + Crash Recovery)
    const int lsm_n = std::max(2000, n / 5);
    const auto lsm_keys = make_keys(lsm_n);
    const auto lsm_put_order = make_order(lsm_n, seed + 10);
    const auto lsm_get_order = make_order(lsm_n, seed + 11);
    std::vector<std::string> lsm_miss_keys;
    lsm_miss_keys.reserve(static_cast<size_t>(lsm_n));
    for (int i = 0; i < lsm_n; ++i) {
        char buf[32];
        std::snprintf(buf, sizeof(buf), "miss_%08d", i);
        lsm_miss_keys.emplace_back(buf);
    }

    const auto lsm_root = std::filesystem::temp_directory_path() / "tinykv_cli_bench_lsm";
    std::error_code ec;
    std::filesystem::remove_all(lsm_root, ec);
    std::filesystem::create_directories(lsm_root, ec);

    tinykv::LsmOptions lsm_opts;
    lsm_opts.memtable_budget_bytes = 64 * 1024; // ~4 flushes per 4000 keys
    lsm_opts.sst_block_size = 4096;
    lsm_opts.bloom_bits_per_key = 10;
    lsm_opts.l0_compaction_trigger = 4;
    lsm_opts.sync_wal = false;
    lsm_opts.sync_sst = false;

    auto lsm_put_nosync = measure_batch(1, repeats, lsm_n, [&]() {
        const auto dir = lsm_root / "put_run";
        std::error_code rec;
        std::filesystem::remove_all(dir, rec);
        std::unique_ptr<tinykv::LsmStore> db;
        auto st = tinykv::LsmStore::Open(dir.string(), lsm_opts, &db);
        if (!st.ok()) std::abort();
        for (int idx : lsm_put_order) {
            st = db->Put(lsm_keys[static_cast<size_t>(idx)], val);
            if (!st.ok()) std::abort();
        }
        do_not_optimize(db->Stats().puts);
        db.reset();
        std::filesystem::remove_all(dir, rec);
    });

    // Build one steady-state compacted SSTable fixture for hit & Bloom-miss point lookups.
    const auto sst_dir = lsm_root / "sst_fixture";
    std::filesystem::remove_all(sst_dir, ec);
    std::unique_ptr<tinykv::LsmStore> sst_db;
    {
        auto st = tinykv::LsmStore::Open(sst_dir.string(), lsm_opts, &sst_db);
        if (!st.ok()) {
            std::cerr << "FAIL: LsmStore::Open: " << st.ToString() << "\n";
            return 1;
        }
        for (int idx : lsm_put_order) {
            st = sst_db->Put(lsm_keys[static_cast<size_t>(idx)], val);
            if (!st.ok()) return 1;
        }
        if (!sst_db->Flush().ok() || !sst_db->Compact().ok()) return 1;
    }

    auto lsm_get_hit_sst = measure_batch(2, repeats, lsm_n, [&]() {
        std::string out;
        size_t hits = 0;
        for (int idx : lsm_get_order) {
            if (sst_db->Get(lsm_keys[static_cast<size_t>(idx)], &out).ok()) ++hits;
        }
        if (hits != static_cast<size_t>(lsm_n)) std::abort();
        do_not_optimize(hits);
    });

    const auto before_miss_stats = sst_db->Stats();
    auto lsm_get_miss_bloom = measure_batch(2, repeats, lsm_n, [&]() {
        std::string out;
        size_t misses = 0;
        for (int idx : lsm_get_order) {
            if (sst_db->Get(lsm_miss_keys[static_cast<size_t>(idx)], &out).IsNotFound()) ++misses;
        }
        if (misses != static_cast<size_t>(lsm_n)) std::abort();
        do_not_optimize(misses);
    });
    const auto after_miss_stats = sst_db->Stats();
    const uint64_t bloom_checks_delta =
            after_miss_stats.bloom_checks - before_miss_stats.bloom_checks;
    const uint64_t bloom_rejects_delta =
            after_miss_stats.bloom_rejects - before_miss_stats.bloom_rejects;
    const double bloom_reject_pct = bloom_checks_delta > 0
                                            ? (static_cast<double>(bloom_rejects_delta) * 100.0 /
                                               static_cast<double>(bloom_checks_delta))
                                            : 0.0;
    sst_db.reset();

    // WAL crash-recovery benchmark: reopen store with lsm_n/2 uncommitted WAL records.
    const int wal_n = lsm_n / 2;
    const auto wal_dir = lsm_root / "wal_fixture";
    std::filesystem::remove_all(wal_dir, ec);
    {
        tinykv::LsmOptions wal_opts = lsm_opts;
        wal_opts.memtable_budget_bytes = 16 * 1024 * 1024; // Keep all records in WAL + MemTable.
        std::unique_ptr<tinykv::LsmStore> wdb;
        if (!tinykv::LsmStore::Open(wal_dir.string(), wal_opts, &wdb).ok()) return 1;
        for (int i = 0; i < wal_n; ++i) {
            if (!wdb->Put(lsm_keys[static_cast<size_t>(i)], val).ok()) return 1;
        }
    }
    auto lsm_wal_recovery = measure_batch(1, repeats, wal_n, [&]() {
        tinykv::LsmOptions wal_opts = lsm_opts;
        wal_opts.memtable_budget_bytes = 16 * 1024 * 1024;
        std::unique_ptr<tinykv::LsmStore> rdb;
        if (!tinykv::LsmStore::Open(wal_dir.string(), wal_opts, &rdb).ok()) std::abort();
        if (rdb->Stats().wal_replayed_records != static_cast<uint64_t>(wal_n)) std::abort();
        do_not_optimize(rdb->Stats().wal_replayed_records);
    });
    std::filesystem::remove_all(lsm_root, ec);

    auto print_row = [](const char* name, const Stats& s) {
        std::printf("%-26s median=%8.2f ns/op  p95=%8.2f  p99=%8.2f  mops=%.3f  spread=%.1f%%\n",
                    name, s.median_ns, s.p95_ns, s.p99_ns, s.mops_s, s.spread_pct);
    };
    std::printf(
            "TinyKV MemTable + LSM Phase 2 CLI Benchmark (N=%d, lsm_N=%d, repeats=%d, "
            "bytes/entry=%.1f, bloom_reject=%.2f%%)\n",
            n, lsm_n, repeats, memtable_bytes_per_entry, bloom_reject_pct);
    print_row("memtable_seq_put", mt_seq_put);
    print_row("memtable_rand_put", mt_rand_put);
    print_row("std_map_rand_put", stdmap_rand_put);
    print_row("memtable_rand_get", mt_rand_get);
    print_row("memtable_iter_scan", mt_iter_scan);
    print_row("std_map_rand_get", stdmap_rand_get);
    print_row("std_umap_rand_get", umap_rand_get);
    print_row("memtable_4t_90r10w", mt_concurrent);
    print_row("lsm_put_nosync", lsm_put_nosync);
    print_row("lsm_get_hit_sst", lsm_get_hit_sst);
    print_row("lsm_get_miss_bloom", lsm_get_miss_bloom);
    print_row("lsm_wal_recovery", lsm_wal_recovery);

    if (!json_out.empty()) {
        xlab::bench::Report rep("tinykv", "TinyKV MemTable & LSM Phase 2 Benchmark (CLI)", seed,
                                "1.1");
        rep.set_env(os_label, cpu_model, git_sha);
        if (!host_fp.empty()) rep.add_env("host_fingerprint", host_fp);
        rep.set_suite("quick");
        rep.add_summary("entries", n);
        rep.add_summary("lsm_entries", lsm_n);
        rep.add_summary("repeats", repeats);
        rep.add_summary("memtable_bytes_per_entry",
                        std::round(memtable_bytes_per_entry * 10.0) / 10.0);
        rep.add_summary("lsm_bloom_reject_pct", std::round(bloom_reject_pct * 100.0) / 100.0);
        rep.add_note(
                "Fixed-size pre-generated keys; MemTable iterator SeekToFirst() + LSM Phase 2 "
                "(WAL/SSTable/10-bit Bloom/Compaction/Recovery) verified.");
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

        auto& lsm_sec = rep.add_section(
                "LSM Phase 2: WAL + SSTable + Bloom + Recovery (N=" + std::to_string(lsm_n) + ")");
        add_stats(lsm_sec, "lsm_put_nosync", lsm_put_nosync);
        add_stats(lsm_sec, "lsm_get_hit_sst", lsm_get_hit_sst);
        add_stats(lsm_sec, "lsm_get_miss_bloom", lsm_get_miss_bloom);
        add_stats(lsm_sec, "lsm_wal_recovery", lsm_wal_recovery);

        rep.write_atomic(json_out);
        std::printf("BENCH_REPORT=%s\n", json_out.c_str());
    }
    return 0;
}
