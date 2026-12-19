#ifndef HASHMAP_LAB_MAPS_MAPS_H_
#define HASHMAP_LAB_MAPS_MAPS_H_

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string_view>
#include <type_traits>
#include <unordered_map>
#include <utility>
#include <vector>

#if defined(__SSE2__)
#include <emmintrin.h>
#endif

namespace hashmap_lab {

inline std::uint64_t Mix(std::uint64_t value) {
    value = (value ^ (value >> 30)) * 0xbf58476d1ce4e5b9ULL;
    value = (value ^ (value >> 27)) * 0x94d049bb133111ebULL;
    return value ^ (value >> 31);
}

template <typename Key>
struct Hash {
    std::size_t operator()(Key key) const {
        if constexpr (std::is_same_v<Key, std::string_view>) {
            std::uint64_t hash = 14695981039346656037ULL;
            for (unsigned char byte : key) hash = (hash ^ byte) * 1099511628211ULL;
            return Mix(hash);
        } else {
            return Mix(key);
        }
    }
};

struct Allocation {
    std::size_t live = 0;
};

template <typename T>
struct CountingAllocator {
    using value_type = T;
    Allocation* allocation;
    explicit CountingAllocator(Allocation* value) : allocation(value) {}
    template <typename U>
    CountingAllocator(const CountingAllocator<U>& other) : allocation(other.allocation) {}
    T* allocate(std::size_t count) {
        T* result = std::allocator<T> {}.allocate(count);
        allocation->live += count * sizeof(T);
        return result;
    }
    void deallocate(T* ptr, std::size_t count) {
        allocation->live -= count * sizeof(T);
        std::allocator<T> {}.deallocate(ptr, count);
    }
    template <typename U>
    bool operator==(const CountingAllocator<U>& other) const {
        return allocation == other.allocation;
    }
};

template <typename Key>
class StdMap {
public:
    explicit StdMap(std::size_t expected = 0, double load = 0.75)
            : map_(0, Hash<Key> {}, std::equal_to<Key> {}, Allocator(&allocation_)) {
        map_.max_load_factor(load);
        if (expected) map_.reserve(expected);
    }
    bool Insert(Key key, std::uint32_t value) { return map_.insert_or_assign(key, value).second; }
    bool Erase(Key key) { return map_.erase(key) != 0; }
    std::optional<std::uint32_t> Find(Key key) const {
        auto found = map_.find(key);
        if (found == map_.end()) return std::nullopt;
        return found->second;
    }
    std::size_t Size() const { return map_.size(); }
    std::size_t Capacity() const { return map_.bucket_count(); }
    std::size_t Bytes() const { return sizeof(*this) + allocation_.live; }
    StdMap(const StdMap&) = delete;
    StdMap& operator=(const StdMap&) = delete;

private:
    using Allocator = CountingAllocator<std::pair<const Key, std::uint32_t>>;
    Allocation allocation_;
    std::unordered_map<Key, std::uint32_t, Hash<Key>, std::equal_to<Key>, Allocator> map_;
};

struct ProbeStats {
    std::size_t probes = 0;
    std::size_t comparisons = 0;
};

// Linear probing with tombstones. Keys are non-owning; the caller owns stable storage.
template <typename Key>
class LinearMap {
public:
    explicit LinearMap(std::size_t expected = 0, double load = 0.75) : max_load_(load) {
        if (!(load > 0 && load < 1)) throw std::invalid_argument("load must be in (0, 1)");
        std::size_t capacity = 8;
        while (capacity * load < expected) capacity *= 2;
        slots_.resize(capacity);
    }
    bool Insert(Key key, std::uint32_t value) {
        auto [position, found] = Locate(key);
        if (found) {
            slots_[position].value = value;
            return false;
        }
        if (occupied_ + 1 > slots_.size() * max_load_) {
            Rehash((size_ + 1 <= slots_.size() * max_load_) ? slots_.size() : slots_.size() * 2);
            position = Locate(key).first;
        }
        if (slots_[position].state == State::kEmpty) ++occupied_;
        slots_[position] = {key, value, State::kLive};
        ++size_;
        return true;
    }
    bool Erase(Key key) {
        const auto [position, found] = Locate(key);
        if (!found) return false;
        slots_[position].state = State::kDeleted;
        --size_;
        return true;
    }
    std::optional<std::uint32_t> Find(Key key) const {
        const std::size_t mask = slots_.size() - 1;
        std::size_t index = Hash<Key> {}(key)&mask;
        for (std::size_t steps = 0; steps < slots_.size(); ++steps) {
            const auto& slot = slots_[index];
            if (slot.state == State::kEmpty) return std::nullopt;
            if (slot.state == State::kLive && slot.key == key) return slot.value;
            index = (index + 1) & mask;
        }
        return std::nullopt;
    }
    ProbeStats Diagnose(Key key) const {
        ProbeStats stats;
        const std::size_t mask = slots_.size() - 1;
        std::size_t index = Hash<Key> {}(key)&mask;
        for (std::size_t steps = 0; steps < slots_.size(); ++steps) {
            const auto& slot = slots_[index];
            ++stats.probes;
            if (slot.state == State::kEmpty) break;
            if (slot.state == State::kLive) {
                ++stats.comparisons;
                if (slot.key == key) break;
            }
            index = (index + 1) & mask;
        }
        return stats;
    }
    std::size_t Size() const { return size_; }
    std::size_t Capacity() const { return slots_.size(); }
    std::size_t Bytes() const { return sizeof(*this) + slots_.capacity() * sizeof(Slot); }

private:
    enum class State : std::uint8_t { kEmpty, kLive, kDeleted };
    struct Slot {
        Key key {};
        std::uint32_t value = 0;
        State state = State::kEmpty;
    };
    std::pair<std::size_t, bool> Locate(Key key) const {
        const std::size_t mask = slots_.size() - 1;
        std::size_t index = Hash<Key> {}(key)&mask;
        std::size_t deleted = slots_.size();
        for (std::size_t steps = 0; steps < slots_.size(); ++steps) {
            const auto& slot = slots_[index];
            if (slot.state == State::kEmpty) {
                return {deleted == slots_.size() ? index : deleted, false};
            }
            if (slot.state == State::kLive && slot.key == key) return {index, true};
            if (slot.state == State::kDeleted && deleted == slots_.size()) deleted = index;
            index = (index + 1) & mask;
        }
        if (deleted != slots_.size()) return {deleted, false};
        throw std::logic_error("linear probing invariant: no free slot");
    }
    void Rehash(std::size_t capacity) {
        auto old = std::move(slots_);
        slots_ = std::vector<Slot>(capacity);
        size_ = 0;
        occupied_ = 0;
        for (const auto& slot : old) {
            if (slot.state == State::kLive) Insert(slot.key, slot.value);
        }
    }
    std::vector<Slot> slots_;
    std::size_t size_ = 0;
    std::size_t occupied_ = 0;
    double max_load_;
};

// SwissTable-style open addressing with 7-bit H2 control bytes and 16-way SIMD group probing
// (SSE2 `_mm_cmpeq_epi8` + `_mm_movemask_epi8` on x86_64, portable scalar fallback elsewhere).
// Uses triangular group probing and empty-group tombstone elision on Erase.
template <typename Key>
class SwissMap {
public:
    static constexpr std::size_t kGroupWidth = 16;
    static constexpr std::int8_t kEmpty = static_cast<std::int8_t>(0x80);
    static constexpr std::int8_t kDeleted = static_cast<std::int8_t>(0xFE);
    static constexpr std::int8_t kSentinel = static_cast<std::int8_t>(0xFF);

    explicit SwissMap(std::size_t expected = 0, double load = 0.75) : max_load_(load) {
        if (!(load > 0 && load < 1)) throw std::invalid_argument("load must be in (0, 1)");
        std::size_t cap = kGroupWidth;
        while (cap * load < expected) cap *= 2;
        Reset(cap);
    }

    bool Insert(Key key, std::uint32_t value) {
        const std::size_t hash = Hash<Key> {}(key);
        const std::int8_t h2 = H2(hash);
        const std::size_t mask = capacity_ - 1;
        std::size_t offset = H1(hash) & mask;
        std::size_t jump = kGroupWidth;
        std::size_t first_deleted = capacity_;

        while (true) {
            const Group group(ctrl_.data() + offset);
            std::uint32_t match = group.Match(h2);
            while (match) {
                const std::size_t idx = (offset + Ctz(match)) & mask;
                if (slots_[idx].key == key) {
                    slots_[idx].value = value;
                    return false;
                }
                match &= (match - 1);
            }
            if (first_deleted == capacity_) {
                const std::uint32_t del = group.MatchDeleted();
                if (del) first_deleted = (offset + Ctz(del)) & mask;
            }
            const std::uint32_t empty = group.MatchEmpty();
            if (empty) {
                std::size_t target = (first_deleted != capacity_) ? first_deleted
                                                                  : ((offset + Ctz(empty)) & mask);
                if (ctrl_[target] == kEmpty) {
                    if (occupied_ + 1 > max_occupied_) {
                        const std::size_t next_cap =
                                (size_ + 1 <= max_occupied_) ? capacity_ : capacity_ * 2;
                        Rehash(next_cap);
                        return Insert(key, value);
                    }
                    ++occupied_;
                }
                SetCtrl(target, h2);
                slots_[target] = {key, value};
                ++size_;
                return true;
            }
            offset = (offset + jump) & mask;
            jump += kGroupWidth;
        }
    }

    bool Erase(Key key) {
        const std::size_t hash = Hash<Key> {}(key);
        const std::int8_t h2 = H2(hash);
        const std::size_t mask = capacity_ - 1;
        std::size_t offset = H1(hash) & mask;
        std::size_t jump = kGroupWidth;

        while (true) {
            const Group group(ctrl_.data() + offset);
            std::uint32_t match = group.Match(h2);
            while (match) {
                const std::size_t idx = (offset + Ctz(match)) & mask;
                if (slots_[idx].key == key) {
                    // Empty-slot elision (Abseil SwissTable invariant): we may mark `idx` kEmpty
                    // iff every 16-byte probe window covering `idx` already has another kEmpty.
                    // Let B in [1..16] be distance backward to nearest kEmpty in [idx-16..idx-1],
                    // and A in [1..15] be distance forward to nearest kEmpty in [idx+1..idx+15].
                    // Every window of width W covering `idx` hits an empty iff A + B <= W.
                    const std::uint32_t mask_before =
                            Group(ctrl_.data() + ((idx - kGroupWidth) & mask)).MatchEmpty();
                    const std::uint32_t mask_after = Group(ctrl_.data() + idx).MatchEmpty();
                    const bool can_elide =
                            mask_before != 0 && mask_after != 0 &&
                            (kGroupWidth -
                             (31U - static_cast<std::uint32_t>(__builtin_clz(mask_before)))) +
                                            static_cast<std::uint32_t>(__builtin_ctz(mask_after)) <=
                                    kGroupWidth;
                    if (can_elide) {
                        SetCtrl(idx, kEmpty);
                        --occupied_;
                    } else {
                        SetCtrl(idx, kDeleted);
                    }
                    --size_;
                    return true;
                }
                match &= (match - 1);
            }
            if (group.MatchEmpty() != 0) return false;
            offset = (offset + jump) & mask;
            jump += kGroupWidth;
        }
    }

    std::optional<std::uint32_t> Find(Key key) const {
        const std::size_t hash = Hash<Key> {}(key);
        const std::int8_t h2 = H2(hash);
        const std::size_t mask = capacity_ - 1;
        std::size_t offset = H1(hash) & mask;
        std::size_t jump = kGroupWidth;

        while (true) {
            const Group group(ctrl_.data() + offset);
            std::uint32_t match = group.Match(h2);
            while (match) {
                const std::size_t idx = (offset + Ctz(match)) & mask;
                if (slots_[idx].key == key) return slots_[idx].value;
                match &= (match - 1);
            }
            if (group.MatchEmpty() != 0) return std::nullopt;
            offset = (offset + jump) & mask;
            jump += kGroupWidth;
        }
    }

    ProbeStats Diagnose(Key key) const {
        ProbeStats stats;
        const std::size_t hash = Hash<Key> {}(key);
        const std::int8_t h2 = H2(hash);
        const std::size_t mask = capacity_ - 1;
        std::size_t offset = H1(hash) & mask;
        std::size_t jump = kGroupWidth;

        while (true) {
            ++stats.probes;
            const Group group(ctrl_.data() + offset);
            std::uint32_t match = group.Match(h2);
            while (match) {
                const std::size_t idx = (offset + Ctz(match)) & mask;
                ++stats.comparisons;
                if (slots_[idx].key == key) return stats;
                match &= (match - 1);
            }
            if (group.MatchEmpty() != 0) return stats;
            offset = (offset + jump) & mask;
            jump += kGroupWidth;
        }
    }

    std::size_t Size() const { return size_; }
    std::size_t Capacity() const { return capacity_; }
    std::size_t Bytes() const {
        return sizeof(*this) + ctrl_.capacity() * sizeof(std::int8_t) +
               slots_.capacity() * sizeof(Slot);
    }

private:
    struct Slot {
        Key key {};
        std::uint32_t value = 0;
    };

    struct Group {
#if defined(__SSE2__)
        __m128i ctrl;
        explicit Group(const std::int8_t* ptr)
                : ctrl(_mm_loadu_si128(reinterpret_cast<const __m128i*>(ptr))) {}
        std::uint32_t Match(std::int8_t byte) const {
            return static_cast<std::uint32_t>(
                    _mm_movemask_epi8(_mm_cmpeq_epi8(ctrl, _mm_set1_epi8(byte))));
        }
        std::uint32_t MatchEmpty() const { return Match(kEmpty); }
        std::uint32_t MatchDeleted() const { return Match(kDeleted); }
#else
        const std::int8_t* ptr;
        explicit Group(const std::int8_t* p) : ptr(p) {}
        std::uint32_t Match(std::int8_t byte) const {
            std::uint32_t mask = 0;
            for (std::size_t i = 0; i < kGroupWidth; ++i) {
                if (ptr[i] == byte) mask |= (1U << i);
            }
            return mask;
        }
        std::uint32_t MatchEmpty() const { return Match(kEmpty); }
        std::uint32_t MatchDeleted() const { return Match(kDeleted); }
#endif
    };

    static std::size_t H1(std::size_t hash) { return hash >> 7; }
    static std::int8_t H2(std::size_t hash) { return static_cast<std::int8_t>(hash & 0x7F); }
    static std::size_t Ctz(std::uint32_t mask) {
        return static_cast<std::size_t>(__builtin_ctz(mask));
    }

    void SetCtrl(std::size_t idx, std::int8_t val) {
        ctrl_[idx] = val;
        // Mirror the first kGroupWidth control bytes at the tail so unaligned 16B loads never wrap.
        if (idx < kGroupWidth) ctrl_[capacity_ + idx] = val;
    }

    void Reset(std::size_t cap) {
        capacity_ = cap;
        // Always leave at least one kEmpty slot in the table so probes always terminate.
        max_occupied_ = std::min(cap - 1, static_cast<std::size_t>(cap * max_load_));
        ctrl_.assign(cap + kGroupWidth, kEmpty);
        slots_.resize(cap);
        size_ = 0;
        occupied_ = 0;
    }

    void Rehash(std::size_t new_cap) {
        auto old_ctrl = std::move(ctrl_);
        auto old_slots = std::move(slots_);
        const std::size_t old_cap = capacity_;
        Reset(new_cap);
        for (std::size_t i = 0; i < old_cap; ++i) {
            if (old_ctrl[i] >= 0) Insert(old_slots[i].key, old_slots[i].value);
        }
    }

    std::vector<std::int8_t> ctrl_;
    std::vector<Slot> slots_;
    std::size_t capacity_ = 0;
    std::size_t max_occupied_ = 0;
    std::size_t size_ = 0;
    std::size_t occupied_ = 0;
    double max_load_;
};

template <typename Key>
class SortedMap {
public:
    explicit SortedMap(const std::vector<Key>& keys) {
        for (std::size_t i = 0; i < keys.size(); ++i) entries_.emplace_back(keys[i], i + 1);
        std::sort(entries_.begin(), entries_.end());
    }
    std::optional<std::uint32_t> Find(Key key) const {
        auto found =
                std::lower_bound(entries_.begin(), entries_.end(), key,
                                 [](const auto& entry, Key query) { return entry.first < query; });
        if (found == entries_.end() || found->first != key) return std::nullopt;
        return found->second;
    }
    std::size_t Size() const { return entries_.size(); }
    std::size_t Capacity() const { return entries_.capacity(); }
    std::size_t Bytes() const { return sizeof(*this) + entries_.capacity() * sizeof(entries_[0]); }

private:
    std::vector<std::pair<Key, std::uint32_t>> entries_;
};

} // namespace hashmap_lab
#endif // HASHMAP_LAB_MAPS_MAPS_H_
