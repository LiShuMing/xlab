#include "tinykv/util/coding.hpp"

#include <fcntl.h>
#include <unistd.h>

#include <array>

namespace tinykv {
namespace {

constexpr uint32_t kCrc32cPoly = 0x82F63B78U;

auto BuildCrc32cTable() noexcept -> std::array<uint32_t, 256> {
    std::array<uint32_t, 256> table {};
    for (uint32_t i = 0; i < 256; ++i) {
        uint32_t crc = i;
        for (int bit = 0; bit < 8; ++bit) {
            crc = (crc & 1U) ? ((crc >> 1U) ^ kCrc32cPoly) : (crc >> 1U);
        }
        table[i] = crc;
    }
    return table;
}

const std::array<uint32_t, 256>& Crc32cTable() noexcept {
    static const std::array<uint32_t, 256> kTable = BuildCrc32cTable();
    return kTable;
}

} // namespace

void AppendFixed32(std::string* dst, uint32_t value) {
    char buf[4];
    buf[0] = static_cast<char>(value & 0xFFU);
    buf[1] = static_cast<char>((value >> 8U) & 0xFFU);
    buf[2] = static_cast<char>((value >> 16U) & 0xFFU);
    buf[3] = static_cast<char>((value >> 24U) & 0xFFU);
    dst->append(buf, sizeof(buf));
}

void AppendFixed64(std::string* dst, uint64_t value) {
    char buf[8];
    for (int i = 0; i < 8; ++i) {
        buf[i] = static_cast<char>((value >> (8 * i)) & 0xFFULL);
    }
    dst->append(buf, sizeof(buf));
}

auto DecodeFixed32(const char* ptr) noexcept -> uint32_t {
    const auto* u = reinterpret_cast<const unsigned char*>(ptr);
    return static_cast<uint32_t>(u[0]) | (static_cast<uint32_t>(u[1]) << 8U) |
           (static_cast<uint32_t>(u[2]) << 16U) | (static_cast<uint32_t>(u[3]) << 24U);
}

auto DecodeFixed64(const char* ptr) noexcept -> uint64_t {
    const auto* u = reinterpret_cast<const unsigned char*>(ptr);
    uint64_t out = 0;
    for (int i = 0; i < 8; ++i) {
        out |= static_cast<uint64_t>(u[i]) << (8 * i);
    }
    return out;
}

auto Crc32cExtend(uint32_t init_crc, const char* data, size_t n) noexcept -> uint32_t {
    const auto& table = Crc32cTable();
    uint32_t crc = init_crc ^ 0xFFFFFFFFU;
    const auto* bytes = reinterpret_cast<const unsigned char*>(data);
    for (size_t i = 0; i < n; ++i) {
        crc = table[(crc ^ bytes[i]) & 0xFFU] ^ (crc >> 8U);
    }
    return crc ^ 0xFFFFFFFFU;
}

auto Crc32c(const char* data, size_t n) noexcept -> uint32_t {
    return Crc32cExtend(0, data, n);
}

auto SyncFilePath(const std::string& path) noexcept -> bool {
    int fd = ::open(path.c_str(), O_RDONLY);
    if (fd < 0) return false;
    bool ok = (::fsync(fd) == 0);
    ::close(fd);
    return ok;
}

auto SyncDirectoryPath(const std::string& dir_path) noexcept -> bool {
    int fd = ::open(dir_path.c_str(), O_RDONLY | O_DIRECTORY);
    if (fd < 0) return false;
    bool ok = (::fsync(fd) == 0);
    ::close(fd);
    return ok;
}

} // namespace tinykv
