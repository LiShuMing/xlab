#ifndef TINYKV_UTIL_CODING_HPP_
#define TINYKV_UTIL_CODING_HPP_

#include <cstddef>
#include <cstdint>
#include <string>

namespace tinykv {

// Little-endian fixed-width encoding helpers and standard Castagnoli CRC32C.
void AppendFixed32(std::string* dst, uint32_t value);
void AppendFixed64(std::string* dst, uint64_t value);

[[nodiscard]] auto DecodeFixed32(const char* ptr) noexcept -> uint32_t;
[[nodiscard]] auto DecodeFixed64(const char* ptr) noexcept -> uint64_t;

// Standard Castagnoli CRC32C (polynomial 0x82F63B78, check("123456789") == 0xE3069283).
[[nodiscard]] auto Crc32cExtend(uint32_t init_crc, const char* data, size_t n) noexcept -> uint32_t;
[[nodiscard]] auto Crc32c(const char* data, size_t n) noexcept -> uint32_t;

// Helper for durable file synchronization on POSIX filesystems.
[[nodiscard]] auto SyncFilePath(const std::string& path) noexcept -> bool;
[[nodiscard]] auto SyncDirectoryPath(const std::string& dir_path) noexcept -> bool;

} // namespace tinykv

#endif // TINYKV_UTIL_CODING_HPP_
