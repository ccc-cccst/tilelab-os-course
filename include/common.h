#pragma once
#include <array>
#include <cstdint>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>
namespace oslab {
using Bytes = std::vector<uint8_t>;
struct Error : std::runtime_error {
    int code;
    Error(int c, const std::string &s) : std::runtime_error(s), code(c) {}
};
uint32_t crc32(const void *p, size_t n);
uint64_t now_ms();
// Only now_ms() is used for timers. Persistent records carry their clock domain.
struct TimePoint {
    uint64_t unix_ms = 0, monotonic_ms = 0;
    std::string boot_id;
};
uint64_t unix_ms();
const std::string &kernel_boot_id();
bool valid_boot_id(const std::string &value);
TimePoint record_time();
std::optional<uint64_t> elapsed_ms(const TimePoint &start, const TimePoint &end);
const char *timing_status(const TimePoint &start, const TimePoint &end);
std::string json_quote(const std::string &s);
void read_exact(int fd, void *data, size_t n);
void write_exact(int fd, const void *data, size_t n);
Bytes host_read(const std::string &path);
void host_write(const std::string &path, const Bytes &data);
} // namespace oslab
