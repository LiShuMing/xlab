#include "tinykv/wal/wal.hpp"

#include <limits>
#include <vector>

#include "tinykv/util/coding.hpp"

namespace tinykv {
namespace {

constexpr size_t kFrameHeaderBytes = 8;    // crc32c (4) + payload_len (4)
constexpr size_t kPayloadHeaderBytes = 17; // type (1) + seq (8) + klen (4) + vlen (4)

} // namespace

WalWriter::~WalWriter() {
    Close();
}

auto WalWriter::Open(const std::string& path, bool truncate) -> Status {
    Close();
    path_ = path;
    std::ios::openmode mode = std::ios::binary | std::ios::out;
    mode |= truncate ? std::ios::trunc : std::ios::app;
    stream_.open(path_, mode);
    if (!stream_.is_open()) {
        return Status::IOError("failed to open WAL for writing: " + path_);
    }
    bytes_written_ = 0;
    return Status::OK();
}

auto WalWriter::AppendPut(uint64_t sequence, const Slice& key, const Slice& value) -> Status {
    return AppendRecord(RecordType::kPut, sequence, key, value);
}

auto WalWriter::AppendDelete(uint64_t sequence, const Slice& key) -> Status {
    return AppendRecord(RecordType::kDelete, sequence, key, Slice());
}

auto WalWriter::AppendRecord(RecordType type, uint64_t sequence, const Slice& key,
                             const Slice& value) -> Status {
    if (!stream_.is_open()) {
        return Status::IOError("WAL writer is not open");
    }
    if (key.size() > std::numeric_limits<uint32_t>::max() ||
        value.size() > std::numeric_limits<uint32_t>::max()) {
        return Status::InvalidArgument("WAL key/value exceeds 32-bit length limit");
    }
    const size_t payload_size = kPayloadHeaderBytes + key.size() + value.size();
    if (payload_size > std::numeric_limits<uint32_t>::max()) {
        return Status::InvalidArgument("WAL record exceeds 32-bit payload limit");
    }

    std::string payload;
    payload.reserve(payload_size);
    payload.push_back(static_cast<char>(static_cast<uint8_t>(type)));
    AppendFixed64(&payload, sequence);
    AppendFixed32(&payload, static_cast<uint32_t>(key.size()));
    AppendFixed32(&payload, static_cast<uint32_t>(value.size()));
    if (!key.empty()) payload.append(key.data(), key.size());
    if (!value.empty()) payload.append(value.data(), value.size());

    const uint32_t crc = Crc32c(payload.data(), payload.size());
    std::string frame;
    frame.reserve(kFrameHeaderBytes + payload.size());
    AppendFixed32(&frame, crc);
    AppendFixed32(&frame, static_cast<uint32_t>(payload.size()));
    frame.append(payload);

    stream_.write(frame.data(), static_cast<std::streamsize>(frame.size()));
    if (!stream_.good()) {
        return Status::IOError("failed to write WAL record");
    }
    stream_.flush();
    bytes_written_ += frame.size();
    return Status::OK();
}

auto WalWriter::Sync() -> Status {
    if (!stream_.is_open()) {
        return Status::IOError("WAL writer is not open");
    }
    stream_.flush();
    if (!stream_.good()) {
        return Status::IOError("failed to flush WAL stream");
    }
    if (!SyncFilePath(path_)) {
        return Status::IOError("failed to fsync WAL: " + path_);
    }
    return Status::OK();
}

void WalWriter::Close() {
    if (stream_.is_open()) {
        stream_.flush();
        stream_.close();
    }
}

auto WalReader::Replay(const std::function<void(const WalRecord&)>& visitor,
                       bool allow_truncated_tail, uint64_t* records_read,
                       uint64_t* valid_bytes) const -> Status {
    if (records_read != nullptr) *records_read = 0;
    if (valid_bytes != nullptr) *valid_bytes = 0;

    std::ifstream in(path_, std::ios::binary | std::ios::ate);
    if (!in.is_open()) {
        return Status::NotFound("WAL file does not exist: " + path_);
    }
    const std::streamoff total_size = in.tellg();
    if (total_size < 0) {
        return Status::IOError("failed to determine WAL file size: " + path_);
    }
    in.seekg(0, std::ios::beg);
    std::string buffer(static_cast<size_t>(total_size), '\0');
    if (total_size > 0) {
        in.read(buffer.data(), total_size);
        if (!in.good()) {
            return Status::IOError("failed to read WAL file: " + path_);
        }
    }

    size_t offset = 0;
    size_t last_valid_offset = 0;
    uint64_t count = 0;
    while (offset < buffer.size()) {
        if (buffer.size() - offset < kFrameHeaderBytes) {
            if (allow_truncated_tail) break;
            return Status::Corruption("truncated WAL frame header");
        }
        const uint32_t expected_crc = DecodeFixed32(buffer.data() + offset);
        const uint32_t payload_len = DecodeFixed32(buffer.data() + offset + 4);
        offset += kFrameHeaderBytes;

        if (payload_len < kPayloadHeaderBytes) {
            return Status::Corruption("WAL payload shorter than header");
        }
        if (buffer.size() - offset < payload_len) {
            if (allow_truncated_tail) break;
            return Status::Corruption("truncated WAL payload");
        }

        const char* payload = buffer.data() + offset;
        const uint32_t actual_crc = Crc32c(payload, payload_len);
        if (actual_crc != expected_crc) {
            return Status::Corruption("WAL CRC32C mismatch");
        }

        const uint8_t raw_type = static_cast<uint8_t>(payload[0]);
        if (raw_type != static_cast<uint8_t>(RecordType::kPut) &&
            raw_type != static_cast<uint8_t>(RecordType::kDelete)) {
            return Status::Corruption("unknown WAL record type");
        }
        const uint64_t seq = DecodeFixed64(payload + 1);
        const uint32_t klen = DecodeFixed32(payload + 9);
        const uint32_t vlen = DecodeFixed32(payload + 13);
        if (kPayloadHeaderBytes + static_cast<size_t>(klen) + static_cast<size_t>(vlen) !=
            payload_len) {
            return Status::Corruption("WAL key/value lengths do not match payload length");
        }

        WalRecord rec;
        rec.type = static_cast<RecordType>(raw_type);
        rec.sequence = seq;
        rec.key.assign(payload + kPayloadHeaderBytes, klen);
        rec.value.assign(payload + kPayloadHeaderBytes + klen, vlen);
        visitor(rec);

        offset += payload_len;
        last_valid_offset = offset;
        ++count;
    }

    if (records_read != nullptr) *records_read = count;
    if (valid_bytes != nullptr) *valid_bytes = static_cast<uint64_t>(last_valid_offset);
    return Status::OK();
}

} // namespace tinykv
