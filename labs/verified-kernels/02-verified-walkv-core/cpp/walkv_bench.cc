// Phase 2 C++20 counterpart for TinyKV WAL frame codec (Castagnoli CRC32C),
// MVCC snapshot lookup, and compaction benchmark (identical algorithm & checksum to Rattle).

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <optional>
#include <utility>
#include <vector>

namespace {

inline void Check(bool cond, const char* msg) {
    if (!cond) {
        std::fprintf(stderr, "CHECK failed: %s\n", msg);
        std::abort();
    }
}

constexpr uint8_t kRecPut = 1;
constexpr uint8_t kRecDel = 2;
constexpr size_t kFrameHeaderLen = 8;
constexpr size_t kPayloadHeaderLen = 17;

enum class WalError {
    kOk,
    kCorruptCrc,
    kTruncated,
    kInvalidRecordType,
    kInvalidLength,
};

struct WalRecord {
    uint8_t rec_type = kRecPut;
    uint64_t seq = 0;
    uint64_t key = 0;
    uint64_t val_lo = 0;
    uint64_t val_hi = 0;
    bool operator==(const WalRecord&) const = default;
};

std::array<uint32_t, 256> BuildCrc32cTable() {
    std::array<uint32_t, 256> table{};
    for (size_t i = 0; i < 256; ++i) {
        uint32_t crc = static_cast<uint32_t>(i);
        for (int bit = 0; bit < 8; ++bit) {
            if ((crc & 1u) != 0u) {
                crc = (crc >> 1) ^ 0x82F63B78u;
            } else {
                crc >>= 1;
            }
        }
        table[i] = crc;
    }
    return table;
}

uint32_t Crc32c(const std::array<uint32_t, 256>& table, const uint8_t* data, size_t len) {
    uint32_t crc = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; ++i) {
        const size_t idx = static_cast<size_t>((crc ^ data[i]) & 0xFFu);
        crc = (crc >> 8) ^ table[idx];
    }
    return ~crc;
}

void PutU32Le(std::vector<uint8_t>& dst, uint32_t v) {
    dst.push_back(static_cast<uint8_t>(v & 0xFFu));
    dst.push_back(static_cast<uint8_t>((v >> 8) & 0xFFu));
    dst.push_back(static_cast<uint8_t>((v >> 16) & 0xFFu));
    dst.push_back(static_cast<uint8_t>((v >> 24) & 0xFFu));
}

void PutU64Le(std::vector<uint8_t>& dst, uint64_t v) {
    PutU32Le(dst, static_cast<uint32_t>(v & 0xFFFFFFFFu));
    PutU32Le(dst, static_cast<uint32_t>(v >> 32));
}

uint32_t GetU32Le(const uint8_t* src, size_t off) {
    return static_cast<uint32_t>(src[off]) | (static_cast<uint32_t>(src[off + 1]) << 8) |
           (static_cast<uint32_t>(src[off + 2]) << 16) |
           (static_cast<uint32_t>(src[off + 3]) << 24);
}

uint64_t GetU64Le(const uint8_t* src, size_t off) {
    return static_cast<uint64_t>(GetU32Le(src, off)) |
           (static_cast<uint64_t>(GetU32Le(src, off + 4)) << 32);
}

void AppendFrame(const std::array<uint32_t, 256>& table, std::vector<uint8_t>& dst,
                 const WalRecord& rec) {
    const uint32_t klen = 8;
    const uint32_t vlen = (rec.rec_type == kRecPut) ? 16 : 0;
    const uint32_t payload_len = static_cast<uint32_t>(kPayloadHeaderLen) + klen + vlen;

    const size_t crc_pos = dst.size();
    PutU32Le(dst, 0);
    PutU32Le(dst, payload_len);

    const size_t payload_start = dst.size();
    dst.push_back(rec.rec_type);
    PutU64Le(dst, rec.seq);
    PutU32Le(dst, klen);
    PutU32Le(dst, vlen);
    PutU64Le(dst, rec.key);
    if (rec.rec_type == kRecPut) {
        PutU64Le(dst, rec.val_lo);
        PutU64Le(dst, rec.val_hi);
    }

    const uint32_t crc = Crc32c(table, dst.data() + payload_start, dst.size() - payload_start);
    dst[crc_pos] = static_cast<uint8_t>(crc & 0xFFu);
    dst[crc_pos + 1] = static_cast<uint8_t>((crc >> 8) & 0xFFu);
    dst[crc_pos + 2] = static_cast<uint8_t>((crc >> 16) & 0xFFu);
    dst[crc_pos + 3] = static_cast<uint8_t>((crc >> 24) & 0xFFu);
}

std::pair<WalError, size_t> ReplayFrames(const std::array<uint32_t, 256>& table,
                                         const std::vector<uint8_t>& buf,
                                         bool allow_truncated_tail,
                                         std::vector<WalRecord>& out) {
    out.clear();
    size_t off = 0;
    while (off < buf.size()) {
        if (buf.size() - off < kFrameHeaderLen) {
            return allow_truncated_tail ? std::pair{WalError::kOk, off}
                                        : std::pair{WalError::kTruncated, off};
        }
        const uint32_t expected_crc = GetU32Le(buf.data(), off);
        const size_t payload_len = static_cast<size_t>(GetU32Le(buf.data(), off + 4));
        if (payload_len < kPayloadHeaderLen) {
            return {WalError::kInvalidLength, off};
        }
        const size_t payload_start = off + kFrameHeaderLen;
        if (buf.size() - payload_start < payload_len) {
            return allow_truncated_tail ? std::pair{WalError::kOk, off}
                                        : std::pair{WalError::kTruncated, off};
        }
        const size_t payload_end = payload_start + payload_len;
        const uint32_t actual_crc = Crc32c(table, buf.data() + payload_start, payload_len);
        if (actual_crc != expected_crc) {
            return {WalError::kCorruptCrc, off};
        }

        const uint8_t rec_type = buf[payload_start];
        if (rec_type != kRecPut && rec_type != kRecDel) {
            return {WalError::kInvalidRecordType, off};
        }
        const uint64_t seq = GetU64Le(buf.data(), payload_start + 1);
        const size_t klen = static_cast<size_t>(GetU32Le(buf.data(), payload_start + 9));
        const size_t vlen = static_cast<size_t>(GetU32Le(buf.data(), payload_start + 13));
        if (kPayloadHeaderLen + klen + vlen != payload_len || klen != 8) {
            return {WalError::kInvalidLength, off};
        }
        if ((rec_type == kRecPut && vlen != 16) || (rec_type == kRecDel && vlen != 0)) {
            return {WalError::kInvalidLength, off};
        }

        const uint64_t key = GetU64Le(buf.data(), payload_start + kPayloadHeaderLen);
        uint64_t val_lo = 0;
        uint64_t val_hi = 0;
        if (rec_type == kRecPut) {
            val_lo = GetU64Le(buf.data(), payload_start + kPayloadHeaderLen + 8);
            val_hi = GetU64Le(buf.data(), payload_start + kPayloadHeaderLen + 16);
        }
        out.push_back(WalRecord{rec_type, seq, key, val_lo, val_hi});
        off = payload_end;
    }
    return {WalError::kOk, off};
}

std::optional<std::pair<uint64_t, uint64_t>> LookupAt(const std::vector<WalRecord>& log,
                                                      size_t snap, uint64_t key) {
    size_t i = std::min(snap, log.size());
    while (i > 0) {
        --i;
        const auto& rec = log[i];
        if (rec.key == key) {
            if (rec.rec_type == kRecPut) {
                return std::pair{rec.val_lo, rec.val_hi};
            }
            return std::nullopt;
        }
    }
    return std::nullopt;
}

void CompactLog(const std::vector<WalRecord>& log, size_t key_domain,
                std::vector<WalRecord>& out) {
    out.clear();
    std::vector<uint8_t> seen(key_domain, 0);
    for (size_t i = log.size(); i > 0; --i) {
        const auto& rec = log[i - 1];
        const size_t k = static_cast<size_t>(rec.key);
        if (k < key_domain && seen[k] == 0) {
            seen[k] = 1;
            if (rec.rec_type == kRecPut) {
                out.push_back(rec);
            }
        }
    }
    std::reverse(out.begin(), out.end());
}

uint32_t RunSelfTests(const std::array<uint32_t, 256>& table) {
    const uint8_t rfc_vec[] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};
    const uint32_t check_crc = Crc32c(table, rfc_vec, sizeof(rfc_vec));
    Check(check_crc == 0xE3069283u, "RFC3720 CRC32C");

    const std::vector<WalRecord> sample = {
        {kRecPut, 1, 1, 101, 201},
        {kRecPut, 2, 2, 102, 202},
        {kRecPut, 3, 1, 301, 401},
        {kRecDel, 4, 2, 0, 0},
    };
    std::vector<uint8_t> encoded;
    for (const auto& rec : sample) {
        AppendFrame(table, encoded, rec);
    }

    std::vector<WalRecord> decoded;
    auto [err, valid] = ReplayFrames(table, encoded, false, decoded);
    Check(err == WalError::kOk && valid == encoded.size() && decoded == sample, "replay");

    Check(LookupAt(decoded, 2, 1) == std::optional(std::pair<uint64_t, uint64_t>{101, 201}),
          "mvcc snap2 k1");
    Check(LookupAt(decoded, 2, 2) == std::optional(std::pair<uint64_t, uint64_t>{102, 202}),
          "mvcc snap2 k2");
    Check(LookupAt(decoded, 4, 1) == std::optional(std::pair<uint64_t, uint64_t>{301, 401}),
          "mvcc snap4 k1");
    Check(!LookupAt(decoded, 4, 2).has_value(), "mvcc snap4 k2 del");

    std::vector<WalRecord> compacted;
    CompactLog(decoded, 8, compacted);
    Check(compacted.size() == 1, "compacted size");
    for (uint64_t k = 0; k < 8; ++k) {
        Check(LookupAt(compacted, compacted.size(), k) == LookupAt(decoded, decoded.size(), k),
              "compact_preserves_lookup");
    }

    auto corrupt = encoded;
    corrupt[10] ^= 0x01u;
    std::vector<WalRecord> scratch;
    Check(ReplayFrames(table, corrupt, false, scratch).first == WalError::kCorruptCrc,
          "corrupt crc");

    auto torn = encoded;
    for (uint8_t b : {0xAAu, 0xBBu, 0xCCu, 0xDDu, 0xEEu}) {
        torn.push_back(static_cast<uint8_t>(b));
    }
    Check(ReplayFrames(table, torn, false, scratch).first == WalError::kTruncated, "torn strict");
    auto [heal_err, heal_bytes] = ReplayFrames(table, torn, true, scratch);
    Check(heal_err == WalError::kOk && heal_bytes == encoded.size() && scratch.size() == 4,
          "torn heal");

    return check_crc;
}

}  // namespace

int main() {
    const auto table = BuildCrc32cTable();
    const uint32_t check_crc = RunSelfTests(table);

    constexpr size_t kKeys = 1024;
    constexpr size_t kVersions = 4;
    constexpr size_t kRepeats = 50;

    std::vector<WalRecord> input_log;
    input_log.reserve(kKeys * kVersions);
    uint64_t seq = 1;
    for (size_t round = 0; round < kVersions; ++round) {
        for (size_t k = 0; k < kKeys; ++k) {
            const bool is_del = (round == 3) && (k % 5 == 0);
            const uint64_t ku = static_cast<uint64_t>(k);
            const uint64_t ru = static_cast<uint64_t>(round);
            if (is_del) {
                input_log.push_back(WalRecord{kRecDel, seq, ku, 0, 0});
            } else {
                input_log.push_back(WalRecord{
                    kRecPut,
                    seq,
                    ku,
                    ku * 0x9E3779B97F4A7C15ULL + ru,
                    seq * 0xBF58476D1CE4E5B9ULL,
                });
            }
            ++seq;
        }
    }

    std::vector<uint8_t> encoded;
    encoded.reserve(input_log.size() * 52);
    std::vector<WalRecord> replayed;
    replayed.reserve(input_log.size());
    std::vector<WalRecord> compacted;
    compacted.reserve(kKeys);

    const auto start = std::chrono::steady_clock::now();
    uint64_t checksum = 0;
    for (size_t rep = 0; rep < kRepeats; ++rep) {
        encoded.clear();
        for (const auto& rec : input_log) {
            AppendFrame(table, encoded, rec);
        }
        auto [err, valid] = ReplayFrames(table, encoded, false, replayed);
        Check(err == WalError::kOk && valid == encoded.size(), "bench replay");
        CompactLog(replayed, kKeys, compacted);
        Check(compacted.size() == 819, "bench compacted size");
        for (const auto& rec : compacted) {
            checksum += rec.key * 31ULL + (rec.val_lo ^ rec.val_hi);
        }
    }
    const double elapsed_s =
        std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    const double elapsed_ms = elapsed_s * 1000.0;
    const double total_frames = static_cast<double>(input_log.size() * kRepeats);
    const double frames_per_sec = elapsed_s > 0.0 ? total_frames / elapsed_s : 0.0;

    std::printf("walkv: self_tests=ok crc_rfc3720=0x%08x\n", check_crc);
    std::printf(
        "walkv: frames=%zu live=%zu repeats=%zu checksum=%llu elapsed_ms=%.3f "
        "frames_per_sec=%.1f\n",
        input_log.size(), compacted.size(), kRepeats, static_cast<unsigned long long>(checksum),
        elapsed_ms, frames_per_sec);
    return 0;
}
