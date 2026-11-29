#ifndef TINYKV_UTIL_COMPARATOR_HPP_
#define TINYKV_UTIL_COMPARATOR_HPP_
#include "tinykv/memtable/skiplist.hpp"
namespace tinykv {
// Shares the SkipList comparator interface; no SSTable separator API is provided.
class BytewiseComparator : public Comparator<Slice> {
   public:
    auto Compare(const Slice& a, const Slice& b) const -> int override { return a.Compare(b); }
    auto Name() const -> const char* { return "tinykv.BytewiseComparator"; }
};
}  // namespace tinykv
#endif
