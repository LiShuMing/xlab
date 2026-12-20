#ifndef TINYKV_DB_LSM_STORE_HPP_
#define TINYKV_DB_LSM_STORE_HPP_

#include <cstddef>
#include <cstdint>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include "tinykv/common/slice.hpp"
#include "tinykv/common/status.hpp"
#include "tinykv/memtable/memtable.hpp"
#include "tinykv/sstable/sstable.hpp"
#include "tinykv/wal/wal.hpp"

namespace tinykv {

struct LsmOptions {
    // Approximate MemTable memory budget before automatic flush to L0 SSTable.
    size_t memtable_budget_bytes = 64 * 1024;
    // Target SSTable data block size in bytes.
    size_t sst_block_size = 4096;
    // Bloom filter bits per key (0 disables Bloom filter).
    size_t bloom_bits_per_key = 10;
    // Trigger full compaction automatically once live SSTable count reaches this threshold (0 = off).
    size_t l0_compaction_trigger = 4;
    // Call fsync on every Put/Delete WAL append when true.
    bool sync_wal = false;
    // Call fsync on SSTable and MANIFEST creation when true.
    bool sync_sst = true;
    // Allow ignoring an incomplete final WAL frame during crash recovery.
    bool allow_truncated_wal_tail = false;
};

struct LsmStats {
    uint64_t puts = 0;
    uint64_t deletes = 0;
    uint64_t gets = 0;
    uint64_t flushes = 0;
    uint64_t compactions = 0;
    uint64_t wal_replayed_records = 0;
    uint64_t bloom_checks = 0;
    uint64_t bloom_rejects = 0;
    size_t memtable_entries = 0;
    size_t sst_count = 0;
    uint64_t sst_total_bytes = 0;
};

// Phase 2 LSM-Tree storage engine:
//   Write path: CRC32C WAL -> MemTable (with tombstones) -> atomic SSTable flush -> compaction.
//   Read path:  MemTable -> newest-to-oldest SSTables (Bloom filter + sparse index + block CRC32C).
//   Recovery:   atomic MANIFEST + WAL replay.
class LsmStore {
public:
    ~LsmStore();

    LsmStore(const LsmStore&) = delete;
    LsmStore& operator=(const LsmStore&) = delete;

    [[nodiscard]] static auto Open(const std::string& dir_path, const LsmOptions& options,
                                   std::unique_ptr<LsmStore>* out) -> Status;

    [[nodiscard]] auto Put(const Slice& key, const Slice& value) -> Status;
    [[nodiscard]] auto Delete(const Slice& key) -> Status;
    [[nodiscard]] auto Get(const Slice& key, std::string* value) -> Status;

    // Flush the active MemTable into an immutable SSTable and rotate the WAL.
    [[nodiscard]] auto Flush() -> Status;

    // Merge all immutable SSTables into a single compacted SSTable, dropping shadowed
    // versions and bottommost tombstones.
    [[nodiscard]] auto Compact() -> Status;

    [[nodiscard]] auto Stats() const -> LsmStats;

private:
    struct LiveTable {
        uint64_t file_id = 0;
        std::string filename;
        std::unique_ptr<SstReader> reader;
    };

    LsmStore(std::string dir_path, LsmOptions options);

    [[nodiscard]] auto RecoverLocked() -> Status;
    [[nodiscard]] auto FlushLocked() -> Status;
    [[nodiscard]] auto CompactLocked() -> Status;
    [[nodiscard]] auto WriteManifestLocked() -> Status;
    [[nodiscard]] auto LoadManifestLocked(std::vector<std::string>* sst_names) -> Status;
    void ApplyToMemTableLocked(RecordType type, uint64_t sequence, const Slice& key,
                               const Slice& value);

    std::string dir_path_;
    LsmOptions options_;
    mutable std::mutex mutex_;
    std::unique_ptr<MemTable> memtable_;
    WalWriter wal_;
    std::vector<LiveTable> tables_; // ordered newest-first
    uint64_t next_seq_ = 1;
    uint64_t next_file_id_ = 1;
    LsmStats stats_;
};

} // namespace tinykv

#endif // TINYKV_DB_LSM_STORE_HPP_
