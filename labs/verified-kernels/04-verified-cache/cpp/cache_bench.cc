// Phase 2/3 C++20 counterpart for SIEVE (NSDI'24) & S3-FIFO (SOSP'23)
// using identical contiguous slot pools, LinearMap, trace, and bit-exact checksum as Rattle.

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

constexpr uint32_t kNone = std::numeric_limits<uint32_t>::max();
constexpr uint8_t kEmpty = 0;
constexpr uint8_t kOccupied = 1;
constexpr uint8_t kDeleted = 2;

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

struct MapSlot {
    uint8_t state = kEmpty;
    uint64_t key = 0;
    uint32_t value = 0;
};

class LinearMap {
public:
    explicit LinearMap(size_t expected) {
        size_t cap = 8;
        while (cap * 3 < expected * 4) {
            cap *= 2;
        }
        slots_.resize(cap);
    }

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
        MapSlot& slot = slots_[pos];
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
            const MapSlot& slot = slots_[index];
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
            const MapSlot& slot = slots_[index];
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
        std::vector<MapSlot> old = std::move(slots_);
        slots_.assign(new_cap, MapSlot{});
        size_ = 0;
        occupied_ = 0;
        const size_t mask = new_cap - 1;
        for (const MapSlot& slot : old) {
            if (slot.state == kOccupied) {
                size_t idx = static_cast<size_t>(Mix(slot.key)) & mask;
                for (;;) {
                    MapSlot& dst = slots_[idx];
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

    std::vector<MapSlot> slots_;
    size_t size_ = 0;
    size_t occupied_ = 0;
};

struct SieveNode {
    uint64_t key = 0;
    uint32_t prev = kNone;
    uint32_t next = kNone;
    bool visited = false;
};

class SieveCache {
public:
    explicit SieveCache(size_t cap) : cap_(cap), index_(cap) {
        nodes_.reserve(cap);
        for (size_t i = 0; i < cap; ++i) {
            uint32_t next_free = (i + 1 < cap) ? static_cast<uint32_t>(i + 1) : kNone;
            nodes_.push_back(SieveNode{0, kNone, next_free, false});
        }
        free_head_ = cap > 0 ? 0u : kNone;
    }

    bool Access(uint64_t key) {
        if (auto slot = index_.Find(key); slot.has_value()) {
            nodes_[*slot].visited = true;
            return true;
        }
        if (cap_ == 0) {
            return false;
        }
        uint32_t slot = 0;
        if (len_ == cap_) {
            slot = Evict();
        } else {
            slot = free_head_;
            free_head_ = nodes_[slot].next;
        }
        uint32_t old_head = head_;
        SieveNode& n = nodes_[slot];
        n.key = key;
        n.prev = kNone;
        n.next = old_head;
        n.visited = false;
        if (old_head != kNone) {
            nodes_[old_head].prev = slot;
        } else {
            tail_ = slot;
        }
        head_ = slot;
        Check(index_.Insert(key, slot), "sieve insert");
        ++len_;
        Check(len_ <= cap_, "sieve cap");
        return false;
    }

private:
    uint32_t Evict() {
        uint32_t cursor = (hand_ == kNone) ? tail_ : hand_;
        size_t steps = 0;
        const size_t bound = len_ * 2 + 1;
        for (;;) {
            Check(steps < bound, "sieve termination bound");
            SieveNode& n = nodes_[cursor];
            if (!n.visited) {
                break;
            }
            n.visited = false;
            ++demotions_;
            cursor = (n.prev == kNone) ? tail_ : n.prev;
            ++steps;
        }
        const uint32_t victim = cursor;
        const uint64_t v_key = nodes_[victim].key;
        const uint32_t v_prev = nodes_[victim].prev;
        const uint32_t v_next = nodes_[victim].next;
        hand_ = v_prev;
        if (v_prev != kNone) {
            nodes_[v_prev].next = v_next;
        } else {
            head_ = v_next;
        }
        if (v_next != kNone) {
            nodes_[v_next].prev = v_prev;
        } else {
            tail_ = v_prev;
        }
        Check(index_.Erase(v_key), "sieve erase");
        --len_;
        ++evictions_;
        return victim;
    }

    size_t cap_ = 0;
    std::vector<SieveNode> nodes_;
    LinearMap index_;
    uint32_t head_ = kNone;
    uint32_t tail_ = kNone;
    uint32_t hand_ = kNone;
    uint32_t free_head_ = kNone;
    size_t len_ = 0;
    uint64_t evictions_ = 0;
    uint64_t demotions_ = 0;
};

struct FifoSlot {
    uint64_t key = 0;
    uint8_t freq = 0;
};

class RingFifo {
public:
    explicit RingFifo(size_t cap)
        : ring_(cap == 0 ? 1 : cap), cap_(cap), index_(cap < 8 ? 8 : cap) {}

    inline bool Hit(uint64_t key) {
        if (auto slot = index_.Find(key); slot.has_value()) {
            FifoSlot& entry = ring_[*slot];
            if (entry.freq < 3) {
                ++entry.freq;
            }
            return true;
        }
        return false;
    }

    void Push(uint64_t key, uint8_t freq) {
        Check(len_ < cap_, "ring push cap");
        const size_t pos = tail_;
        ring_[pos] = FifoSlot{key, freq};
        Check(index_.Insert(key, static_cast<uint32_t>(pos)), "ring insert");
        tail_ = (tail_ + 1 == cap_) ? 0 : tail_ + 1;
        ++len_;
    }

    FifoSlot Pop() {
        Check(len_ > 0, "ring pop empty");
        const size_t pos = head_;
        const FifoSlot entry = ring_[pos];
        head_ = (head_ + 1 == cap_) ? 0 : head_ + 1;
        --len_;
        Check(index_.Erase(entry.key), "ring erase");
        return entry;
    }

    size_t Len() const { return len_; }

private:
    std::vector<FifoSlot> ring_;
    size_t cap_ = 0;
    size_t head_ = 0;
    size_t tail_ = 0;
    size_t len_ = 0;
    LinearMap index_;
};

class GhostFifo {
public:
    explicit GhostFifo(size_t cap)
        : ring_(cap == 0 ? 1 : cap, 0),
          alive_(cap == 0 ? 1 : cap, 0),
          cap_(cap),
          index_(cap < 8 ? 8 : cap) {}

    inline bool TakeIfPresent(uint64_t key) {
        if (auto slot = index_.Find(key); slot.has_value()) {
            const size_t idx = *slot;
            if (alive_[idx] != 0) {
                alive_[idx] = 0;
                Check(index_.Erase(key), "ghost erase");
                --len_;
                return true;
            }
        }
        return false;
    }

    void Push(uint64_t key) {
        if (cap_ == 0 || index_.Find(key).has_value()) {
            return;
        }
        while (len_ >= cap_) {
            const size_t h = head_;
            head_ = (head_ + 1 == cap_) ? 0 : head_ + 1;
            if (alive_[h] != 0) {
                alive_[h] = 0;
                index_.Erase(ring_[h]);
                --len_;
            }
        }
        size_t pos = tail_;
        if (alive_[pos] != 0) {
            index_.Erase(ring_[pos]);
            alive_[pos] = 0;
            --len_;
        }
        ring_[pos] = key;
        alive_[pos] = 1;
        index_.Insert(key, static_cast<uint32_t>(pos));
        tail_ = (pos + 1 == cap_) ? 0 : pos + 1;
        ++len_;
    }

private:
    std::vector<uint64_t> ring_;
    std::vector<uint8_t> alive_;
    size_t cap_ = 0;
    size_t head_ = 0;
    size_t tail_ = 0;
    size_t len_ = 0;
    LinearMap index_;
};

class S3FifoCache {
public:
    explicit S3FifoCache(size_t cap)
        : cap_(cap),
          small_cap_(cap >= 2 ? (cap / 10 > 0 ? cap / 10 : 1) : 0),
          main_cap_(cap - small_cap_),
          small_(cap),
          main_(cap),
          ghost_(main_cap_) {}

    bool Access(uint64_t key) {
        if (small_.Hit(key) || main_.Hit(key)) {
            return true;
        }
        if (cap_ == 0) {
            return false;
        }
        if (ghost_.TakeIfPresent(key)) {
            ++ghost_hits_;
            EnsureRoomForMain();
            main_.Push(key, 0);
        } else if (small_cap_ > 0) {
            EnsureRoomForSmall();
            small_.Push(key, 0);
        } else {
            EnsureRoomForMain();
            main_.Push(key, 0);
        }
        Check(small_.Len() + main_.Len() <= cap_, "s3 cap");
        return false;
    }

    uint64_t Promotions() const { return promotions_; }
    uint64_t GhostHits() const { return ghost_hits_; }

private:
    void EvictMain() {
        size_t steps = 0;
        const size_t bound = main_.Len() * 4 + 1;
        while (main_.Len() > 0) {
            Check(steps < bound, "s3 main termination");
            FifoSlot node = main_.Pop();
            if (node.freq > 0) {
                main_.Push(node.key, static_cast<uint8_t>(node.freq - 1));
            } else {
                ++evictions_;
                return;
            }
            ++steps;
        }
    }

    void EvictSmall() {
        while (small_.Len() > 0) {
            FifoSlot node = small_.Pop();
            if (node.freq > 0) {
                ++promotions_;
                bool evicted = false;
                if (main_.Len() >= main_cap_ && main_.Len() > 0) {
                    EvictMain();
                    evicted = true;
                }
                main_.Push(node.key, 0);
                if (evicted) {
                    return;
                }
            } else {
                ++evictions_;
                ghost_.Push(node.key);
                return;
            }
        }
        if (main_.Len() > 0) {
            EvictMain();
        }
    }

    void EnsureRoomForSmall() {
        while (small_.Len() + main_.Len() >= cap_) {
            if (small_.Len() >= small_cap_ && small_.Len() > 0) {
                EvictSmall();
            } else {
                EvictMain();
            }
        }
    }

    void EnsureRoomForMain() {
        while (small_.Len() + main_.Len() >= cap_) {
            if (main_.Len() > 0 && (main_.Len() >= main_cap_ || small_.Len() == 0)) {
                EvictMain();
            } else {
                EvictSmall();
            }
        }
    }

    size_t cap_ = 0;
    size_t small_cap_ = 0;
    size_t main_cap_ = 0;
    RingFifo small_;
    RingFifo main_;
    GhostFifo ghost_;
    uint64_t promotions_ = 0;
    uint64_t ghost_hits_ = 0;
    uint64_t evictions_ = 0;
};

std::vector<uint64_t> BuildTrace() {
    std::vector<uint64_t> trace;
    trace.reserve(200000);
    uint64_t rng = 0xD1B54A32D192ED03ULL;
    for (size_t i = 0; i < 80000; ++i) {
        const uint64_t r = XorShift64(rng);
        trace.push_back((r % 10 < 8) ? (r % 1024) : ((r >> 8) % 32768));
    }
    for (uint64_t i = 0; i < 40000; ++i) {
        const uint64_t r = XorShift64(rng);
        trace.push_back((i % 10 == 0) ? (r % 1024) : (100000ULL + i));
    }
    for (size_t i = 0; i < 80000; ++i) {
        const uint64_t r = XorShift64(rng);
        trace.push_back((r % 10 < 8) ? (512 + (r % 3072)) : ((r >> 8) % 16384));
    }
    return trace;
}

void RunSelfTests() {
    SieveCache s(3);
    Check(!s.Access(1), "s1");
    Check(!s.Access(2), "s2");
    Check(!s.Access(3), "s3");
    Check(s.Access(1), "s1 hit");
    Check(!s.Access(4), "s4 evict 2");
    Check(s.Access(1), "s1 survived");
    Check(!s.Access(2), "s2 evicted");

    S3FifoCache f(10);
    Check(!f.Access(42), "f42");
    Check(f.Access(42), "f42 hit");
    for (uint64_t k = 100; k < 109; ++k) {
        Check(!f.Access(k), "f fill");
    }
    Check(!f.Access(200), "f200 promote");
    Check(f.Promotions() == 1, "f promote count");
    Check(f.Access(42), "f42 in main");
}

}  // namespace

int main() {
    RunSelfTests();

    const auto trace = BuildTrace();
    constexpr size_t kCap = 4096;
    constexpr size_t kRepeats = 5;

    const auto start = std::chrono::steady_clock::now();
    uint64_t sieve_hits_total = 0;
    uint64_t s3_hits_total = 0;
    uint64_t s3_promotes_total = 0;
    uint64_t s3_ghost_hits_total = 0;
    uint64_t checksum = 0;

    for (size_t rep = 0; rep < kRepeats; ++rep) {
        SieveCache sieve(kCap);
        uint64_t sh = 0;
        for (size_t i = 0; i < trace.size(); ++i) {
            if (sieve.Access(trace[i])) {
                ++sh;
                checksum += (static_cast<uint64_t>(i) + 1ULL) ^ trace[i];
            }
        }
        sieve_hits_total += sh;

        S3FifoCache s3(kCap);
        uint64_t fh = 0;
        for (size_t i = 0; i < trace.size(); ++i) {
            if (s3.Access(trace[i])) {
                ++fh;
                checksum += ((static_cast<uint64_t>(i) + 1ULL) * 3ULL) ^ trace[i];
            }
        }
        s3_hits_total += fh;
        s3_promotes_total += s3.Promotions();
        s3_ghost_hits_total += s3.GhostHits();
    }

    const double elapsed_s =
        std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    const double elapsed_ms = elapsed_s * 1000.0;
    const size_t total_ops = trace.size() * 2 * kRepeats;
    const double mops =
        elapsed_s > 0.0 ? static_cast<double>(total_ops) / (elapsed_s * 1000000.0) : 0.0;

    std::printf(
        "cache: self_tests=ok sieve_hits=%llu s3_hits=%llu s3_promotes=%llu s3_ghost_hits=%llu\n",
        static_cast<unsigned long long>(sieve_hits_total / kRepeats),
        static_cast<unsigned long long>(s3_hits_total / kRepeats),
        static_cast<unsigned long long>(s3_promotes_total / kRepeats),
        static_cast<unsigned long long>(s3_ghost_hits_total / kRepeats));
    std::printf("cache: ops=%zu checksum=%llu elapsed_ms=%.3f mops=%.2f\n", total_ops,
                static_cast<unsigned long long>(checksum), elapsed_ms, mops);
    return 0;
}
