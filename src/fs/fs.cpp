#include "fs.h"
#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <list>
#include <map>
#include <mutex>
#include <set>
#include <sstream>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>
#include <unordered_map>
namespace oslab {
namespace {
using Block = std::array<uint8_t, BLOCK_SIZE>;
constexpr uint32_t FS_MAGIC = 0x4f534653, J_MAGIC_V1 = 0x4a4e4c31, J_MAGIC = 0x4a4e4c32,
                   B_MAGIC = 0x42414b31;
constexpr uint32_t JOURNAL_CAPACITY = (JOURNAL_BLOCKS - 1) * BLOCK_SIZE / (BLOCK_SIZE + 4);
void crash_at(const char *point) {
    const char *requested = std::getenv("OSLAB_CRASH_AT");
    if (requested && std::strcmp(requested, point) == 0)
        _exit(90);
}
struct Super {
    uint32_t magic = FS_MAGIC, version = 2, block_size = BLOCK_SIZE, total = 0, free = 0;
    uint32_t inodes = INODE_COUNT, root = 0, data_start = DATA_START;
    uint64_t generation = 0;
};
struct Entry {
    uint32_t inode = 0, type = 0;
    char name[56] = {};
};
static_assert(sizeof(Entry) == 64, "directory entry ABI");
struct Journal {
    uint32_t magic = 0, count = 0, crc = 0, header_crc = 0;
};
struct Backup {
    uint32_t magic = B_MAGIC, version = 1;
    uint64_t size = 0;
    uint32_t crc = 0, header_crc = 0;
};
struct FormatIntent {
    uint32_t magic = 0x4d4b4653, version = 1, total = 0, crc = 0;
};
void io_at(int fd, void *buf, size_t len, uint64_t offset, bool writing) {
    auto *p = static_cast<uint8_t *>(buf);
    while (len) {
        ssize_t n = writing ? pwrite(fd, p, len, off_t(offset)) : pread(fd, p, len, off_t(offset));
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            throw Error(n == 0 ? EIO : errno, "disk I/O failed");
        p += n;
        len -= size_t(n);
        offset += n;
    }
}
void durable(int fd) {
    if (fdatasync(fd) < 0)
        throw Error(errno, "disk sync failed");
}
bool bit(const Block &b, uint32_t i) { return b[i / 8] & (1u << (i % 8)); }
void bitset(Block &b, uint32_t i, bool used) {
    if (used)
        b[i / 8] |= uint8_t(1u << (i % 8));
    else
        b[i / 8] &= uint8_t(~(1u << (i % 8)));
}
std::vector<std::string> components(const std::string &path) {
    if (path.empty() || path[0] != '/' || path.size() > 1024)
        throw Error(EINVAL, "absolute path required");
    std::vector<std::string> out;
    std::istringstream s(path);
    std::string part;
    while (std::getline(s, part, '/'))
        if (!part.empty()) {
            if (part == "." || part == ".." || part.size() > 55 || out.size() >= 16)
                throw Error(EINVAL, "invalid path component");
            for (unsigned char c : part) {
                if (c < 32 || c == 127)
                    throw Error(EINVAL, "invalid filename");
            }
            out.push_back(part);
        }
    return out;
}
std::string join(const std::vector<std::string> &c, size_t n) {
    std::string s;
    for (size_t i = 0; i < n; ++i)
        s += "/" + c[i];
    return s.empty() ? "/" : s;
}
void sync_parent(const std::string &path) {
    auto n = path.find_last_of('/');
    std::string dir = n == std::string::npos ? "." : n == 0 ? "/" : path.substr(0, n);
    int fd = open(dir.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0)
        throw Error(errno, "open parent directory failed");
    int r = fsync(fd), e = errno;
    close(fd);
    if (r < 0)
        throw Error(e, "sync parent directory failed");
}
} // namespace
struct FileSystem::Impl {
    int fd = -1;
    std::string path;
    Super sb;
    Block blocks{}, ibits{};
    std::vector<DiskInode> nodes;
    std::recursive_mutex mutex;
    bool poisoned = false;
    void require_healthy() const {
        if (poisoned)
            throw Error(EIO, "filesystem requires remount after I/O failure");
    }
    std::array<Block, 67> home_metadata{};
    std::set<uint32_t> dirty_metadata;
    // Own the final in-place page images until commit, independently of LRU eviction.
    std::map<uint32_t, Block> pending;
    std::set<uint32_t> retired;
    uint64_t transactions = 0, journal_records = 0, sync_calls = 0;
    uint32_t last_journal_records = 0;
    std::string test_fail_path;
    uint64_t test_fail_after = 0, test_fail_occurrence = 1, test_fail_matches = 0;
    bool test_failure_consumed = false;
    void barrier() {
        durable(fd);
        ++sync_calls;
    }
    struct Cached {
        Block data{};
        bool dirty = false;
        std::list<uint32_t>::iterator position;
    };
    std::unordered_map<uint32_t, Cached> cache;
    std::list<uint32_t> lru;
    CacheStats metrics;
    Impl(const std::string &name, uint32_t mb, size_t capacity) : path(name), nodes(INODE_COUNT) {
        metrics.capacity = capacity;
        if (const char *v = std::getenv("OSLAB_TEST_ALLOC_FAIL_PATH")) {
            test_fail_path = v;
            if (const char *n = std::getenv("OSLAB_TEST_ALLOC_FAIL_AFTER"))
                test_fail_after = std::stoull(n);
            if (const char *n = std::getenv("OSLAB_TEST_ALLOC_FAIL_OCCURRENCE"))
                test_fail_occurrence = std::stoull(n);
        }
        if (mb < 2 || mb > 128)
            throw Error(EINVAL, "disk size must be 2..128 MiB");
        fd = open(name.c_str(), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
        if (fd < 0)
            throw Error(errno, "cannot open disk image");
        try {
            if (flock(fd, LOCK_EX | LOCK_NB) < 0)
                throw Error(EBUSY, "disk image already in use");
            struct stat st{};
            if (fstat(fd, &st) < 0)
                throw Error(errno, "stat disk failed");
            FormatIntent intent;
            if (st.st_size >= BLOCK_SIZE) {
                auto first = raw(0);
                std::memcpy(&intent, first.data(), sizeof(intent));
            }
            bool formatting = intent.magic == 0x4d4b4653 && intent.version == 1 &&
                              intent.total >= 512 && intent.total <= 32768 &&
                              intent.crc == crc32(&intent, 12);
            if (st.st_size == 0 || formatting) {
                if (!formatting) {
                    intent = FormatIntent{};
                    intent.total = mb * 256;
                    intent.crc = crc32(&intent, 12);
                    Block marker{};
                    std::memcpy(marker.data(), &intent, sizeof(intent));
                    rawput(0, marker);
                    durable(fd);
                    sync_parent(path);
                }
                crash_at("format_intent");
                sb.total = intent.total;
                if (ftruncate(fd, off_t(sb.total) * BLOCK_SIZE) < 0)
                    throw Error(errno, "format disk failed");
                rawput(JOURNAL_START, Block{});
                durable(fd);
                crash_at("format_sized");
                for (uint32_t i = 0; i < DATA_START; ++i)
                    bitset(blocks, i, true);
                nodes[0].type = 2;
                nodes[0].links = 1;
                bitset(ibits, 0, true);
                dirty_metadata = {0, 1, 2, INODE_START};
                commit();
            } else {
                replay();
                load();
            }
        } catch (...) {
            close(fd);
            fd = -1;
            throw;
        }
    }
    ~Impl() {
        if (fd >= 0) {
            if (!poisoned) {
                try {
                    flush();
                    durable(fd);
                } catch (...) {
                }
            }
            close(fd);
        }
    }
    Block raw(uint32_t id) {
        Block b{};
        io_at(fd, b.data(), b.size(), uint64_t(id) * BLOCK_SIZE, false);
        return b;
    }
    void rawput(uint32_t id, const Block &b) {
        io_at(fd, const_cast<uint8_t *>(b.data()), b.size(), uint64_t(id) * BLOCK_SIZE, true);
        ++metrics.writes;
    }
    void flush() {
        for (auto &kv : cache)
            if (kv.second.dirty) {
                rawput(kv.first, kv.second.data);
                kv.second.dirty = false;
            }
    }
    void invalidate() {
        cache.clear();
        lru.clear();
    }
    void evict() {
        if (lru.empty())
            return;
        uint32_t id = lru.back();
        auto it = cache.find(id);
        if (it->second.dirty)
            rawput(id, it->second.data);
        cache.erase(it);
        lru.pop_back();
    }
    Block get(uint32_t id) {
        if (id < DATA_START || id >= sb.total)
            throw Error(EIO, "invalid data block pointer");
        auto it = cache.find(id);
        if (it != cache.end()) {
            ++metrics.hits;
            lru.splice(lru.begin(), lru, it->second.position);
            return it->second.data;
        }
        ++metrics.misses;
        ++metrics.reads;
        Block b = raw(id);
        if (metrics.capacity) {
            if (cache.size() >= metrics.capacity)
                evict();
            lru.push_front(id);
            cache.emplace(id, Cached{b, false, lru.begin()});
        }
        return b;
    }
    void putblock(uint32_t id, const Block &b) {
        if (!metrics.capacity) {
            rawput(id, b);
            return;
        }
        auto it = cache.find(id);
        if (it != cache.end()) {
            it->second.data = b;
            it->second.dirty = true;
            lru.splice(lru.begin(), lru, it->second.position);
        } else {
            if (cache.size() >= metrics.capacity)
                evict();
            lru.push_front(id);
            cache.emplace(id, Cached{b, true, lru.begin()});
        }
    }
    void load() {
        for (uint32_t i = 0; i < home_metadata.size(); ++i)
            home_metadata[i] = raw(i);
        auto b = home_metadata[0];
        std::memcpy(&sb, b.data(), sizeof(sb));
        struct stat st{};
        if (fstat(fd, &st) < 0)
            throw Error(errno, "stat disk failed");
        if (sb.magic != FS_MAGIC || sb.version != 2 || sb.block_size != BLOCK_SIZE ||
            sb.inodes != INODE_COUNT || sb.data_start != DATA_START || sb.total <= DATA_START ||
            sb.total > 32768 || st.st_size != off_t(sb.total) * BLOCK_SIZE)
            throw Error(EINVAL, "invalid disk superblock");
        blocks = home_metadata[1];
        ibits = home_metadata[2];
        for (uint32_t i = 0; i < 64; ++i) {
            auto v = home_metadata[INODE_START + i];
            std::memcpy(&nodes[i * 32], v.data(), BLOCK_SIZE);
        }
    }
    void replay() {
        auto b = raw(JOURNAL_START);
        Journal j;
        std::memcpy(&j, b.data(), sizeof(j));
        if (j.magic == 0)
            return;
        if ((j.magic != J_MAGIC && j.magic != J_MAGIC_V1) || !j.count ||
            j.count > JOURNAL_CAPACITY || (j.magic == J_MAGIC_V1 && j.count != 67) ||
            j.header_crc != crc32(&j, 12))
            throw Error(EIO, "invalid committed journal header");
        Bytes records(size_t(j.count) * (BLOCK_SIZE + 4));
        io_at(fd, records.data(), records.size(), uint64_t(JOURNAL_START + 1) * BLOCK_SIZE, false);
        if (crc32(records.data(), records.size()) != j.crc)
            throw Error(EIO, "journal checksum mismatch");
        struct stat st{};
        if (fstat(fd, &st) < 0)
            throw Error(errno, "stat journal disk failed");
        std::set<uint32_t> targets;
        for (uint32_t i = 0; i < j.count; ++i) {
            uint32_t id;
            size_t o = size_t(i) * (BLOCK_SIZE + 4);
            std::memcpy(&id, &records[o], 4);
            if ((j.magic == J_MAGIC_V1 && id != i) ||
                uint64_t(id) * BLOCK_SIZE >= uint64_t(st.st_size) ||
                (id >= JOURNAL_START && id < DATA_START) || !targets.insert(id).second)
                throw Error(EIO, "journal target mismatch");
        }
        for (uint32_t i = 0; i < j.count; ++i) {
            uint32_t id;
            size_t o = size_t(i) * (BLOCK_SIZE + 4);
            std::memcpy(&id, &records[o], 4);
            Block v;
            std::memcpy(v.data(), &records[o + 4], BLOCK_SIZE);
            rawput(id, v);
        }
        durable(fd);
        rawput(JOURNAL_START, Block{});
        durable(fd);
    }
    void commit() {
        require_healthy();
        sb.free = 0;
        for (uint32_t i = DATA_START; i < sb.total; ++i)
            if (!bit(blocks, i))
                ++sb.free;
        ++sb.generation;
        dirty_metadata.insert(0);
        std::map<uint32_t, Block> changed = pending;
        // Like xv6 log absorption: serialize each marked physical page once, at its final value.
        for (uint32_t i : dirty_metadata) {
            Block b{};
            if (i == 0)
                std::memcpy(b.data(), &sb, sizeof(sb));
            else if (i == 1)
                b = blocks;
            else if (i == 2)
                b = ibits;
            else
                std::memcpy(b.data(), &nodes[(i - INODE_START) * 32], BLOCK_SIZE);
            if (b != home_metadata[i])
                changed[i] = b;
        }
        if (changed.size() > JOURNAL_CAPACITY)
            throw Error(E2BIG, "transaction exceeds journal capacity");
        Bytes records(changed.size() * (BLOCK_SIZE + 4));
        size_t pos = 0;
        for (const auto &entry : changed) {
            std::memcpy(records.data() + pos, &entry.first, 4);
            std::memcpy(records.data() + pos + 4, entry.second.data(), BLOCK_SIZE);
            pos += BLOCK_SIZE + 4;
        }
        try {
            crash_at("before_data_flush");
            flush();
            barrier(); // New COW data precedes any committed metadata references.
            crash_at("after_data_flush");
            io_at(fd, records.data(), records.size(), uint64_t(JOURNAL_START + 1) * BLOCK_SIZE,
                  true);
            barrier();
            crash_at("journal_records");
            Journal j{J_MAGIC, uint32_t(changed.size()), crc32(records.data(), records.size()), 0};
            j.header_crc = crc32(&j, 12);
            Block header{};
            std::memcpy(header.data(), &j, sizeof(j));
            rawput(JOURNAL_START, header);
            barrier();
            crash_at("journal_committed");
            size_t applied = 0;
            for (const auto &entry : changed) {
                rawput(entry.first, entry.second);
                ++applied;
                if (applied == 1)
                    crash_at("home_first");
                if (applied == (changed.size() + 1) / 2)
                    crash_at("home_half");
            }
            barrier();
            crash_at("home_applied");
            rawput(JOURNAL_START, Block{});
            barrier();
            crash_at("journal_cleared");
            for (const auto &entry : changed) {
                if (entry.first < home_metadata.size())
                    home_metadata[entry.first] = entry.second;
                else
                    forget(entry.first);
            }
            ++transactions;
            last_journal_records = changed.size();
            journal_records += changed.size();
            dirty_metadata.clear();
            pending.clear();
            retired.clear();
        } catch (...) {
            poisoned = true;
            throw;
        }
    }
    template <class F> void transaction(F action) {
        require_healthy();
        auto old_sb = sb;
        auto old_blocks = blocks;
        auto old_ibits = ibits;
        auto old_nodes = nodes;
        try {
            action();
            commit();
        } catch (...) {
            if (!poisoned) {
                sb = old_sb;
                blocks = old_blocks;
                ibits = old_ibits;
                nodes = std::move(old_nodes);
                dirty_metadata.clear();
                pending.clear();
                retired.clear();
                // Failed COW allocations have no committed owner after bitmap rollback.
                for (auto it = cache.begin(); it != cache.end();) {
                    if (!bit(blocks, it->first)) {
                        lru.erase(it->second.position);
                        it = cache.erase(it);
                    } else
                        ++it;
                }
            }
            throw;
        }
    }
    uint32_t allocate(bool use_reserve = false) {
        if (sb.free <= retired.size() + (use_reserve ? 0 : METADATA_RESERVE))
            throw Error(ENOSPC, "custom filesystem is full");
        for (uint32_t i = DATA_START; i < sb.total; ++i)
            if (!bit(blocks, i) && !retired.count(i)) {
                bitset(blocks, i, true);
                dirty_metadata.insert(1);
                --sb.free;
                return i;
            }
        throw Error(ENOSPC, "custom filesystem is full");
    }
    uint32_t inode_alloc() {
        for (uint32_t i = 1; i < INODE_COUNT; ++i)
            if (!bit(ibits, i)) {
                bitset(ibits, i, true);
                dirty_metadata.insert(2);
                return i;
            }
        throw Error(ENOSPC, "no free inodes");
    }
    std::vector<uint32_t> data_ids(const DiskInode &n, std::vector<uint32_t> *indexes = nullptr) {
        uint64_t count = (n.size + BLOCK_SIZE - 1) / BLOCK_SIZE;
        if (count > sb.total)
            throw Error(EIO, "invalid inode length");
        std::vector<uint32_t> ids;
        auto add = [&](uint32_t id) {
            if (id < DATA_START || id >= sb.total)
                throw Error(EIO, "invalid inode pointer");
            ids.push_back(id);
        };
        for (uint32_t i = 0; i < std::min<uint64_t>(count, 10); ++i)
            add(n.direct[i]);
        auto indirect = [&](uint32_t id, uint64_t wanted) {
            if (indexes)
                indexes->push_back(id);
            Block v = get(id);
            for (uint64_t k = 0; k < wanted; ++k) {
                uint32_t a;
                std::memcpy(&a, &v[k * 4], 4);
                add(a);
            }
        };
        if (count > 10)
            indirect(n.single, std::min<uint64_t>(count - 10, 1024));
        if (count > 1034) {
            if (indexes)
                indexes->push_back(n.doubly);
            Block v = get(n.doubly);
            uint64_t left = count - 1034;
            for (uint32_t i = 0; left; ++i) {
                uint32_t id;
                std::memcpy(&id, &v[i * 4], 4);
                uint64_t take = std::min<uint64_t>(left, 1024);
                indirect(id, take);
                left -= take;
            }
        }
        return ids;
    }
    void forget(uint32_t id) {
        auto it = cache.find(id);
        if (it != cache.end()) {
            lru.erase(it->second.position);
            cache.erase(it);
        }
    }
    void free_block(uint32_t id) {
        if (id < DATA_START || id >= sb.total || !bit(blocks, id))
            throw Error(EIO, "invalid block release");
        bitset(blocks, id, false);
        dirty_metadata.insert(1);
        ++sb.free;
        retired.insert(id);
        forget(id);
    }
    void release(const DiskInode &n) {
        std::vector<uint32_t> ix;
        auto ids = data_ids(n, &ix);
        ids.insert(ids.end(), ix.begin(), ix.end());
        for (auto id : ids)
            free_block(id);
    }
    DiskInode content(const Bytes &data, uint32_t type, bool use_reserve = false,
                      int64_t fail_after = -1) {
        if (data.size() > uint64_t(sb.total - DATA_START) * BLOCK_SIZE)
            throw Error(ENOSPC, "file larger than disk");
        DiskInode n;
        n.type = type;
        n.links = 1;
        n.size = data.size();
        n.created = n.modified = now_ms();
        std::vector<uint32_t> ids;
        uint64_t allocated = 0;
        auto next_block = [&]() {
            if (fail_after >= 0 && allocated >= uint64_t(fail_after)) {
                test_failure_consumed = true;
                throw Error(ENOSPC, "injected allocation exhaustion");
            }
            ++allocated;
            return allocate(use_reserve);
        };
        for (size_t o = 0; o < data.size(); o += BLOCK_SIZE) {
            uint32_t id = next_block();
            Block b{};
            std::memcpy(b.data(), data.data() + o, std::min<size_t>(BLOCK_SIZE, data.size() - o));
            putblock(id, b);
            ids.push_back(id);
        }
        for (size_t i = 0; i < std::min<size_t>(ids.size(), 10); ++i)
            n.direct[i] = ids[i];
        auto index = [&](size_t start, size_t count) {
            uint32_t id = next_block();
            Block b{};
            std::memcpy(b.data(), ids.data() + start, count * 4);
            putblock(id, b);
            return id;
        };
        if (ids.size() > 10)
            n.single = index(10, std::min<size_t>(1024, ids.size() - 10));
        if (ids.size() > 1034) {
            Block b{};
            size_t slot = 0;
            for (size_t o = 1034; o < ids.size(); o += 1024) {
                uint32_t id = index(o, std::min<size_t>(1024, ids.size() - o));
                std::memcpy(&b[slot++ * 4], &id, 4);
            }
            n.doubly = next_block();
            putblock(n.doubly, b);
        }
        return n;
    }
    Bytes read_inode(uint32_t id) {
        const auto &n = nodes.at(id);
        auto ids = data_ids(n);
        Bytes out(size_t(n.size));
        size_t o = 0;
        for (auto b : ids) {
            Block v = get(b);
            size_t take = std::min<size_t>(BLOCK_SIZE, out.size() - o);
            std::memcpy(out.data() + o, v.data(), take);
            o += take;
        }
        return out;
    }
    std::vector<Entry> directory(uint32_t id) {
        if (nodes.at(id).type != 2)
            throw Error(ENOTDIR, "not a directory");
        Bytes b = read_inode(id);
        if (b.size() % sizeof(Entry))
            throw Error(EIO, "corrupt directory");
        std::vector<Entry> e(b.size() / sizeof(Entry));
        if (!b.empty())
            std::memcpy(e.data(), b.data(), b.size());
        for (auto &v : e)
            if (v.inode >= INODE_COUNT || !std::memchr(v.name, 0, sizeof(v.name)))
                throw Error(EIO, "invalid directory entry");
        return e;
    }
    uint32_t resolve(const std::vector<std::string> &parts, size_t n) {
        uint32_t id = 0;
        for (size_t k = 0; k < n; ++k) {
            auto es = directory(id);
            auto it = std::find_if(es.begin(), es.end(),
                                   [&](const Entry &e) { return parts[k] == e.name; });
            if (it == es.end())
                throw Error(ENOENT, "path not found");
            id = it->inode;
        }
        return id;
    }
    void write_inode(uint32_t id, const DiskInode &inode) {
        nodes[id] = inode;
        dirty_metadata.insert(INODE_START + id / (BLOCK_SIZE / sizeof(DiskInode)));
    }
    void log_write(uint32_t id, const Block &data) {
        // The cache still holds the committed image; staged pages must not reach home early.
        if (get(id) != data)
            pending[id] = data;
        else
            pending.erase(id);
    }
    void save_dir(uint32_t id, const std::vector<Entry> &entries) {
        Bytes b(entries.size() * sizeof(Entry));
        if (!b.empty())
            std::memcpy(b.data(), entries.data(), b.size());
        auto old = nodes[id];
        auto replacement = content(b, 2);
        release(old);
        write_inode(id, replacement);
    }
    void shrink_dir(uint32_t id, const std::vector<Entry> &entries) {
        auto old = nodes[id];
        auto ids = data_ids(old);
        Bytes bytes(entries.size() * sizeof(Entry));
        if (!bytes.empty())
            std::memcpy(bytes.data(), entries.data(), bytes.size());
        size_t keep = (bytes.size() + BLOCK_SIZE - 1) / BLOCK_SIZE;
        if (bytes.size() > old.size || keep > 1034 || old.doubly)
            throw Error(EIO, "invalid directory shrink");
        DiskInode replacement = old;
        replacement.size = bytes.size();
        replacement.modified = now_ms();
        std::fill(std::begin(replacement.direct), std::end(replacement.direct), 0);
        for (size_t k = 0; k < keep; ++k) {
            Block data{};
            std::memcpy(data.data(), bytes.data() + k * BLOCK_SIZE,
                        std::min<size_t>(BLOCK_SIZE, bytes.size() - k * BLOCK_SIZE));
            log_write(ids[k], data);
            if (k < 10)
                replacement.direct[k] = ids[k];
        }
        if (keep > 10) {
            Block pointers{};
            std::memcpy(pointers.data(), ids.data() + 10, (keep - 10) * 4);
            log_write(old.single, pointers);
        } else {
            replacement.single = 0;
            if (old.single)
                free_block(old.single);
        }
        for (size_t k = keep; k < ids.size(); ++k)
            free_block(ids[k]);
        write_inode(id, replacement);
    }
    void create_impl(const std::string &path, const Bytes &bytes, uint32_t type,
                     bool metadata = false) {
        int64_t injected_after = -1;
        if (!test_fail_path.empty() && path == test_fail_path) {
            ++test_fail_matches;
            if (!test_failure_consumed && test_fail_matches == test_fail_occurrence)
                injected_after = int64_t(test_fail_after);
        }
        auto parts = components(path);
        if (parts.empty())
            throw Error(EINVAL, "cannot replace root");
        uint32_t parent = resolve(parts, parts.size() - 1);
        auto entries = directory(parent);
        auto it = std::find_if(entries.begin(), entries.end(),
                               [&](const Entry &e) { return parts.back() == e.name; });
        if (it != entries.end()) {
            uint32_t id = it->inode;
            if (nodes[id].type != 1 || type != 1)
                throw Error(EISDIR, "path already exists");
            auto old = nodes[id];
            auto replacement =
                content(bytes, 1, metadata && bytes.size() <= old.size, injected_after);
            release(old);
            write_inode(id, replacement);
        } else {
            uint32_t id = inode_alloc();
            write_inode(id, content(bytes, type, false, injected_after));
            Entry e;
            e.inode = id;
            e.type = type;
            std::memcpy(e.name, parts.back().data(), parts.back().size());
            entries.push_back(e);
            save_dir(parent, entries);
        }
    }
    void create(const std::string &path, const Bytes &bytes, uint32_t type, bool metadata = false) {
        transaction([&] { create_impl(path, bytes, type, metadata); });
    }
    FsCheck check() {
        FsCheck result;
        std::vector<uint32_t> references(sb.total), links(INODE_COUNT);
        for (uint32_t i = 0; i < DATA_START; ++i)
            references[i] = 1;
        links[0] = 1;
        std::set<uint32_t> visited;
        try {
            for (uint32_t i = 0; i < INODE_COUNT; ++i)
                if (bit(ibits, i)) {
                    if (nodes[i].type != 1 && nodes[i].type != 2) {
                        ++result.bad_links;
                        continue;
                    }
                    std::vector<uint32_t> ix;
                    auto ids = data_ids(nodes[i], &ix);
                    ids.insert(ids.end(), ix.begin(), ix.end());
                    for (auto id : ids) {
                        if (id >= sb.total || id < DATA_START)
                            ++result.missing;
                        else
                            ++references[id];
                    }
                }
            std::vector<uint32_t> pending{0};
            while (!pending.empty()) {
                uint32_t id = pending.back();
                pending.pop_back();
                if (!visited.insert(id).second) {
                    ++result.bad_links;
                    continue;
                }
                if (nodes[id].type == 2)
                    for (auto e : directory(id)) {
                        ++links[e.inode];
                        if (!bit(ibits, e.inode) || e.type != nodes[e.inode].type)
                            ++result.bad_links;
                        else
                            pending.push_back(e.inode);
                    }
            }
        } catch (const Error &) {
            ++result.missing;
        }
        uint32_t actual_free = 0;
        for (uint32_t i = 0; i < sb.total; ++i) {
            if (references[i] > 1)
                result.duplicate += references[i] - 1;
            if (references[i] && !bit(blocks, i))
                ++result.missing;
            if (!references[i] && bit(blocks, i))
                ++result.orphan;
            if (!bit(blocks, i))
                ++actual_free;
        }
        if (actual_free != sb.free)
            ++result.missing;
        for (uint32_t i = 0; i < INODE_COUNT; ++i)
            if (bit(ibits, i)) {
                if (!visited.count(i))
                    ++result.orphan;
                if (links[i] != nodes[i].links)
                    ++result.bad_links;
            } else if (nodes[i].type)
                ++result.bad_links;
        result.ok = !result.missing && !result.duplicate && !result.orphan && !result.bad_links;
        return result;
    }
};
std::string FsCheck::json() const {
    return "{\"ok\":" + std::string(ok ? "true" : "false") +
           ",\"missing\":" + std::to_string(missing) +
           ",\"duplicate\":" + std::to_string(duplicate) + ",\"orphan\":" + std::to_string(orphan) +
           ",\"bad_links\":" + std::to_string(bad_links) + "}";
}
FileSystem::FileSystem(const std::string &name, uint32_t mb, size_t cap)
    : p(std::make_unique<Impl>(name, mb, cap)) {
    if (!p->check().ok)
        throw Error(EIO, "filesystem consistency check failed on mount");
}
FileSystem::~FileSystem() = default;
void FileSystem::mkdirs(const std::string &path) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    auto c = components(path);
    for (size_t i = 1; i <= c.size(); ++i) {
        try {
            uint32_t id = p->resolve(c, i);
            if (p->nodes[id].type != 2)
                throw Error(ENOTDIR, "path component is a file");
        } catch (const Error &e) {
            if (e.code != ENOENT)
                throw;
            p->create(join(c, i), {}, 2);
        }
    }
}
void FileSystem::put(const std::string &path, const Bytes &data) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->create(path, data, 1);
}
void FileSystem::put_metadata(const std::string &path, const Bytes &data) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->create(path, data, 1, true);
}
void FileSystem::put_many(const std::vector<std::pair<std::string, Bytes>> &files) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->transaction([&] {
        for (const auto &file : files)
            p->create_impl(file.first, file.second, 1);
    });
}
uint64_t FileSystem::storage_blocks(uint64_t bytes) {
    uint64_t data = (bytes + BLOCK_SIZE - 1) / BLOCK_SIZE, indexes = 0;
    if (data > 10)
        ++indexes;
    if (data > 1034)
        indexes += 1 + (data - 1034 + 1023) / 1024;
    return data + indexes;
}
FsUsage FileSystem::usage(const std::string &path) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    auto parts = components(path);
    std::vector<uint32_t> todo{p->resolve(parts, parts.size())};
    std::set<uint32_t> seen;
    FsUsage result;
    while (!todo.empty()) {
        auto id = todo.back();
        todo.pop_back();
        if (!seen.insert(id).second)
            throw Error(EIO, "cycle in usage tree");
        ++result.inodes;
        std::vector<uint32_t> indexes;
        auto data = p->data_ids(p->nodes[id], &indexes);
        result.blocks += data.size() + indexes.size();
        if (p->nodes[id].type == 2)
            for (const auto &entry : p->directory(id))
                todo.push_back(entry.inode);
    }
    return result;
}
Bytes FileSystem::read(const std::string &path) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    auto c = components(path);
    uint32_t id = p->resolve(c, c.size());
    if (p->nodes[id].type != 1)
        throw Error(EISDIR, "cannot read directory");
    return p->read_inode(id);
}
bool FileSystem::exists(const std::string &path) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    try {
        auto c = components(path);
        p->resolve(c, c.size());
        return true;
    } catch (const Error &e) {
        if (e.code == ENOENT)
            return false;
        throw;
    }
}
std::vector<std::string> FileSystem::list(const std::string &path) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    auto c = components(path);
    std::vector<std::string> out;
    for (auto e : p->directory(p->resolve(c, c.size())))
        out.emplace_back(e.name);
    return out;
}
void FileSystem::remove(const std::string &path) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    auto c = components(path);
    if (c.empty())
        throw Error(EINVAL, "cannot remove root");
    uint32_t parent = p->resolve(c, c.size() - 1);
    auto es = p->directory(parent);
    auto it =
        std::find_if(es.begin(), es.end(), [&](const Entry &e) { return c.back() == e.name; });
    if (it == es.end())
        throw Error(ENOENT, "file not found");
    uint32_t id = it->inode;
    if (p->nodes[id].type == 2 && !p->directory(id).empty())
        throw Error(ENOTEMPTY, "directory not empty");
    p->transaction([&] {
        es.erase(it);
        p->shrink_dir(parent, es);
        p->release(p->nodes[id]);
        p->write_inode(id, DiskInode{});
        bitset(p->ibits, id, false);
        p->dirty_metadata.insert(2);
    });
}
void FileSystem::sync() {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    p->flush();
    durable(p->fd);
}
void FileSystem::remove_tree(const std::string &path) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    auto c = components(path);
    if (c.empty())
        throw Error(EINVAL, "cannot remove root");
    uint32_t parent = p->resolve(c, c.size() - 1);
    auto entries = p->directory(parent);
    auto entry = std::find_if(entries.begin(), entries.end(),
                              [&](const Entry &e) { return c.back() == e.name; });
    if (entry == entries.end())
        throw Error(ENOENT, "file not found");
    std::vector<uint32_t> pending{entry->inode}, ids;
    while (!pending.empty()) {
        uint32_t id = pending.back();
        pending.pop_back();
        ids.push_back(id);
        if (p->nodes[id].type == 2)
            for (const auto &child : p->directory(id))
                pending.push_back(child.inode);
    }
    p->transaction([&] {
        entries.erase(entry);
        p->shrink_dir(parent, entries);
        for (auto id : ids) {
            p->release(p->nodes[id]);
            p->write_inode(id, DiskInode{});
            bitset(p->ibits, id, false);
        }
        p->dirty_metadata.insert(2);
    });
}
void FileSystem::cache_capacity(size_t cap) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    p->flush();
    p->invalidate();
    p->metrics.capacity = cap;
}
void FileSystem::cache_reset_stats() {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    auto cap = p->metrics.capacity;
    p->metrics = CacheStats{};
    p->metrics.capacity = cap;
}
FsStats FileSystem::stats() {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    FsStats s;
    s.total_blocks = p->sb.total;
    s.free_blocks = p->sb.free;
    for (uint32_t i = 0; i < INODE_COUNT; ++i)
        if (bit(p->ibits, i))
            ++s.used_inodes;
    s.cache = p->metrics;
    s.cache.resident = p->cache.size();
    for (const auto &entry : p->cache) {
        if (entry.second.dirty)
            ++s.cache.dirty;
        if (!bit(p->blocks, entry.first))
            ++s.cache.free_cached;
    }
    s.transactions = p->transactions;
    s.journal_records = p->journal_records;
    s.sync_calls = p->sync_calls;
    s.last_journal_records = p->last_journal_records;
    s.needs_remount = p->poisoned;
    return s;
}
FsCheck FileSystem::check() {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    return p->check();
}
std::string FileSystem::xray() {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    std::ostringstream out;
    out << "{\"block_size\":4096,\"data_start\":" << DATA_START << ",\"blocks\":[";
    std::map<uint32_t, uint32_t> owner;
    for (uint32_t i = 0; i < INODE_COUNT; ++i)
        if (bit(p->ibits, i)) {
            std::vector<uint32_t> ix;
            auto ids = p->data_ids(p->nodes[i], &ix);
            ids.insert(ids.end(), ix.begin(), ix.end());
            for (auto id : ids)
                owner[id] = i;
        }
    for (uint32_t i = 0; i < p->sb.total; ++i) {
        if (i)
            out << ',';
        int type = i == 0              ? 1
                   : i < 3             ? 2
                   : i < 67            ? 3
                   : i < DATA_START    ? 4
                   : bit(p->blocks, i) ? 5
                                       : 0;
        auto cache = p->cache.find(i);
        out << '[' << type << ',' << (owner.count(i) ? int(owner[i]) : -1) << ','
            << (cache != p->cache.end() ? 1 : 0) << ','
            << (cache != p->cache.end() && cache->second.dirty ? 1 : 0) << ']';
    }
    out << "],\"files\":[";
    bool first = true;
    std::vector<std::pair<uint32_t, std::string>> pending{{0, "/"}};
    while (!pending.empty()) {
        auto item = pending.back();
        pending.pop_back();
        auto id = item.first;
        if (!first)
            out << ',';
        first = false;
        out << "{\"path\":" << json_quote(item.second) << ",\"inode\":" << id
            << ",\"size\":" << p->nodes[id].size << ",\"direct\":[";
        for (int k = 0; k < 10; ++k) {
            if (k)
                out << ',';
            out << p->nodes[id].direct[k];
        }
        out << "],\"single\":" << p->nodes[id].single << ",\"double\":" << p->nodes[id].doubly
            << '}';
        if (p->nodes[id].type == 2)
            for (auto e : p->directory(id))
                pending.emplace_back(e.inode,
                                     item.second + (item.second == "/" ? "" : "/") + e.name);
    }
    return out.str() + "]}";
}
void FileSystem::backup(const std::string &target) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    if (target == p->path)
        throw Error(EINVAL, "backup cannot overwrite disk");
    sync();
    Bytes data(size_t(p->sb.total) * BLOCK_SIZE);
    io_at(p->fd, data.data(), data.size(), 0, false);
    Backup h{};
    h.size = data.size();
    h.crc = crc32(data.data(), data.size());
    h.header_crc = crc32(&h, 20);
    Bytes all(sizeof(h) + data.size());
    std::memcpy(all.data(), &h, sizeof(h));
    std::memcpy(all.data() + sizeof(h), data.data(), data.size());
    std::string tmp = target + ".part";
    host_write(tmp, all);
    if (rename(tmp.c_str(), target.c_str()) < 0)
        throw Error(errno, "backup rename failed");
    sync_parent(target);
}
void FileSystem::restore(const std::string &name) {
    std::lock_guard<std::recursive_mutex> lock(p->mutex);
    p->require_healthy();
    Bytes all = host_read(name);
    Backup h{};
    if (all.size() < sizeof(h))
        throw Error(EINVAL, "truncated backup");
    std::memcpy(&h, all.data(), sizeof(h));
    if (h.magic != B_MAGIC || h.version != 1 || h.header_crc != crc32(&h, 20) ||
        h.size != all.size() - sizeof(h) || h.crc != crc32(all.data() + sizeof(h), size_t(h.size)))
        throw Error(EINVAL, "backup checksum mismatch");
    Bytes data(all.begin() + sizeof(h), all.end());
    std::string tmp = p->path + ".restore";
    host_write(tmp, data);
    // Validate the staged image, keeping its exclusive lock across atomic replacement.
    std::unique_ptr<Impl> next;
    try {
        next = std::make_unique<Impl>(tmp, 64, p->metrics.capacity);
        if (!next->check().ok)
            throw Error(EIO, "restored filesystem failed fsck");
        if (rename(tmp.c_str(), p->path.c_str()) < 0)
            throw Error(errno, "restore rename failed");
        sync_parent(p->path);
        next->path = p->path;
    } catch (...) {
        next.reset();
        unlink(tmp.c_str());
        throw;
    }
    p->flush();
    p->invalidate();
    std::swap(p->fd, next->fd);
    p->sb = next->sb;
    p->blocks = next->blocks;
    p->ibits = next->ibits;
    p->nodes = std::move(next->nodes);
    p->poisoned = false;
    p->home_metadata = next->home_metadata;
    p->dirty_metadata.clear();
    p->pending.clear();
    p->retired.clear();
}
} // namespace oslab
