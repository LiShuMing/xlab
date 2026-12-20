#ifndef TINYKV_WAL_WAL_HPP_
#define TINYKV_WAL_WAL_HPP_

#include <cstdint>
#include <fstream>
#include <functional>
#include <string>

#include "tinykv/common/slice.hpp"
#include "tinykv/common/status.hpp"

namespace tinykv {

enum class RecordType : uint8_t {
    kPut = 1,
    kDelete = 2,
};

struct WalRecord {
    RecordType type = RecordType::kPut;
    uint64_t sequence = 0;
    std::string key;
    std::string value;
};

// Append-only CRC32C-framed Write-Ahead Log.
// Record layout: [crc32c: u32][payload_len: u32][type: u8][seq: u64][klen: u32][vlen: u32][k][v]
class WalWriter {
public:
    WalWriter() = default;
    ~WalWriter();

    WalWriter(const WalWriter&) = delete;
    WalWriter& operator=(const WalWriter&) = delete;

    [[nodiscard]] auto Open(const std::string& path, bool truncate = false) -> Status;
    [[nodiscard]] auto AppendPut(uint64_t sequence, const Slice& key, const Slice& value) -> Status;
    [[nodiscard]] auto AppendDelete(uint64_t sequence, const Slice& key) -> Status;
    [[nodiscard]] auto Sync() -> Status;
    void Close();

    [[nodiscard]] auto BytesWritten() const noexcept -> uint64_t { return bytes_written_; }
    [[nodiscard]] auto Path() const noexcept -> const std::string& { return path_; }

private:
    [[nodiscard]] auto AppendRecord(RecordType type, uint64_t sequence, const Slice& key,
                                    const Slice& value) -> Status;

    std::string path_;
    std::ofstream stream_;
    uint64_t bytes_written_ = 0;
};

class WalReader {
public:
    explicit WalReader(std::string path) : path_(std::move(path)) {}

    // Replay all valid records in order.
    // When allow_truncated_tail is true, an incomplete final record (simulating crash mid-write)
    // stops cleanly at the last valid record; CRC mismatch in complete frames always errors.
    // If valid_bytes is non-null, writes the exact byte offset of the end of the last valid record.
    [[nodiscard]] auto Replay(const std::function<void(const WalRecord&)>& visitor,
                              bool allow_truncated_tail = false, uint64_t* records_read = nullptr,
                              uint64_t* valid_bytes = nullptr) const -> Status;

private:
    std::string path_;
};

} // namespace tinykv

#endif // TINYKV_WAL_WAL_HPP_
