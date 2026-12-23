#ifndef WSTP_CACHE_PADDING_H_
#define WSTP_CACHE_PADDING_H_

#include <cstddef>

namespace wstp {

// Cache line size on most modern CPUs (including Apple Silicon)
inline constexpr size_t kCacheLineSize = 64;

// Align to cache line boundary to prevent false sharing
#define WSTP_CACHELINE_ALIGN alignas(::wstp::kCacheLineSize)

// Pad a struct member to fill a cache line.
// Prefer WSTP_CACHELINE_ALIGN when directly aligning a member:
//   WSTP_CACHELINE_ALIGN int counter;
//
// For explicit byte padding after a member of known byte size:
//   struct Foo {
//     int a;
//     WSTP_CACHELINE_PADDING(sizeof(int));  // Adds 60 bytes so `b` starts at offset 64
//     int b;
//   };

// Helper to create padding
template <size_t N = kCacheLineSize>
struct CachePadding {
    char padding[N];
};

// Zero-byte specialization avoids both illegal zero-length arrays (-Wpedantic)
// and wasting a redundant 64-byte cache line when bytes % kCacheLineSize == 0.
template <>
struct CachePadding<0> {};

#define WSTP_DETAIL_CONCAT_IMPL(a, b) a##b
#define WSTP_DETAIL_CONCAT(a, b) WSTP_DETAIL_CONCAT_IMPL(a, b)

#ifdef __COUNTER__
#define WSTP_DETAIL_UNIQUE_PADDING_NAME WSTP_DETAIL_CONCAT(wstp_cache_padding_, __COUNTER__)
#else
#define WSTP_DETAIL_UNIQUE_PADDING_NAME WSTP_DETAIL_CONCAT(wstp_cache_padding_, __LINE__)
#endif

#if defined(_MSC_VER) && _MSC_VER >= 1929
#define WSTP_DETAIL_NO_UNIQUE_ADDRESS [[msvc::no_unique_address]]
#elif defined(__has_cpp_attribute)
#if __has_cpp_attribute(no_unique_address)
#define WSTP_DETAIL_NO_UNIQUE_ADDRESS [[no_unique_address]]
#else
#define WSTP_DETAIL_NO_UNIQUE_ADDRESS
#endif
#else
#define WSTP_DETAIL_NO_UNIQUE_ADDRESS
#endif

// Insert padding bytes to align the next member to a cache-line boundary.
// `bytes` is the byte size of the preceding field(s); exact multiples of
// kCacheLineSize contribute 0 bytes (when [[no_unique_address]] is supported).
#define WSTP_CACHELINE_PADDING(bytes)                                                       \
    WSTP_DETAIL_NO_UNIQUE_ADDRESS ::wstp::CachePadding<                                     \
            (::wstp::kCacheLineSize -                                                       \
             (static_cast<size_t>(bytes) % ::wstp::kCacheLineSize)) %                       \
            ::wstp::kCacheLineSize>                                                         \
            WSTP_DETAIL_UNIQUE_PADDING_NAME

} // namespace wstp

#endif // WSTP_CACHE_PADDING_H_
