// Unified zero-dependency Mini-WAL MVCC Key-Value Store assignment in idiomatic C++20:
// std::variant + std::visit, std::string_view zero-copy parsing, std::optional,
// std::map lower_bound O(log N) prefix scan, std::upper_bound O(log V) MVCC reads,
// and byte-identical FNV-1a 32-bit wire checksums.
//
// Build & run: make -C cc/algo MODE=asan run_algo_rosetta_walkv

#include <algorithm>
#include <cassert>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <map>
#include <optional>
#include <sstream>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace {

enum class ErrorKind {
    kInvalidKey,
    kInvalidValue,
    kMalformedLine,
    kChecksumMismatch,
    kNonMonotonicSeq,
};

struct WalError {
    size_t line = 0;
    ErrorKind kind = ErrorKind::kMalformedLine;
    std::string detail;
};

struct PutOp {
    std::string key;
    std::string value;
};

struct DelOp {
    std::string key;
};

using WalOp = std::variant<PutOp, DelOp>;

struct WalRecord {
    uint64_t seq = 0;
    WalOp op;
};

struct CompactReport {
    size_t before_records = 0;
    size_t after_records = 0;
};

struct Version {
    uint64_t seq = 0;
    std::optional<std::string> value;
};

template <class... Ts>
struct Overloaded : Ts... {
    using Ts::operator()...;
};
template <class... Ts>
Overloaded(Ts...) -> Overloaded<Ts...>;

std::string Fnv1a32Hex(std::string_view payload) {
    uint32_t hash = 0x811c9dc5u;
    for (unsigned char c : payload) {
        hash ^= static_cast<uint32_t>(c);
        hash *= 0x01000193u;
    }
    std::ostringstream oss;
    oss << std::hex << std::nouppercase << std::setfill('0') << std::setw(8) << hash;
    return oss.str();
}

std::optional<WalError> ValidateKey(std::string_view key, size_t line = 0) {
    if (key.empty() || key.find_first_of(" \t\r\n#") != std::string_view::npos) {
        return WalError {line, ErrorKind::kInvalidKey, "invalid key"};
    }
    return std::nullopt;
}

std::optional<WalError> ValidateValue(std::string_view value, size_t line = 0) {
    if (value.find_first_of("\r\n#") != std::string_view::npos) {
        return WalError {line, ErrorKind::kInvalidValue, "value must not contain newline or '#'"};
    }
    return std::nullopt;
}

std::string EncodeRecord(const WalRecord& rec) {
    std::string payload = std::visit(
            Overloaded {
                    [&](const PutOp& p) {
                        return "PUT " + std::to_string(rec.seq) + " " + p.key + " " + p.value;
                    },
                    [&](const DelOp& d) { return "DEL " + std::to_string(rec.seq) + " " + d.key; },
            },
            rec.op);
    return payload + " #" + Fnv1a32Hex(payload);
}

std::variant<WalRecord, WalError> ParseLine(std::string_view line, size_t line_no) {
    const size_t sep = line.rfind(" #");
    if (sep == std::string_view::npos) {
        return WalError {line_no, ErrorKind::kMalformedLine, "missing ' #crc'"};
    }
    const std::string_view payload = line.substr(0, sep);
    const std::string_view got_crc = line.substr(sep + 2);
    if (got_crc.size() != 8) {
        return WalError {line_no, ErrorKind::kMalformedLine, "crc must be 8 hex chars"};
    }
    const std::string want_crc = Fnv1a32Hex(payload);
    if (got_crc != want_crc) {
        return WalError {line_no, ErrorKind::kChecksumMismatch,
                         "got " + std::string(got_crc) + ", want " + want_crc};
    }

    const size_t sp1 = payload.find(' ');
    if (sp1 == std::string_view::npos) {
        return WalError {line_no, ErrorKind::kMalformedLine, "missing seq"};
    }
    const std::string_view op_str = payload.substr(0, sp1);
    const size_t sp2 = payload.find(' ', sp1 + 1);
    if (sp2 == std::string_view::npos) {
        return WalError {line_no, ErrorKind::kMalformedLine, "missing key"};
    }
    const std::string_view seq_str = payload.substr(sp1 + 1, sp2 - sp1 - 1);
    uint64_t seq = 0;
    if (seq_str.empty()) {
        return WalError {line_no, ErrorKind::kMalformedLine, "empty seq"};
    }
    for (char c : seq_str) {
        if (c < '0' || c > '9') {
            return WalError {line_no, ErrorKind::kMalformedLine, "invalid seq"};
        }
        seq = seq * 10 + static_cast<uint64_t>(c - '0');
    }
    if (seq == 0) {
        return WalError {line_no, ErrorKind::kMalformedLine, "seq must be positive"};
    }

    const std::string_view rest = payload.substr(sp2 + 1);
    if (op_str == "PUT") {
        const size_t sp3 = rest.find(' ');
        if (sp3 == std::string_view::npos) {
            return WalError {line_no, ErrorKind::kMalformedLine, "PUT missing value"};
        }
        const std::string_view key = rest.substr(0, sp3);
        const std::string_view val = rest.substr(sp3 + 1);
        if (auto err = ValidateKey(key, line_no)) {
            return *err;
        }
        if (auto err = ValidateValue(val, line_no)) {
            return *err;
        }
        return WalRecord {seq, PutOp {std::string(key), std::string(val)}};
    }
    if (op_str == "DEL") {
        if (auto err = ValidateKey(rest, line_no)) {
            return *err;
        }
        return WalRecord {seq, DelOp {std::string(rest)}};
    }
    return WalError {line_no, ErrorKind::kMalformedLine, "unknown op"};
}

class WalKvStore {
public:
    std::variant<uint64_t, WalError> Put(std::string key, std::string value) {
        if (auto err = ValidateKey(key)) {
            return *err;
        }
        if (auto err = ValidateValue(value)) {
            return *err;
        }
        ++seq_;
        Apply(WalRecord {seq_, PutOp {std::move(key), std::move(value)}});
        return seq_;
    }

    std::variant<uint64_t, WalError> Delete(std::string key) {
        if (auto err = ValidateKey(key)) {
            return *err;
        }
        ++seq_;
        Apply(WalRecord {seq_, DelOp {std::move(key)}});
        return seq_;
    }

    std::optional<std::string> Get(const std::string& key) const { return GetAt(key, seq_); }

    std::optional<std::string> GetAt(const std::string& key, uint64_t snapshot_seq) const {
        auto it = history_.find(key);
        if (it == history_.end() || it->second.empty()) {
            return std::nullopt;
        }
        const auto& versions = it->second;
        auto upper =
                std::upper_bound(versions.begin(), versions.end(), snapshot_seq,
                                 [](uint64_t target, const Version& v) { return target < v.seq; });
        if (upper == versions.begin()) {
            return std::nullopt;
        }
        return std::prev(upper)->value;
    }

    std::vector<std::pair<std::string, std::string>> ScanPrefix(std::string_view prefix) const {
        std::vector<std::pair<std::string, std::string>> out;
        for (auto it = history_.lower_bound(std::string(prefix)); it != history_.end(); ++it) {
            if (it->first.compare(0, prefix.size(), prefix) != 0) {
                break;
            }
            if (!it->second.empty() && it->second.back().value.has_value()) {
                out.emplace_back(it->first, *it->second.back().value);
            }
        }
        return out;
    }

    std::string EncodeWal() const {
        std::string out;
        for (const auto& rec : wal_) {
            out += EncodeRecord(rec);
            out.push_back('\n');
        }
        return out;
    }

    CompactReport Compact() {
        const size_t before = wal_.size();
        auto live = ScanPrefix("");
        WalKvStore fresh;
        for (auto& kv : live) {
            (void)fresh.Put(std::move(kv.first), std::move(kv.second));
        }
        const size_t after = fresh.wal_.size();
        *this = std::move(fresh);
        return CompactReport {before, after};
    }

    static std::variant<WalKvStore, WalError> Replay(std::string_view wal_text) {
        WalKvStore store;
        size_t pos = 0;
        size_t line_no = 0;
        while (pos <= wal_text.size()) {
            ++line_no;
            size_t end = wal_text.find('\n', pos);
            std::string_view raw = (end == std::string_view::npos)
                                           ? wal_text.substr(pos)
                                           : wal_text.substr(pos, end - pos);
            if (!raw.empty() && raw.back() == '\r') {
                raw.remove_suffix(1);
            }
            if (raw.find_first_not_of(" \t") != std::string_view::npos) {
                auto parsed = ParseLine(raw, line_no);
                if (auto* err = std::get_if<WalError>(&parsed)) {
                    return *err;
                }
                WalRecord rec = std::get<WalRecord>(std::move(parsed));
                if (rec.seq <= store.seq_) {
                    return WalError {line_no, ErrorKind::kNonMonotonicSeq, "seq not monotonic"};
                }
                store.seq_ = rec.seq;
                store.Apply(std::move(rec));
            }
            if (end == std::string_view::npos) {
                break;
            }
            pos = end + 1;
        }
        return store;
    }

private:
    void Apply(WalRecord rec) {
        std::visit(Overloaded {
                           [&](const PutOp& p) {
                               history_[p.key].push_back(Version {rec.seq, p.value});
                           },
                           [&](const DelOp& d) {
                               history_[d.key].push_back(Version {rec.seq, std::nullopt});
                           },
                   },
                   rec.op);
        wal_.push_back(std::move(rec));
    }

    uint64_t seq_ = 0;
    std::vector<WalRecord> wal_;
    std::map<std::string, std::vector<Version>> history_;
};

} // namespace

int main() {
    WalKvStore s;
    assert(std::get<uint64_t>(s.Put("user:1", "alice")) == 1);
    assert(std::get<uint64_t>(s.Put("user:2", "bob")) == 2);
    assert(std::get<uint64_t>(s.Put("user:1", "alice-v2")) == 3);
    assert(std::get<uint64_t>(s.Delete("user:2")) == 4);

    const std::string expected_wal =
            "PUT 1 user:1 alice #73e7c4c1\n"
            "PUT 2 user:2 bob #768d7ee8\n"
            "PUT 3 user:1 alice-v2 #1bf9e24e\n"
            "DEL 4 user:2 #c38a8355\n";
    assert(s.EncodeWal() == expected_wal);

    auto replay_res = WalKvStore::Replay(expected_wal);
    assert(std::holds_alternative<WalKvStore>(replay_res));
    const auto& replayed = std::get<WalKvStore>(replay_res);
    assert(replayed.GetAt("user:1", 1) == std::optional<std::string>("alice"));
    assert(replayed.GetAt("user:2", 2) == std::optional<std::string>("bob"));
    assert(!replayed.Get("user:2").has_value());
    assert(replayed.Get("user:1") == std::optional<std::string>("alice-v2"));

    WalKvStore compact_store;
    (void)compact_store.Put("cfg:timeout", "30s");
    (void)compact_store.Put("user:2", "bob");
    (void)compact_store.Put("user:1", "alice");
    (void)compact_store.Put("user:1", "alice-v2");
    (void)compact_store.Delete("user:2");
    (void)compact_store.Put("user:3", "carol");

    const auto scan = compact_store.ScanPrefix("user:");
    assert(scan.size() == 2);
    assert((scan[0] == std::pair<std::string, std::string> {"user:1", "alice-v2"}));
    assert((scan[1] == std::pair<std::string, std::string> {"user:3", "carol"}));

    const auto report = compact_store.Compact();
    assert(report.before_records == 6 && report.after_records == 3);

    auto tampered = WalKvStore::Replay("PUT 1 user:1 mallory #73e7c4c1\n");
    assert(std::holds_alternative<WalError>(tampered));
    assert(std::get<WalError>(tampered).line == 1);
    assert(std::get<WalError>(tampered).kind == ErrorKind::kChecksumMismatch);

    auto reordered =
            WalKvStore::Replay("PUT 2 user:2 bob #768d7ee8\nPUT 1 user:1 alice #73e7c4c1\n");
    assert(std::holds_alternative<WalError>(reordered));
    assert(std::get<WalError>(reordered).line == 2);
    assert(std::get<WalError>(reordered).kind == ErrorKind::kNonMonotonicSeq);

    std::cout << "algo_rosetta_walkv: all checks passed" << '\n';
    return 0;
}
