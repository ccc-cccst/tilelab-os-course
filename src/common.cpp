#include "common.h"
#include <cerrno>
#include <chrono>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <sys/stat.h>
#include <unistd.h>
namespace oslab {
uint32_t crc32(const void *ptr, size_t n) {
    static const std::array<uint32_t, 256> table = [] {
        std::array<uint32_t, 256> values{};
        for (uint32_t i = 0; i < values.size(); ++i) {
            uint32_t c = i;
            for (int k = 0; k < 8; ++k)
                c = (c >> 1) ^ (0xedb88320u & uint32_t(-int(c & 1)));
            values[i] = c;
        }
        return values;
    }();
    const auto *p = static_cast<const uint8_t *>(ptr);
    uint32_t c = ~0u;
    for (size_t i = 0; i < n; ++i)
        c = table[(c ^ p[i]) & 255] ^ (c >> 8);
    return ~c;
}
uint64_t now_ms() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
               std::chrono::steady_clock::now().time_since_epoch())
        .count();
}
uint64_t unix_ms() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
               std::chrono::system_clock::now().time_since_epoch())
        .count();
}
bool valid_boot_id(const std::string &value) {
    if (value.size() != 36)
        return false;
    for (size_t i = 0; i < value.size(); ++i) {
        if (i == 8 || i == 13 || i == 18 || i == 23) {
            if (value[i] != '-')
                return false;
        } else if (!((value[i] >= '0' && value[i] <= '9') || (value[i] >= 'a' && value[i] <= 'f')))
            return false;
    }
    return true;
}
const std::string &kernel_boot_id() {
    static const std::string id = [] {
        std::ifstream input("/proc/sys/kernel/random/boot_id");
        std::string value;
        std::getline(input, value);
        if (!valid_boot_id(value))
            throw Error(EIO, "cannot read kernel boot ID");
        return value;
    }();
    return id;
}
TimePoint record_time() { return {unix_ms(), now_ms(), kernel_boot_id()}; }
std::optional<uint64_t> elapsed_ms(const TimePoint &start, const TimePoint &end) {
    if (start.boot_id.empty() || start.boot_id != end.boot_id ||
        end.monotonic_ms < start.monotonic_ms)
        return std::nullopt;
    return end.monotonic_ms - start.monotonic_ms;
}
const char *timing_status(const TimePoint &start, const TimePoint &end) {
    if (start.boot_id.empty())
        return "legacy_unknown";
    if (end.boot_id.empty())
        return "open";
    if (start.boot_id != end.boot_id)
        return "cross_boot";
    if (end.monotonic_ms < start.monotonic_ms)
        return "invalid_monotonic";
    return end.unix_ms < start.unix_ms ? "wall_clock_adjusted" : "monotonic";
}
std::string json_quote(const std::string &s) {
    std::string out = "\"";
    const char *hex = "0123456789abcdef";
    for (unsigned char c : s) {
        if (c == '"' || c == '\\') {
            out += '\\';
            out += char(c);
        } else if (c < 32) {
            out += "\\u00";
            out += hex[c >> 4];
            out += hex[c & 15];
        } else
            out += char(c);
    }
    return out + '"';
}
void read_exact(int fd, void *dst, size_t n) {
    auto *p = static_cast<uint8_t *>(dst);
    while (n) {
        ssize_t r = ::read(fd, p, n);
        if (r < 0 && errno == EINTR)
            continue;
        if (r <= 0)
            throw Error(r == 0 ? EPIPE : errno, "read failed");
        p += r;
        n -= size_t(r);
    }
}
void write_exact(int fd, const void *src, size_t n) {
    const auto *p = static_cast<const uint8_t *>(src);
    while (n) {
        ssize_t r = ::write(fd, p, n);
        if (r < 0 && errno == EINTR)
            continue;
        if (r <= 0)
            throw Error(errno, "write failed");
        p += r;
        n -= size_t(r);
    }
}
Bytes host_read(const std::string &path) {
    int fd = open(path.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        throw Error(errno, "cannot open " + path);
    struct stat s{};
    if (fstat(fd, &s) < 0 || s.st_size < 0 || s.st_size > 512LL * 1024 * 1024) {
        close(fd);
        throw Error(EFBIG, "invalid input size");
    }
    Bytes b(size_t(s.st_size));
    try {
        read_exact(fd, b.data(), b.size());
    } catch (...) {
        close(fd);
        throw;
    }
    close(fd);
    return b;
}
void host_write(const std::string &path, const Bytes &b) {
    int fd = open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (fd < 0)
        throw Error(errno, "cannot write " + path);
    try {
        write_exact(fd, b.data(), b.size());
        if (fsync(fd) < 0)
            throw Error(errno, "fsync failed");
    } catch (...) {
        close(fd);
        throw;
    }
    close(fd);
}
} // namespace oslab
