// Phase 2/3 C++20 counterpart for open-addressing LinearMap
// (identical Mix hash, power-of-two tombstones, query trace, and checksum to Rattle).

#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <limits>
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

constexpr uint8_t kEmpty = 0;
constexpr uint8_t kOccupied = 1;
constexpr uint8_t kDeleted = 2;

struct Slot {
    uint8_t state = kEmpty;
    uint64_t key = 0;
    uint32_t value = 0;
};

inline uint64_t Mix(uint64_t value) {
    value = (value ^ (value >> 30)) * 0xBF58476D1CE4E5B9ULL;
    value = (value ^ (value >> 27)) * 0x94D049BB133111EBULL;
    return value ^ (value >> 31);
}

inline uint64_t XorShift64(uint64_t& state) {
    uint64_t x = state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    state = x;
    return x;
}

class LinearMap {
public:
    explicit LinearMap(size_t expected) {
        size_t cap = 8;
        while (cap * 3 < expected * 4) {
            cap *= 2;
        }
        slots_.resize(cap);
    }

    size_t Capacity() const { return slots_.size(); }
    size_t Size() const { return size_; }

    bool Insert(uint64_t key, uint32_t value) {
        auto [pos, found] = Locate(key);
        if (found) {
            slots_[pos].value = value;
            return false;
        }
        if ((occupied_ + 1) * 4 > slots_.size() * 3) {
            const size_t next_cap =
                ((size_ + 1) * 4 <= slots_.size() * 3) ? slots_.size() : slots_.size() * 2;
            Rehash(next_cap);
            pos = Locate(key).first;
        }
        Slot& slot = slots_[pos];
        if (slot.state == kEmpty) {
            ++occupied_;
        }
        slot.state = kOccupied;
        slot.key = key;
        slot.value = value;
        ++size_;
        return true;
    }

    inline std::optional<uint32_t> Find(uint64_t key) const {
        const size_t mask = slots_.size() - 1;
        size_t index = static_cast<size_t>(Mix(key)) & mask;
        for (;;) {
            const Slot& slot = slots_[index];
            if (slot.state == kEmpty) {
                return std::nullopt;
            }
            if (slot.state == kOccupied && slot.key == key) {
                return slot.value;
            }
            index = (index + 1) & mask;
        }
    }

    bool Erase(uint64_t key) {
        auto [pos, found] = Locate(key);
        if (!found) {
            return false;
        }
        slots_[pos].state = kDeleted;
        --size_;
        return true;
    }

private:
    std::pair<size_t, bool> Locate(uint64_t key) const {
        const size_t mask = slots_.size() - 1;
        size_t index = static_cast<size_t>(Mix(key)) & mask;
        size_t first_deleted = std::numeric_limits<size_t>::max();
        for (;;) {
            const Slot& slot = slots_[index];
            if (slot.state == kEmpty) {
                if (first_deleted != std::numeric_limits<size_t>::max()) {
                    return {first_deleted, false};
                }
                return {index, false};
            }
            if (slot.state == kOccupied) {
                if (slot.key == key) {
                    return {index, true};
                }
            } else if (first_deleted == std::numeric_limits<size_t>::max()) {
                first_deleted = index;
            }
            index = (index + 1) & mask;
        }
    }

    void Rehash(size_t new_cap) {
        std::vector<Slot> old = std::move(slots_);
        slots_.assign(new_cap, Slot{});
        size_ = 0;
        occupied_ = 0;
        const size_t mask = new_cap - 1;
        for (const Slot& slot : old) {
            if (slot.state == kOccupied) {
                size_t idx = static_cast<size_t>(Mix(slot.key)) & mask;
                for (;;) {
                    Slot& dst = slots_[idx];
                    if (dst.state == kEmpty) {
                        dst = slot;
                        ++size_;
                        ++occupied_;
                        break;
                    }
                    idx = (idx + 1) & mask;
                }
            }
        }
    }

    std::vector<Slot> slots_;
    size_t size_ = 0;
    size_t occupied_ = 0;
};

void RunSelfTests() {
    LinearMap m(8);
    constexpr size_t kN = 2000;
    for (size_t i = 0; i < kN; ++i) {
        Check(m.Insert(Mix(static_cast<uint64_t>(i) + 100), static_cast<uint32_t>(i)), "ins");
    }
    Check(m.Size() == kN, "size1");
    for (size_t i = 0; i < kN; ++i) {
        const uint64_t k = Mix(static_cast<uint64_t>(i) + 100);
        if (i % 2 == 0) {
            Check(!m.Insert(k, static_cast<uint32_t>(i) + 7), "overwrite");
        } else {
            Check(m.Erase(k), "erase1");
            Check(!m.Erase(k), "erase2");
        }
    }
    Check(m.Size() == kN / 2, "size2");
    for (size_t i = 0; i < kN; ++i) {
        const uint64_t k = Mix(static_cast<uint64_t>(i) + 100);
        if (i % 2 == 0) {
            Check(m.Find(k) == static_cast<uint32_t>(i) + 7, "find even");
        } else {
            Check(!m.Find(k).has_value(), "find odd");
        }
    }
    for (size_t i = 0; i < kN; ++i) {
        if (i % 2 == 1) {
            Check(m.Insert(Mix(static_cast<uint64_t>(i) + 100), static_cast<uint32_t>(i) + 99),
                  "reinsert");
        }
    }
    Check(m.Size() == kN, "size3");
}

}  // namespace

int main() {
    RunSelfTests();

    constexpr size_t kN = 65536;
    constexpr size_t kQ = 16384;
    constexpr size_t kRepeats = 200;

    LinearMap map(kN);
    std::vector<uint64_t> keys;
    keys.reserve(kN);
    for (size_t i = 0; i < kN; ++i) {
        const uint64_t k = Mix(static_cast<uint64_t>(i) + 1);
        const uint32_t v = static_cast<uint32_t>(i) ^ 0x5A5A1234u;
        keys.push_back(k);
        Check(map.Insert(k, v), "bench insert");
    }
    Check(map.Size() == kN, "bench size");

    std::vector<uint64_t> queries;
    queries.reserve(kQ);
    uint64_t rng = 0x9E3779B97F4A7C15ULL;
    for (size_t i = 0; i < kQ; ++i) {
        if ((i & 1u) == 0u) {
            const size_t idx = static_cast<size_t>(XorShift64(rng)) % kN;
            queries.push_back(keys[idx]);
        } else {
            const size_t miss_idx = kN + (static_cast<size_t>(XorShift64(rng)) % kN);
            queries.push_back(Mix(static_cast<uint64_t>(miss_idx) + 1));
        }
    }
    for (size_t j = kQ; j > 1; --j) {
        const size_t swap_idx = static_cast<size_t>(XorShift64(rng)) % j;
        std::swap(queries[j - 1], queries[swap_idx]);
    }

    const auto start = std::chrono::steady_clock::now();
    uint64_t checksum = 0;
    for (size_t rep = 0; rep < kRepeats; ++rep) {
        for (uint64_t k : queries) {
            if (auto v = map.Find(k); v.has_value()) {
                checksum += static_cast<uint64_t>(*v) + 1ULL;
            }
        }
    }
    const double elapsed_s =
        std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    const double elapsed_ms = elapsed_s * 1000.0;
    const size_t total_lookups = kQ * kRepeats;
    const double mops =
        elapsed_s > 0.0 ? static_cast<double>(total_lookups) / (elapsed_s * 1000000.0) : 0.0;

    constexpr size_t kChurnPairs = 4096;
    for (size_t i = 0; i < kChurnPairs; ++i) {
        const size_t idx = (i * 13) % kN;
        const uint64_t orig_k = keys[idx];
        const uint32_t orig_v = static_cast<uint32_t>(idx) ^ 0x5A5A1234u;
        const uint64_t repl_k = Mix(static_cast<uint64_t>(kN * 3 + i) + 1);
        Check(map.Erase(orig_k), "churn erase1");
        Check(map.Insert(repl_k, 0xCAFE0000u | static_cast<uint32_t>(i)), "churn ins1");
        Check(map.Erase(repl_k), "churn erase2");
        Check(map.Insert(orig_k, orig_v), "churn restore");
    }
    Check(map.Size() == kN, "churn size");

    uint64_t post_check = 0;
    for (uint64_t k : queries) {
        if (auto v = map.Find(k); v.has_value()) {
            post_check += static_cast<uint64_t>(*v) + 1ULL;
        }
    }
    Check(post_check * kRepeats == checksum, "churn checksum");

    std::printf("hashmap: self_tests=ok cap=%zu size=%zu\n", map.Capacity(), map.Size());
    std::printf("hashmap: lookups=%zu checksum=%llu elapsed_ms=%.3f mops=%.2f\n", total_lookups,
                static_cast<unsigned long long>(checksum), elapsed_ms, mops);
    std::printf("hashmap: churn_ops=%zu post_size=%zu ok\n", kChurnPairs * 4, map.Size());
    return 0;
}
