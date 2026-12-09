#pragma once
#include "common.h"
#include <memory>
namespace oslab {
constexpr uint32_t BLOCK_SIZE = 4096;
constexpr uint32_t INODE_COUNT = 2048;
constexpr uint32_t INODE_START = 3;
constexpr uint32_t JOURNAL_START = 67;
constexpr uint32_t JOURNAL_BLOCKS = 132;
constexpr uint32_t DATA_START = JOURNAL_START + JOURNAL_BLOCKS;
constexpr uint32_t METADATA_RESERVE = 16;
struct DiskInode {
    uint32_t type = 0, links = 0;
    uint64_t size = 0, created = 0, modified = 0;
    uint32_t direct[10] = {}, single = 0, doubly = 0;
    uint8_t reserved[48] = {};
};
static_assert(sizeof(DiskInode) == 128, "on-disk inode ABI");
struct CacheStats {
    uint64_t hits = 0, misses = 0, reads = 0, writes = 0;
    size_t capacity = 0;
    size_t resident = 0, dirty = 0, free_cached = 0;
};
struct FsStats {
    uint32_t total_blocks = 0, free_blocks = 0, used_inodes = 0;
    CacheStats cache;
    uint64_t transactions = 0, journal_records = 0, sync_calls = 0;
    uint32_t last_journal_records = 0, reserve_blocks = METADATA_RESERVE;
    bool needs_remount = false;
};
struct FsUsage {
    uint32_t blocks = 0, inodes = 0;
};
struct FsCheck {
    bool ok = false;
    uint32_t missing = 0, duplicate = 0, orphan = 0, bad_links = 0;
    std::string json() const;
};
class FileSystem {
    struct Impl;
    std::unique_ptr<Impl> p;

  public:
    FileSystem(const std::string &image, uint32_t megabytes = 64, size_t cache_blocks = 0);
    ~FileSystem();
    FileSystem(const FileSystem &) = delete;
    FileSystem &operator=(const FileSystem &) = delete;
    void mkdirs(const std::string &path);
    void put(const std::string &path, const Bytes &data);
    void put_metadata(const std::string &path, const Bytes &data);
    void put_many(const std::vector<std::pair<std::string, Bytes>> &files);
    FsUsage usage(const std::string &path);
    static uint64_t storage_blocks(uint64_t bytes);
    Bytes read(const std::string &path);
    bool exists(const std::string &path);
    std::vector<std::string> list(const std::string &path);
    void remove(const std::string &path);
    void remove_tree(const std::string &path);
    void sync();
    void cache_capacity(size_t blocks);
    void cache_reset_stats();
    FsStats stats();
    FsCheck check();
    std::string xray();
    void backup(const std::string &target);
    void restore(const std::string &backup);
};
} // namespace oslab
