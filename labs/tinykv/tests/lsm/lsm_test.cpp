#include <gtest/gtest.h>

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <map>
#include <random>
#include <string>
#include <vector>

#include "tinykv/db/lsm_store.hpp"
#include "tinykv/sstable/sstable.hpp"
#include "tinykv/util/coding.hpp"
#include "tinykv/wal/wal.hpp"

namespace tinykv {
namespace {

class TempDir {
public:
    explicit TempDir(const std::string& tag) {
        static uint64_t counter = 0;
        path_ = std::filesystem::temp_directory_path() /
                ("tinykv_lsm_test_" + tag + "_" + std::to_string(++counter));
        std::filesystem::remove_all(path_);
        std::filesystem::create_directories(path_);
    }
    ~TempDir() { std::filesystem::remove_all(path_); }
    auto str() const -> std::string { return path_.string(); }

private:
    std::filesystem::path path_;
};

TEST(CodingTest, Crc32cStandardVectorAndFixedCodec) {
    // Standard Castagnoli CRC32C check value for ASCII "123456789" is 0xE3069283.
    EXPECT_EQ(Crc32c("123456789", 9), 0xE3069283U);
    uint32_t part = Crc32c("1234", 4);
    EXPECT_EQ(Crc32cExtend(part, "56789", 5), 0xE3069283U);

    std::string buf;
    AppendFixed32(&buf, 0x12345678U);
    AppendFixed64(&buf, 0x0123456789ABCDEFULL);
    ASSERT_EQ(buf.size(), 12U);
    EXPECT_EQ(DecodeFixed32(buf.data()), 0x12345678U);
    EXPECT_EQ(DecodeFixed64(buf.data() + 4), 0x0123456789ABCDEFULL);
}

TEST(WalTest, RoundTripCorruptionAndTruncatedTail) {
    TempDir dir("wal");
    const std::string path = dir.str() + "/test.wal";

    {
        WalWriter writer;
        ASSERT_TRUE(writer.Open(path, true).ok());
        ASSERT_TRUE(writer.AppendPut(1, "alpha", "one").ok());
        ASSERT_TRUE(writer.AppendPut(2, "beta", "two").ok());
        ASSERT_TRUE(writer.AppendDelete(3, "alpha").ok());
        ASSERT_TRUE(writer.Sync().ok());
        EXPECT_GT(writer.BytesWritten(), 0U);
    }

    std::vector<WalRecord> replayed;
    uint64_t count = 0;
    WalReader reader(path);
    ASSERT_TRUE(
            reader.Replay([&](const WalRecord& r) { replayed.push_back(r); }, false, &count).ok());
    ASSERT_EQ(count, 3U);
    EXPECT_EQ(replayed[0].type, RecordType::kPut);
    EXPECT_EQ(replayed[0].sequence, 1U);
    EXPECT_EQ(replayed[0].key, "alpha");
    EXPECT_EQ(replayed[0].value, "one");
    EXPECT_EQ(replayed[2].type, RecordType::kDelete);
    EXPECT_EQ(replayed[2].key, "alpha");

    // Append partial garbage tail: strict fails, allow_truncated_tail recovers first 3 records.
    {
        std::ofstream app(path, std::ios::binary | std::ios::app);
        const char partial[5] = {1, 2, 3, 4, 5};
        app.write(partial, sizeof(partial));
    }
    EXPECT_TRUE(
            reader.Replay([](const WalRecord&) {}, /*allow_truncated_tail=*/false).IsCorruption());
    replayed.clear();
    ASSERT_TRUE(reader.Replay([&](const WalRecord& r) { replayed.push_back(r); },
                              /*allow_truncated_tail=*/true, &count)
                        .ok());
    EXPECT_EQ(count, 3U);

    // Flip a byte inside record 1 payload: both modes must report Corruption.
    {
        std::fstream rw(path, std::ios::binary | std::ios::in | std::ios::out);
        rw.seekp(10, std::ios::beg);
        char byte = 0;
        rw.read(&byte, 1);
        byte ^= 0x55;
        rw.seekp(10, std::ios::beg);
        rw.write(&byte, 1);
    }
    EXPECT_TRUE(
            reader.Replay([](const WalRecord&) {}, /*allow_truncated_tail=*/true).IsCorruption());
}

TEST(SstTest, BuildReadBloomRejectAndCorruptionDetection) {
    TempDir dir("sst");
    const std::string path = dir.str() + "/table.sst";

    SstOptions opts;
    opts.block_size = 256;
    opts.bloom_bits_per_key = 10;
    SstBuilder builder(opts);
    for (int i = 0; i < 200; ++i) {
        char kbuf[32], vbuf[32];
        std::snprintf(kbuf, sizeof(kbuf), "k_%05d", i);
        std::snprintf(vbuf, sizeof(vbuf), "v_%05d", i);
        RecordType type = (i % 10 == 0) ? RecordType::kDelete : RecordType::kPut;
        ASSERT_TRUE(builder.Add(kbuf, type == RecordType::kPut ? Slice(vbuf) : Slice(), type,
                                static_cast<uint64_t>(i + 1))
                            .ok());
    }
    // Non-ascending key must be rejected.
    EXPECT_TRUE(builder.Add("k_00000", "bad", RecordType::kPut, 999).IsInvalidArgument());
    ASSERT_TRUE(builder.Finish(path).ok());

    SstReader reader;
    ASSERT_TRUE(reader.Open(path).ok());
    EXPECT_EQ(reader.EntryCount(), 200U);
    EXPECT_GT(reader.BlockCount(), 1U);

    for (int i = 0; i < 200; ++i) {
        char kbuf[32], vbuf[32];
        std::snprintf(kbuf, sizeof(kbuf), "k_%05d", i);
        std::snprintf(vbuf, sizeof(vbuf), "v_%05d", i);
        std::string val;
        LookupState state = LookupState::kNotFound;
        ASSERT_TRUE(reader.Get(kbuf, &val, &state).ok());
        if (i % 10 == 0) {
            EXPECT_EQ(state, LookupState::kDeleted);
        } else {
            EXPECT_EQ(state, LookupState::kFound);
            EXPECT_EQ(val, vbuf);
        }
    }

    // Negative lookups: Bloom filter (10 bits/key -> ~1% FP) should reject almost all misses.
    int rejected = 0;
    for (int i = 0; i < 500; ++i) {
        char kbuf[32];
        std::snprintf(kbuf, sizeof(kbuf), "miss_%05d", i);
        LookupState state = LookupState::kFound;
        bool bloom_rej = false;
        ASSERT_TRUE(reader.Get(kbuf, nullptr, &state, &bloom_rej).ok());
        EXPECT_EQ(state, LookupState::kNotFound);
        if (bloom_rej) ++rejected;
    }
    EXPECT_GT(rejected, 450);

    // Corrupt first byte of data region -> Get / ReadAll must fail with Corruption.
    {
        std::fstream rw(path, std::ios::binary | std::ios::in | std::ios::out);
        char b = 0;
        rw.read(&b, 1);
        b ^= 0xFF;
        rw.seekp(0, std::ios::beg);
        rw.write(&b, 1);
    }
    std::vector<SstEntry> all;
    EXPECT_TRUE(reader.ReadAll(&all).IsCorruption());
}

TEST(LsmStoreTest, FlushCompactRecoveryAndDifferentialOracle) {
    TempDir dir("lsm_oracle");
    LsmOptions opts;
    // Arena allocates in 4 KiB chunks; 12 KiB flushes every ~80 writes so WAL
    // buffering, multi-SST reads, and L0 compaction are all exercised realistically.
    opts.memtable_budget_bytes = 12 * 1024;
    opts.sst_block_size = 512;
    opts.l0_compaction_trigger = 4;
    opts.sync_wal = false;
    opts.sync_sst = true;

    std::unique_ptr<LsmStore> store;
    ASSERT_TRUE(LsmStore::Open(dir.str(), opts, &store).ok());

    std::map<std::string, std::string> oracle;
    std::mt19937 rng(20261220);

    for (int step = 0; step < 1500; ++step) {
        const int key_id = static_cast<int>(rng() % 180);
        char kbuf[32];
        std::snprintf(kbuf, sizeof(kbuf), "key_%04d", key_id);
        const std::string key(kbuf);
        const int action = static_cast<int>(rng() % 10);

        if (action < 6) {
            const std::string val = "val_" + std::to_string(step) + "_" + std::to_string(rng());
            ASSERT_TRUE(store->Put(key, val).ok());
            oracle[key] = val;
        } else if (action < 8) {
            ASSERT_TRUE(store->Delete(key).ok());
            oracle.erase(key);
        } else {
            std::string got;
            Status st = store->Get(key, &got);
            auto it = oracle.find(key);
            if (it == oracle.end()) {
                EXPECT_TRUE(st.IsNotFound()) << "step=" << step << " key=" << key;
            } else {
                ASSERT_TRUE(st.ok()) << "step=" << step << " key=" << key;
                EXPECT_EQ(got, it->second);
            }
        }

        // Periodically close and reopen to exercise WAL + MANIFEST crash recovery.
        if (step == 500 || step == 1000) {
            if (store->Stats().memtable_entries == 0) {
                const std::string ckey = "key_0000";
                const std::string cval = "wal_canary_" + std::to_string(step);
                ASSERT_TRUE(store->Put(ckey, cval).ok());
                oracle[ckey] = cval;
            }
            store.reset();
            ASSERT_TRUE(LsmStore::Open(dir.str(), opts, &store).ok());
            EXPECT_GT(store->Stats().wal_replayed_records, 0U);
        }
    }

    // Verify full keyspace before compaction, after flush, after compaction, and after reopen.
    auto verify_all = [&]() {
        for (int key_id = 0; key_id < 200; ++key_id) {
            char kbuf[32];
            std::snprintf(kbuf, sizeof(kbuf), "key_%04d", key_id);
            std::string got;
            Status st = store->Get(kbuf, &got);
            auto it = oracle.find(kbuf);
            if (it == oracle.end()) {
                EXPECT_TRUE(st.IsNotFound()) << "key=" << kbuf;
            } else {
                ASSERT_TRUE(st.ok()) << "key=" << kbuf;
                EXPECT_EQ(got, it->second);
            }
        }
    };

    verify_all();
    ASSERT_TRUE(store->Flush().ok());
    const auto before_compact = store->Stats();
    EXPECT_GT(before_compact.flushes, 0U);
    ASSERT_TRUE(store->Compact().ok());
    const auto after_compact = store->Stats();
    EXPECT_LE(after_compact.sst_count, 1U);
    EXPECT_GT(after_compact.compactions, 0U);
    verify_all();

    // Final reopen after compaction with empty WAL.
    store.reset();
    ASSERT_TRUE(LsmStore::Open(dir.str(), opts, &store).ok());
    EXPECT_EQ(store->Stats().wal_replayed_records, 0U);
    verify_all();
}

TEST(LsmStoreTest, CrashRecoveryWithTruncatedWalTail) {
    TempDir dir("lsm_wal_crash");
    LsmOptions opts;
    opts.memtable_budget_bytes = 64 * 1024;
    opts.sync_wal = false;
    opts.sync_sst = false;

    {
        std::unique_ptr<LsmStore> store;
        ASSERT_TRUE(LsmStore::Open(dir.str(), opts, &store).ok());
        ASSERT_TRUE(store->Put("persisted_k", "v1").ok());
        ASSERT_TRUE(store->Flush().ok());
        ASSERT_TRUE(store->Put("wal_k1", "v2").ok());
        ASSERT_TRUE(store->Put("wal_k2", "v3").ok());
        ASSERT_TRUE(store->Delete("persisted_k").ok());
    }

    // Simulate torn tail bytes after crash on wal.log.
    {
        std::ofstream wal(dir.str() + "/wal.log", std::ios::binary | std::ios::app);
        const char torn[] = {'\xde', '\xad', '\xbe', '\xef', '\x01'};
        wal.write(torn, sizeof(torn));
    }

    // Strict mode must fail loud on torn tail bytes.
    {
        std::unique_ptr<LsmStore> strict_store;
        EXPECT_TRUE(LsmStore::Open(dir.str(), opts, &strict_store).IsCorruption());
    }

    // Recovery mode drops torn tail, truncates wal.log cleanly, and preserves subsequent writes.
    LsmOptions recover_opts = opts;
    recover_opts.allow_truncated_wal_tail = true;
    std::unique_ptr<LsmStore> recovered;
    ASSERT_TRUE(LsmStore::Open(dir.str(), recover_opts, &recovered).ok());
    EXPECT_EQ(recovered->Stats().wal_replayed_records, 3U);
    std::string val;
    EXPECT_TRUE(recovered->Get("persisted_k", &val).IsNotFound());
    ASSERT_TRUE(recovered->Get("wal_k1", &val).ok());
    EXPECT_EQ(val, "v2");
    ASSERT_TRUE(recovered->Get("wal_k2", &val).ok());
    EXPECT_EQ(val, "v3");
    ASSERT_TRUE(recovered->Put("wal_k3", "v4_after_heal").ok());
    recovered.reset();

    // After healing, even strict reopen must cleanly replay all 4 WAL records.
    ASSERT_TRUE(LsmStore::Open(dir.str(), opts, &recovered).ok());
    EXPECT_EQ(recovered->Stats().wal_replayed_records, 4U);
    ASSERT_TRUE(recovered->Get("wal_k3", &val).ok());
    EXPECT_EQ(val, "v4_after_heal");
}

} // namespace
} // namespace tinykv
