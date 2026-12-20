#ifndef TINYKV_SSTABLE_SSTABLE_HPP_
#define TINYKV_SSTABLE_SSTABLE_HPP_

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

#include "tinykv/common/slice.hpp"
#include "tinykv/common/status.hpp"
#include "tinykv/wal/wal.hpp"

namespace tinykv {

struct SstEntry {
    std::string key;
    std::string value;
    RecordType type = RecordType::kPut;
    uint64_t sequence = 0;
};

enum class LookupState : uint8_t {
    kNotFound = 0,
    kFound = 1,
    kDeleted = 2,
};

struct SstOptions {
    size_t block_size = 4096;
    size_t bloom_bits_per_key = 10;
    bool sync_on_finish = true;
};

// Immutable block-based SSTable builder with per-block CRC32C, Bloom filter,
// sparse index block, and fixed 48-byte footer.
class SstBuilder {
public:
    explicit SstBuilder(SstOptions options = {});

    // Keys must be added in strictly ascending bytewise order.
    [[nodiscard]] auto Add(const Slice& key, const Slice& value, RecordType type,
                           uint64_t sequence) -> Status;

    // Atomically write temp file, fsync (if configured), and rename into path.
    [[nodiscard]] auto Finish(const std::string& path) -> Status;

    [[nodiscard]] auto EntryCount() const noexcept -> uint64_t { return entry_count_; }

private:
    struct IndexEntry {
        std::string last_key;
        uint64_t offset = 0;
        uint64_t size = 0;
    };

    void FlushCurrentBlock();

    SstOptions options_;
    std::string data_bytes_;
    std::string current_block_;
    std::string last_key_;
    bool has_last_key_ = false;
    uint64_t entry_count_ = 0;
    std::vector<IndexEntry> index_;
    std::vector<uint64_t> key_hashes_;
};

// Read-only SSTable reader supporting Bloom-filtered binary search and full scan.
class SstReader {
public:
    SstReader() = default;

    [[nodiscard]] auto Open(const std::string& path) -> Status;

    // Point lookup: checks Bloom filter first, then binary-searches index and
    // verifies target data block CRC32C before decoding.
    [[nodiscard]] auto Get(const Slice& key, std::string* value, LookupState* state,
                           bool* bloom_rejected = nullptr) const -> Status;

    // Read all entries in sorted key order (verifying every block CRC32C).
    [[nodiscard]] auto ReadAll(std::vector<SstEntry>* out) const -> Status;

    [[nodiscard]] auto EntryCount() const noexcept -> uint64_t { return entry_count_; }
    [[nodiscard]] auto FileSize() const noexcept -> uint64_t { return file_size_; }
    [[nodiscard]] auto BlockCount() const noexcept -> size_t { return index_.size(); }
    [[nodiscard]] auto Path() const noexcept -> const std::string& { return path_; }

private:
    struct IndexEntry {
        std::string last_key;
        uint64_t offset = 0;
        uint64_t size = 0;
    };

    [[nodiscard]] auto BloomMayContain(const Slice& key) const noexcept -> bool;
    [[nodiscard]] auto ReadBlock(size_t block_idx, std::vector<SstEntry>* entries) const -> Status;

    std::string path_;
    uint64_t file_size_ = 0;
    uint64_t entry_count_ = 0;
    std::vector<IndexEntry> index_;
    std::vector<uint8_t> bloom_bits_;
    uint32_t bloom_k_ = 0;
};

} // namespace tinykv

#endif // TINYKV_SSTABLE_SSTABLE_HPP_
