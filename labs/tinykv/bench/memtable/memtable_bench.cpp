#include <benchmark/benchmark.h>

#include <cstdint>
#include <map>
#include <memory>
#include <random>
#include <string>
#include <unordered_map>
#include <vector>

#include "tinykv/memtable/memtable.hpp"

namespace tinykv {
namespace {

std::vector<std::string> MakeSequentialKeys(int count) {
    std::vector<std::string> keys;
    keys.reserve(static_cast<size_t>(count));
    for (int i = 0; i < count; ++i) {
        char buf[32];
        std::snprintf(buf, sizeof(buf), "key_%08d", i);
        keys.emplace_back(buf);
    }
    return keys;
}

std::vector<int> MakeShuffledIndices(int count, uint32_t seed) {
    std::vector<int> idx(static_cast<size_t>(count));
    for (int i = 0; i < count; ++i) idx[static_cast<size_t>(i)] = i;
    std::mt19937 rng(seed);
    std::shuffle(idx.begin(), idx.end(), rng);
    return idx;
}

// Benchmark: Sequential Put of N entries (fresh MemTable per iteration; pre-generated keys).
void BM_SeqPut(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const std::string val(32, 'v');

    for (auto _ : state) {
        MemTable mt;
        for (int i = 0; i < n; ++i) {
            mt.Put(keys[static_cast<size_t>(i)], val);
        }
        benchmark::DoNotOptimize(mt.ApproximateMemoryUsage());
    }
    state.SetItemsProcessed(state.iterations() * static_cast<int64_t>(n));
}
BENCHMARK(BM_SeqPut)->Arg(1000)->Arg(10000);

// Benchmark: Random Put of N entries (fresh MemTable per iteration; pre-shuffled keys).
void BM_RandomPut(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const auto order = MakeShuffledIndices(n, 20261219U);
    const std::string val(32, 'v');

    for (auto _ : state) {
        MemTable mt;
        for (int idx : order) {
            mt.Put(keys[static_cast<size_t>(idx)], val);
        }
        benchmark::DoNotOptimize(mt.ApproximateMemoryUsage());
    }
    state.SetItemsProcessed(state.iterations() * static_cast<int64_t>(n));
}
BENCHMARK(BM_RandomPut)->Arg(1000)->Arg(10000);

// Benchmark: Random Get over N pre-populated entries (100% hits, pre-generated query order).
void BM_RandomGet(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const auto fill_order = MakeShuffledIndices(n, 42U);
    const auto query_order = MakeShuffledIndices(n, 1337U);
    const std::string val(32, 'v');

    MemTable mt;
    for (int idx : fill_order) {
        mt.Put(keys[static_cast<size_t>(idx)], val);
    }

    std::string out;
    size_t pos = 0;
    for (auto _ : state) {
        const auto& key = keys[static_cast<size_t>(query_order[pos])];
        benchmark::DoNotOptimize(mt.Get(key, &out));
        pos = (pos + 1 == query_order.size()) ? 0 : pos + 1;
    }
    state.SetItemsProcessed(state.iterations());
}
BENCHMARK(BM_RandomGet)->Arg(1000)->Arg(10000);

// Benchmark: Sequential Get with proper modulo wraparound (no out-of-range miss drift).
void BM_SeqGet(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const std::string val(32, 'v');

    MemTable mt;
    for (int i = 0; i < n; ++i) {
        mt.Put(keys[static_cast<size_t>(i)], val);
    }

    std::string out;
    int i = 0;
    for (auto _ : state) {
        benchmark::DoNotOptimize(mt.Get(keys[static_cast<size_t>(i)], &out));
        i = (i + 1 == n) ? 0 : i + 1;
    }
    state.SetItemsProcessed(state.iterations());
}
BENCHMARK(BM_SeqGet)->Arg(1000)->Arg(10000);

// Benchmark: Full forward iterator traversal (properly calls SeekToFirst()).
void BM_IteratorTraversal(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const std::string val(32, 'v');

    MemTable mt;
    for (int i = 0; i < n; ++i) {
        mt.Put(keys[static_cast<size_t>(i)], val);
    }

    for (auto _ : state) {
        int64_t visited = 0;
        auto it = mt.NewIterator();
        for (it.SeekToFirst(); it.Valid(); it.Next()) {
            benchmark::DoNotOptimize(it.CurrentKey());
            ++visited;
        }
        if (visited != n) {
            state.SkipWithError("iterator visited unexpected entry count");
            break;
        }
    }
    state.SetItemsProcessed(state.iterations() * static_cast<int64_t>(n));
}
BENCHMARK(BM_IteratorTraversal)->Arg(1000)->Arg(10000);

// Comparison baselines: std::map & std::unordered_map on identical keysets.
void BM_StdMapPut(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const auto order = MakeShuffledIndices(n, 20261219U);
    const std::string val(32, 'v');

    for (auto _ : state) {
        std::map<std::string, std::string> m;
        for (int idx : order) {
            m.emplace(keys[static_cast<size_t>(idx)], val);
        }
        benchmark::DoNotOptimize(m.size());
    }
    state.SetItemsProcessed(state.iterations() * static_cast<int64_t>(n));
}
BENCHMARK(BM_StdMapPut)->Arg(1000)->Arg(10000);

void BM_StdMapGet(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const auto query_order = MakeShuffledIndices(n, 1337U);
    const std::string val(32, 'v');

    std::map<std::string, std::string> m;
    for (int i = 0; i < n; ++i) m.emplace(keys[static_cast<size_t>(i)], val);

    size_t pos = 0;
    for (auto _ : state) {
        benchmark::DoNotOptimize(m.find(keys[static_cast<size_t>(query_order[pos])]));
        pos = (pos + 1 == query_order.size()) ? 0 : pos + 1;
    }
    state.SetItemsProcessed(state.iterations());
}
BENCHMARK(BM_StdMapGet)->Arg(1000)->Arg(10000);

void BM_StdUnorderedMapGet(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const auto query_order = MakeShuffledIndices(n, 1337U);
    const std::string val(32, 'v');

    std::unordered_map<std::string, std::string> m;
    m.reserve(static_cast<size_t>(n));
    for (int i = 0; i < n; ++i) m.emplace(keys[static_cast<size_t>(i)], val);

    size_t pos = 0;
    for (auto _ : state) {
        benchmark::DoNotOptimize(m.find(keys[static_cast<size_t>(query_order[pos])]));
        pos = (pos + 1 == query_order.size()) ? 0 : pos + 1;
    }
    state.SetItemsProcessed(state.iterations());
}
BENCHMARK(BM_StdUnorderedMapGet)->Arg(1000)->Arg(10000);

// Memory usage benchmark: fresh MemTable per iteration; reports bytes/entry counter.
void BM_MemoryUsage(benchmark::State& state) {
    const int n = static_cast<int>(state.range(0));
    const auto keys = MakeSequentialKeys(n);
    const std::string val(32, 'v');
    size_t last_bytes = 0;

    for (auto _ : state) {
        MemTable mt;
        for (int i = 0; i < n; ++i) {
            mt.Put(keys[static_cast<size_t>(i)], val);
        }
        last_bytes = mt.ApproximateMemoryUsage();
        benchmark::DoNotOptimize(last_bytes);
    }
    state.counters["bytes_total"] = static_cast<double>(last_bytes);
    state.counters["bytes_per_entry"] = static_cast<double>(last_bytes) / static_cast<double>(n);
}
BENCHMARK(BM_MemoryUsage)->Arg(1000)->Arg(10000);

}  // namespace
}  // namespace tinykv

BENCHMARK_MAIN();
