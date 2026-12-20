#include "tinykv/sstable/sstable.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <limits>

#include "tinykv/util/coding.hpp"

namespace tinykv {
namespace {

constexpr uint64_t kSstMagic = 0x54494E594B563032ULL; // "TINYKV02"
constexpr size_t kFooterBytes = 48;
constexpr size_t kEntryHeaderBytes = 17; // klen(4) + vlen(4) + type(1) + seq(8)

auto HashKey64(const Slice& key) noexcept -> uint64_t {
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0; i < key.size(); ++i) {
        h ^= static_cast<unsigned char>(key[i]);
        h *= 1099511628211ULL;
    }
    h ^= h >> 33U;
    h *= 0xFF51AFD7ED558CCDULL;
    h ^= h >> 33U;
    return h;
}

auto DecodeBlockEntries(const std::string& raw, std::vector<SstEntry>* out) -> Status {
    if (raw.size() < 4) {
        return Status::Corruption("SSTable data block smaller than CRC trailer");
    }
    const size_t body_len = raw.size() - 4;
    const uint32_t expected_crc = DecodeFixed32(raw.data() + body_len);
    const uint32_t actual_crc = Crc32c(raw.data(), body_len);
    if (actual_crc != expected_crc) {
        return Status::Corruption("SSTable data block CRC32C mismatch");
    }

    size_t pos = 0;
    while (pos < body_len) {
        if (body_len - pos < kEntryHeaderBytes) {
            return Status::Corruption("truncated SSTable entry header");
        }
        const uint32_t klen = DecodeFixed32(raw.data() + pos);
        const uint32_t vlen = DecodeFixed32(raw.data() + pos + 4);
        const uint8_t raw_type = static_cast<uint8_t>(raw[pos + 8]);
        const uint64_t seq = DecodeFixed64(raw.data() + pos + 9);
        pos += kEntryHeaderBytes;

        if (raw_type != static_cast<uint8_t>(RecordType::kPut) &&
            raw_type != static_cast<uint8_t>(RecordType::kDelete)) {
            return Status::Corruption("unknown SSTable entry type");
        }
        if (body_len - pos < static_cast<size_t>(klen) + static_cast<size_t>(vlen)) {
            return Status::Corruption("truncated SSTable entry key/value");
        }
        SstEntry entry;
        entry.key.assign(raw.data() + pos, klen);
        pos += klen;
        entry.value.assign(raw.data() + pos, vlen);
        pos += vlen;
        entry.type = static_cast<RecordType>(raw_type);
        entry.sequence = seq;
        out->push_back(std::move(entry));
    }
    return Status::OK();
}

} // namespace

SstBuilder::SstBuilder(SstOptions options) : options_(options) {
    if (options_.block_size < 64) options_.block_size = 64;
}

auto SstBuilder::Add(const Slice& key, const Slice& value, RecordType type,
                     uint64_t sequence) -> Status {
    if (has_last_key_ && !(Slice(last_key_) < key)) {
        return Status::InvalidArgument("SSTable keys must be strictly ascending");
    }
    if (key.size() > std::numeric_limits<uint32_t>::max() ||
        value.size() > std::numeric_limits<uint32_t>::max()) {
        return Status::InvalidArgument("SSTable key/value exceeds 32-bit length limit");
    }

    AppendFixed32(&current_block_, static_cast<uint32_t>(key.size()));
    AppendFixed32(&current_block_, static_cast<uint32_t>(value.size()));
    current_block_.push_back(static_cast<char>(static_cast<uint8_t>(type)));
    AppendFixed64(&current_block_, sequence);
    if (!key.empty()) current_block_.append(key.data(), key.size());
    if (!value.empty()) current_block_.append(value.data(), value.size());

    last_key_ = key.ToString();
    has_last_key_ = true;
    ++entry_count_;
    key_hashes_.push_back(HashKey64(key));

    if (current_block_.size() >= options_.block_size) {
        FlushCurrentBlock();
    }
    return Status::OK();
}

void SstBuilder::FlushCurrentBlock() {
    if (current_block_.empty()) return;
    const uint64_t offset = data_bytes_.size();
    const uint32_t crc = Crc32c(current_block_.data(), current_block_.size());
    AppendFixed32(&current_block_, crc);
    const uint64_t size = current_block_.size();
    data_bytes_.append(current_block_);
    current_block_.clear();
    index_.push_back({last_key_, offset, size});
}

auto SstBuilder::Finish(const std::string& path) -> Status {
    FlushCurrentBlock();

    // Build Bloom filter block: [k: u32][bits...][crc32c: u32]
    std::string filter_block;
    if (options_.bloom_bits_per_key > 0 && !key_hashes_.empty()) {
        const size_t total_bits =
                std::max<size_t>(64, key_hashes_.size() * options_.bloom_bits_per_key);
        const size_t total_bytes = (total_bits + 7) / 8;
        const size_t bit_count = total_bytes * 8;
        const uint32_t k = static_cast<uint32_t>(std::clamp(
                static_cast<int>(std::lround(options_.bloom_bits_per_key * 0.693147)), 1, 16));
        std::vector<uint8_t> bits(total_bytes, 0);
        for (uint64_t h : key_hashes_) {
            const uint32_t h1 = static_cast<uint32_t>(h);
            const uint32_t h2 = static_cast<uint32_t>(h >> 32U) | 1U;
            for (uint32_t probe = 0; probe < k; ++probe) {
                const size_t bit_pos = static_cast<size_t>(h1 + probe * h2) % bit_count;
                bits[bit_pos / 8] |= static_cast<uint8_t>(1U << (bit_pos % 8));
            }
        }
        AppendFixed32(&filter_block, k);
        filter_block.append(reinterpret_cast<const char*>(bits.data()), bits.size());
        const uint32_t fcrc = Crc32c(filter_block.data(), filter_block.size());
        AppendFixed32(&filter_block, fcrc);
    }

    // Build Index block: [count: u32]([klen: u32][key][offset: u64][size: u64])*[crc32c: u32]
    std::string index_block;
    AppendFixed32(&index_block, static_cast<uint32_t>(index_.size()));
    for (const auto& entry : index_) {
        AppendFixed32(&index_block, static_cast<uint32_t>(entry.last_key.size()));
        index_block.append(entry.last_key);
        AppendFixed64(&index_block, entry.offset);
        AppendFixed64(&index_block, entry.size);
    }
    const uint32_t icrc = Crc32c(index_block.data(), index_block.size());
    AppendFixed32(&index_block, icrc);

    const uint64_t filter_offset = data_bytes_.size();
    const uint64_t filter_size = filter_block.size();
    const uint64_t index_offset = filter_offset + filter_size;
    const uint64_t index_size = index_block.size();

    std::string footer;
    footer.reserve(kFooterBytes);
    AppendFixed64(&footer, index_offset);
    AppendFixed64(&footer, index_size);
    AppendFixed64(&footer, filter_offset);
    AppendFixed64(&footer, filter_size);
    AppendFixed64(&footer, entry_count_);
    AppendFixed64(&footer, kSstMagic);

    const std::string tmp_path = path + ".tmp";
    {
        std::ofstream out(tmp_path, std::ios::binary | std::ios::trunc);
        if (!out.is_open()) {
            return Status::IOError("failed to open temp SSTable: " + tmp_path);
        }
        if (!data_bytes_.empty()) {
            out.write(data_bytes_.data(), static_cast<std::streamsize>(data_bytes_.size()));
        }
        if (!filter_block.empty()) {
            out.write(filter_block.data(), static_cast<std::streamsize>(filter_block.size()));
        }
        out.write(index_block.data(), static_cast<std::streamsize>(index_block.size()));
        out.write(footer.data(), static_cast<std::streamsize>(footer.size()));
        out.flush();
        if (!out.good()) {
            std::remove(tmp_path.c_str());
            return Status::IOError("failed writing temp SSTable: " + tmp_path);
        }
    }
    if (options_.sync_on_finish && !SyncFilePath(tmp_path)) {
        std::remove(tmp_path.c_str());
        return Status::IOError("failed fsyncing temp SSTable: " + tmp_path);
    }
    if (std::rename(tmp_path.c_str(), path.c_str()) != 0) {
        std::remove(tmp_path.c_str());
        return Status::IOError("failed renaming SSTable into place: " + path);
    }
    return Status::OK();
}

auto SstReader::Open(const std::string& path) -> Status {
    path_ = path;
    index_.clear();
    bloom_bits_.clear();
    bloom_k_ = 0;
    entry_count_ = 0;
    file_size_ = 0;

    std::ifstream in(path_, std::ios::binary | std::ios::ate);
    if (!in.is_open()) {
        return Status::NotFound("failed to open SSTable: " + path_);
    }
    const std::streamoff fsize = in.tellg();
    if (fsize < static_cast<std::streamoff>(kFooterBytes)) {
        return Status::Corruption("SSTable smaller than 48-byte footer: " + path_);
    }
    file_size_ = static_cast<uint64_t>(fsize);

    char footer[kFooterBytes];
    in.seekg(fsize - static_cast<std::streamoff>(kFooterBytes), std::ios::beg);
    in.read(footer, kFooterBytes);
    if (!in.good()) {
        return Status::IOError("failed to read SSTable footer: " + path_);
    }

    const uint64_t index_offset = DecodeFixed64(footer + 0);
    const uint64_t index_size = DecodeFixed64(footer + 8);
    const uint64_t filter_offset = DecodeFixed64(footer + 16);
    const uint64_t filter_size = DecodeFixed64(footer + 24);
    entry_count_ = DecodeFixed64(footer + 32);
    const uint64_t magic = DecodeFixed64(footer + 40);

    if (magic != kSstMagic) {
        return Status::Corruption("invalid SSTable magic number: " + path_);
    }
    const uint64_t payload_limit = file_size_ - kFooterBytes;
    if (index_offset > payload_limit || index_size > payload_limit - index_offset ||
        filter_offset > payload_limit || filter_size > payload_limit - filter_offset ||
        index_size < 8) {
        return Status::Corruption("corrupt SSTable footer section bounds: " + path_);
    }

    // Load and verify Bloom filter if present.
    if (filter_size > 0) {
        if (filter_size < 9) {
            return Status::Corruption("corrupt SSTable Bloom filter block");
        }
        std::string raw_filter(static_cast<size_t>(filter_size), '\0');
        in.seekg(static_cast<std::streamoff>(filter_offset), std::ios::beg);
        in.read(raw_filter.data(), static_cast<std::streamsize>(filter_size));
        if (!in.good()) return Status::IOError("failed reading SSTable Bloom filter");
        const size_t body = raw_filter.size() - 4;
        if (Crc32c(raw_filter.data(), body) != DecodeFixed32(raw_filter.data() + body)) {
            return Status::Corruption("SSTable Bloom filter CRC32C mismatch");
        }
        bloom_k_ = DecodeFixed32(raw_filter.data());
        if (bloom_k_ == 0 || bloom_k_ > 32) {
            return Status::Corruption("invalid SSTable Bloom filter hash count");
        }
        bloom_bits_.assign(reinterpret_cast<const uint8_t*>(raw_filter.data() + 4),
                           reinterpret_cast<const uint8_t*>(raw_filter.data() + body));
    }

    // Load and verify Index block.
    std::string raw_index(static_cast<size_t>(index_size), '\0');
    in.seekg(static_cast<std::streamoff>(index_offset), std::ios::beg);
    in.read(raw_index.data(), static_cast<std::streamsize>(index_size));
    if (!in.good()) return Status::IOError("failed reading SSTable index block");
    const size_t ibody = raw_index.size() - 4;
    if (Crc32c(raw_index.data(), ibody) != DecodeFixed32(raw_index.data() + ibody)) {
        return Status::Corruption("SSTable index block CRC32C mismatch");
    }

    const uint32_t count = DecodeFixed32(raw_index.data());
    size_t pos = 4;
    index_.reserve(count);
    for (uint32_t i = 0; i < count; ++i) {
        if (ibody - pos < 4) return Status::Corruption("truncated SSTable index key length");
        const uint32_t klen = DecodeFixed32(raw_index.data() + pos);
        pos += 4;
        if (ibody - pos < static_cast<size_t>(klen) + 16) {
            return Status::Corruption("truncated SSTable index entry");
        }
        IndexEntry entry;
        entry.last_key.assign(raw_index.data() + pos, klen);
        pos += klen;
        entry.offset = DecodeFixed64(raw_index.data() + pos);
        entry.size = DecodeFixed64(raw_index.data() + pos + 8);
        pos += 16;
        if (entry.offset > payload_limit || entry.size > payload_limit - entry.offset ||
            entry.size < 4) {
            return Status::Corruption("SSTable index points outside data region");
        }
        index_.push_back(std::move(entry));
    }
    if (pos != ibody) {
        return Status::Corruption("trailing garbage in SSTable index block");
    }
    return Status::OK();
}

auto SstReader::BloomMayContain(const Slice& key) const noexcept -> bool {
    if (bloom_bits_.empty() || bloom_k_ == 0) return true;
    const size_t bit_count = bloom_bits_.size() * 8;
    const uint64_t h = HashKey64(key);
    const uint32_t h1 = static_cast<uint32_t>(h);
    const uint32_t h2 = static_cast<uint32_t>(h >> 32U) | 1U;
    for (uint32_t probe = 0; probe < bloom_k_; ++probe) {
        const size_t bit_pos = static_cast<size_t>(h1 + probe * h2) % bit_count;
        if ((bloom_bits_[bit_pos / 8] & static_cast<uint8_t>(1U << (bit_pos % 8))) == 0) {
            return false;
        }
    }
    return true;
}

auto SstReader::ReadBlock(size_t block_idx, std::vector<SstEntry>* entries) const -> Status {
    const auto& meta = index_[block_idx];
    std::ifstream in(path_, std::ios::binary);
    if (!in.is_open()) return Status::IOError("failed to reopen SSTable: " + path_);
    std::string raw(static_cast<size_t>(meta.size), '\0');
    in.seekg(static_cast<std::streamoff>(meta.offset), std::ios::beg);
    in.read(raw.data(), static_cast<std::streamsize>(meta.size));
    if (!in.good()) return Status::IOError("failed reading SSTable data block");
    return DecodeBlockEntries(raw, entries);
}

auto SstReader::Get(const Slice& key, std::string* value, LookupState* state,
                    bool* bloom_rejected) const -> Status {
    if (bloom_rejected != nullptr) *bloom_rejected = false;
    *state = LookupState::kNotFound;

    if (index_.empty()) return Status::OK();
    if (!BloomMayContain(key)) {
        if (bloom_rejected != nullptr) *bloom_rejected = true;
        return Status::OK();
    }

    auto it = std::lower_bound(index_.begin(), index_.end(), key,
                               [](const IndexEntry& entry, const Slice& target) {
                                   return Slice(entry.last_key) < target;
                               });
    if (it == index_.end()) {
        return Status::OK();
    }

    std::vector<SstEntry> entries;
    Status st = ReadBlock(static_cast<size_t>(it - index_.begin()), &entries);
    if (!st.ok()) return st;

    auto eit = std::lower_bound(
            entries.begin(), entries.end(), key,
            [](const SstEntry& entry, const Slice& target) { return Slice(entry.key) < target; });
    if (eit != entries.end() && Slice(eit->key) == key) {
        if (eit->type == RecordType::kDelete) {
            *state = LookupState::kDeleted;
        } else {
            *state = LookupState::kFound;
            if (value != nullptr) *value = eit->value;
        }
    }
    return Status::OK();
}

auto SstReader::ReadAll(std::vector<SstEntry>* out) const -> Status {
    out->clear();
    out->reserve(static_cast<size_t>(entry_count_));
    for (size_t i = 0; i < index_.size(); ++i) {
        Status st = ReadBlock(i, out);
        if (!st.ok()) return st;
    }
    return Status::OK();
}

} // namespace tinykv
