#include "tinykv/db/lsm_store.hpp"

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>

#include "tinykv/util/coding.hpp"

namespace tinykv {
namespace {

constexpr size_t kEncodedValueHeader = 9; // type(1) + seq(8)

auto EncodeMemValue(RecordType type, uint64_t seq, const Slice& value) -> std::string {
    std::string out;
    out.reserve(kEncodedValueHeader + value.size());
    out.push_back(static_cast<char>(static_cast<uint8_t>(type)));
    AppendFixed64(&out, seq);
    if (!value.empty()) out.append(value.data(), value.size());
    return out;
}

auto DecodeMemValue(const Slice& raw, RecordType* type, uint64_t* seq, std::string* value) -> bool {
    if (raw.size() < kEncodedValueHeader) return false;
    const uint8_t raw_type = static_cast<uint8_t>(raw[0]);
    if (raw_type != static_cast<uint8_t>(RecordType::kPut) &&
        raw_type != static_cast<uint8_t>(RecordType::kDelete)) {
        return false;
    }
    *type = static_cast<RecordType>(raw_type);
    *seq = DecodeFixed64(raw.data() + 1);
    if (value != nullptr) {
        value->assign(raw.data() + kEncodedValueHeader, raw.size() - kEncodedValueHeader);
    }
    return true;
}

auto FormatSstName(uint64_t file_id) -> std::string {
    char buf[32];
    std::snprintf(buf, sizeof(buf), "sst_%06llu.sst", static_cast<unsigned long long>(file_id));
    return std::string(buf);
}

auto ParseSstId(const std::string& filename) -> uint64_t {
    unsigned long long id = 0;
    if (std::sscanf(filename.c_str(), "sst_%llu.sst", &id) == 1) {
        return static_cast<uint64_t>(id);
    }
    return 0;
}

} // namespace

LsmStore::LsmStore(std::string dir_path, LsmOptions options)
        : dir_path_(std::move(dir_path)),
          options_(options),
          memtable_(std::make_unique<MemTable>()) {}

LsmStore::~LsmStore() {
    std::lock_guard<std::mutex> lock(mutex_);
    wal_.Close();
}

auto LsmStore::Open(const std::string& dir_path, const LsmOptions& options,
                    std::unique_ptr<LsmStore>* out) -> Status {
    if (dir_path.empty()) {
        return Status::InvalidArgument("LsmStore directory path must not be empty");
    }
    std::error_code ec;
    std::filesystem::create_directories(dir_path, ec);
    if (ec) {
        return Status::IOError("failed to create store directory: " + ec.message());
    }

    std::unique_ptr<LsmStore> store(new LsmStore(dir_path, options));
    Status st = store->RecoverLocked();
    if (!st.ok()) return st;
    *out = std::move(store);
    return Status::OK();
}

void LsmStore::ApplyToMemTableLocked(RecordType type, uint64_t sequence, const Slice& key,
                                     const Slice& value) {
    const std::string encoded = EncodeMemValue(type, sequence, value);
    (void)memtable_->Put(key, encoded);
}

auto LsmStore::LoadManifestLocked(std::vector<std::string>* sst_names) -> Status {
    sst_names->clear();
    const std::string manifest_path = dir_path_ + "/MANIFEST";
    if (!std::filesystem::exists(manifest_path)) {
        return Status::OK();
    }
    std::ifstream in(manifest_path);
    if (!in.is_open()) {
        return Status::IOError("failed to open MANIFEST: " + manifest_path);
    }
    std::string header;
    if (!std::getline(in, header) || header != "TINYKV_MANIFEST_V1") {
        return Status::Corruption("invalid MANIFEST header");
    }
    std::string line;
    while (std::getline(in, line)) {
        if (line.empty()) continue;
        if (line.rfind("next_file_id ", 0) == 0) {
            next_file_id_ = std::max<uint64_t>(next_file_id_, std::stoull(line.substr(13)));
        } else if (line.rfind("next_seq ", 0) == 0) {
            next_seq_ = std::max<uint64_t>(next_seq_, std::stoull(line.substr(9)));
        } else if (line.rfind("sst ", 0) == 0) {
            sst_names->push_back(line.substr(4));
        } else {
            return Status::Corruption("unknown MANIFEST entry: " + line);
        }
    }
    return Status::OK();
}

auto LsmStore::WriteManifestLocked() -> Status {
    const std::string manifest_path = dir_path_ + "/MANIFEST";
    const std::string tmp_path = manifest_path + ".tmp";
    {
        std::ofstream out(tmp_path, std::ios::binary | std::ios::trunc);
        if (!out.is_open()) {
            return Status::IOError("failed to open MANIFEST.tmp");
        }
        out << "TINYKV_MANIFEST_V1\n";
        out << "next_file_id " << next_file_id_ << "\n";
        out << "next_seq " << next_seq_ << "\n";
        for (const auto& table : tables_) {
            out << "sst " << table.filename << "\n";
        }
        out.flush();
        if (!out.good()) {
            std::remove(tmp_path.c_str());
            return Status::IOError("failed writing MANIFEST.tmp");
        }
    }
    if (options_.sync_sst && !SyncFilePath(tmp_path)) {
        std::remove(tmp_path.c_str());
        return Status::IOError("failed fsyncing MANIFEST.tmp");
    }
    if (std::rename(tmp_path.c_str(), manifest_path.c_str()) != 0) {
        std::remove(tmp_path.c_str());
        return Status::IOError("failed renaming MANIFEST.tmp");
    }
    if (options_.sync_sst) {
        (void)SyncDirectoryPath(dir_path_);
    }
    return Status::OK();
}

auto LsmStore::RecoverLocked() -> Status {
    std::vector<std::string> sst_names;
    Status st = LoadManifestLocked(&sst_names);
    if (!st.ok()) return st;

    tables_.clear();
    for (const auto& name : sst_names) {
        auto reader = std::make_unique<SstReader>();
        st = reader->Open(dir_path_ + "/" + name);
        if (!st.ok()) return st;
        const uint64_t fid = ParseSstId(name);
        if (fid >= next_file_id_) next_file_id_ = fid + 1;
        tables_.push_back({fid, name, std::move(reader)});
    }

    const std::string wal_path = dir_path_ + "/wal.log";
    if (std::filesystem::exists(wal_path)) {
        WalReader reader(wal_path);
        uint64_t replayed = 0;
        uint64_t valid_bytes = 0;
        st = reader.Replay(
                [&](const WalRecord& rec) {
                    ApplyToMemTableLocked(rec.type, rec.sequence, rec.key, rec.value);
                    if (rec.sequence >= next_seq_) next_seq_ = rec.sequence + 1;
                },
                options_.allow_truncated_wal_tail, &replayed, &valid_bytes);
        if (!st.ok()) return st;
        stats_.wal_replayed_records = replayed;
        // Strip any torn tail bytes so subsequent WAL appends start on a clean frame boundary.
        std::error_code sz_ec;
        const auto raw_size = std::filesystem::file_size(wal_path, sz_ec);
        if (!sz_ec && valid_bytes < raw_size) {
            std::filesystem::resize_file(wal_path, valid_bytes, sz_ec);
            if (sz_ec) {
                return Status::IOError("failed to truncate torn WAL tail: " + sz_ec.message());
            }
            if (options_.sync_wal && !SyncFilePath(wal_path)) {
                return Status::IOError("failed to fsync truncated WAL");
            }
        }
    }

    return wal_.Open(wal_path, /*truncate=*/false);
}

auto LsmStore::Put(const Slice& key, const Slice& value) -> Status {
    std::lock_guard<std::mutex> lock(mutex_);
    const uint64_t seq = next_seq_++;
    Status st = wal_.AppendPut(seq, key, value);
    if (!st.ok()) return st;
    if (options_.sync_wal) {
        st = wal_.Sync();
        if (!st.ok()) return st;
    }
    ApplyToMemTableLocked(RecordType::kPut, seq, key, value);
    ++stats_.puts;

    if (options_.memtable_budget_bytes > 0 &&
        memtable_->ApproximateMemoryUsage() >= options_.memtable_budget_bytes) {
        return FlushLocked();
    }
    return Status::OK();
}

auto LsmStore::Delete(const Slice& key) -> Status {
    std::lock_guard<std::mutex> lock(mutex_);
    const uint64_t seq = next_seq_++;
    Status st = wal_.AppendDelete(seq, key);
    if (!st.ok()) return st;
    if (options_.sync_wal) {
        st = wal_.Sync();
        if (!st.ok()) return st;
    }
    ApplyToMemTableLocked(RecordType::kDelete, seq, key, Slice());
    ++stats_.deletes;

    if (options_.memtable_budget_bytes > 0 &&
        memtable_->ApproximateMemoryUsage() >= options_.memtable_budget_bytes) {
        return FlushLocked();
    }
    return Status::OK();
}

auto LsmStore::Get(const Slice& key, std::string* value) -> Status {
    std::lock_guard<std::mutex> lock(mutex_);
    ++stats_.gets;

    // 1. Check active MemTable first (always newest).
    std::string raw_mem;
    if (memtable_->Get(key, &raw_mem)) {
        RecordType type = RecordType::kPut;
        uint64_t seq = 0;
        if (!DecodeMemValue(raw_mem, &type, &seq, value)) {
            return Status::Corruption("corrupt MemTable internal entry encoding");
        }
        return (type == RecordType::kDelete) ? Status::NotFound() : Status::OK();
    }

    // 2. Search immutable SSTables from newest to oldest.
    for (const auto& table : tables_) {
        LookupState state = LookupState::kNotFound;
        bool bloom_rejected = false;
        ++stats_.bloom_checks;
        Status st = table.reader->Get(key, value, &state, &bloom_rejected);
        if (!st.ok()) return st;
        if (bloom_rejected) {
            ++stats_.bloom_rejects;
            continue;
        }
        if (state == LookupState::kFound) return Status::OK();
        if (state == LookupState::kDeleted) return Status::NotFound();
    }
    return Status::NotFound();
}

auto LsmStore::Flush() -> Status {
    std::lock_guard<std::mutex> lock(mutex_);
    return FlushLocked();
}

auto LsmStore::FlushLocked() -> Status {
    if (memtable_->Size() == 0) return Status::OK();

    SstOptions sst_opts;
    sst_opts.block_size = options_.sst_block_size;
    sst_opts.bloom_bits_per_key = options_.bloom_bits_per_key;
    sst_opts.sync_on_finish = options_.sync_sst;

    SstBuilder builder(sst_opts);
    auto it = memtable_->NewIterator();
    for (it.SeekToFirst(); it.Valid(); it.Next()) {
        RecordType type = RecordType::kPut;
        uint64_t seq = 0;
        std::string decoded_val;
        if (!DecodeMemValue(it.CurrentValue(), &type, &seq, &decoded_val)) {
            return Status::Corruption("corrupt MemTable entry during flush");
        }
        Status st = builder.Add(it.CurrentKey(), decoded_val, type, seq);
        if (!st.ok()) return st;
    }

    const uint64_t file_id = next_file_id_++;
    const std::string filename = FormatSstName(file_id);
    const std::string full_path = dir_path_ + "/" + filename;
    Status st = builder.Finish(full_path);
    if (!st.ok()) return st;

    auto reader = std::make_unique<SstReader>();
    st = reader->Open(full_path);
    if (!st.ok()) return st;

    tables_.insert(tables_.begin(), {file_id, filename, std::move(reader)});
    st = WriteManifestLocked();
    if (!st.ok()) return st;

    // Reset active MemTable and truncate WAL now that SSTable + MANIFEST are durable.
    memtable_ = std::make_unique<MemTable>();
    st = wal_.Open(dir_path_ + "/wal.log", /*truncate=*/true);
    if (!st.ok()) return st;
    ++stats_.flushes;

    if (options_.l0_compaction_trigger > 0 && tables_.size() >= options_.l0_compaction_trigger) {
        return CompactLocked();
    }
    return Status::OK();
}

auto LsmStore::Compact() -> Status {
    std::lock_guard<std::mutex> lock(mutex_);
    return CompactLocked();
}

auto LsmStore::CompactLocked() -> Status {
    if (tables_.empty()) return Status::OK();

    // Merge all SSTables keeping the highest sequence per key (bottommost compaction
    // drops shadowed versions and tombstones).
    std::map<std::string, SstEntry> merged;
    for (auto it = tables_.rbegin(); it != tables_.rend(); ++it) {
        std::vector<SstEntry> entries;
        Status st = it->reader->ReadAll(&entries);
        if (!st.ok()) return st;
        for (auto& entry : entries) {
            auto found = merged.find(entry.key);
            if (found == merged.end() || entry.sequence >= found->second.sequence) {
                merged[entry.key] = std::move(entry);
            }
        }
    }

    std::vector<std::string> obsolete_files;
    obsolete_files.reserve(tables_.size());
    for (const auto& table : tables_) {
        obsolete_files.push_back(dir_path_ + "/" + table.filename);
    }

    std::vector<LiveTable> next_tables;
    SstOptions sst_opts;
    sst_opts.block_size = options_.sst_block_size;
    sst_opts.bloom_bits_per_key = options_.bloom_bits_per_key;
    sst_opts.sync_on_finish = options_.sync_sst;

    SstBuilder builder(sst_opts);
    for (const auto& kv : merged) {
        if (kv.second.type == RecordType::kDelete) continue;
        Status st =
                builder.Add(kv.second.key, kv.second.value, RecordType::kPut, kv.second.sequence);
        if (!st.ok()) return st;
    }

    if (builder.EntryCount() > 0) {
        const uint64_t file_id = next_file_id_++;
        const std::string filename = FormatSstName(file_id);
        const std::string full_path = dir_path_ + "/" + filename;
        Status st = builder.Finish(full_path);
        if (!st.ok()) return st;

        auto reader = std::make_unique<SstReader>();
        st = reader->Open(full_path);
        if (!st.ok()) return st;
        next_tables.push_back({file_id, filename, std::move(reader)});
    }

    tables_ = std::move(next_tables);
    Status st = WriteManifestLocked();
    if (!st.ok()) return st;

    for (const auto& old_path : obsolete_files) {
        std::remove(old_path.c_str());
    }
    ++stats_.compactions;
    return Status::OK();
}

auto LsmStore::Stats() const -> LsmStats {
    std::lock_guard<std::mutex> lock(mutex_);
    LsmStats copy = stats_;
    copy.memtable_entries = memtable_->Size();
    copy.sst_count = tables_.size();
    uint64_t bytes = 0;
    for (const auto& table : tables_) {
        bytes += table.reader->FileSize();
    }
    copy.sst_total_bytes = bytes;
    return copy;
}

} // namespace tinykv
