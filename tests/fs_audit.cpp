#include "fs.h"
#include <algorithm>
#include <cerrno>
#include <cstring>
#include <iostream>
using namespace oslab;
// Adapted from the independent acceptance harness; linked to CURRENT filesystem sources.
struct DirEntry {
    uint32_t inode = 0, type = 0;
    char name[56] = {};
};
static_assert(sizeof(DirEntry) == 64, "test directory ABI");
static void indexed_fixture(const std::string &path, size_t entries) {
    auto image = host_read(path);
    auto node = [&](uint32_t id) {
        DiskInode n;
        std::memcpy(&n, image.data() + 3 * BLOCK_SIZE + id * sizeof(n), sizeof(n));
        return n;
    };
    auto write_node = [&](uint32_t id, const DiskInode &n) {
        std::memcpy(image.data() + 3 * BLOCK_SIZE + id * sizeof(n), &n, sizeof(n));
    };
    auto dir = node(1), fill = node(3);
    if (image.size() != 2 * 1024 * 1024 || dir.type != 2 || fill.size != 309 * BLOCK_SIZE ||
        entries < 641 || entries > 651)
        throw Error(EINVAL, "unexpected legacy fixture geometry");
    std::vector<uint32_t> ids(309);
    std::copy_n(fill.direct, 10, ids.begin());
    std::memcpy(ids.data() + 10, image.data() + fill.single * BLOCK_SIZE, (ids.size() - 10) * 4);
    // Reassign eleven tail data blocks to ten directory pages plus one directory index.
    std::vector<uint32_t> pages{dir.direct[0]};
    pages.insert(pages.end(), ids.begin() + 298, ids.begin() + 308);
    dir.size = entries * sizeof(DirEntry);
    std::copy_n(pages.begin(), 10, dir.direct);
    dir.single = ids.back();
    std::memset(image.data() + dir.single * BLOCK_SIZE, 0, BLOCK_SIZE);
    std::memcpy(image.data() + dir.single * BLOCK_SIZE, &pages[10], 4);
    std::vector<DirEntry> es(entries);
    es[0].inode = 3;
    es[0].type = 1;
    std::strcpy(es[0].name, "fill");
    for (size_t i = 1; i < entries; ++i) {
        auto id = uint32_t(i + 3);
        DiskInode empty;
        empty.type = 1;
        empty.links = 1;
        write_node(id, empty);
        image[2 * BLOCK_SIZE + id / 8] |= uint8_t(1u << (id % 8));
        es[i].inode = id;
        es[i].type = 1;
        auto name = "e" + std::to_string(i - 1);
        std::memcpy(es[i].name, name.c_str(), name.size() + 1);
    }
    for (size_t i = 0; i < pages.size(); ++i) {
        auto at = image.data() + pages[i] * BLOCK_SIZE;
        std::memset(at, 0, BLOCK_SIZE);
        size_t offset = i * BLOCK_SIZE, total = es.size() * sizeof(DirEntry);
        if (offset < total)
            std::memcpy(at, reinterpret_cast<const uint8_t *>(es.data()) + offset,
                        std::min<size_t>(BLOCK_SIZE, total - offset));
    }
    fill.size = 298 * BLOCK_SIZE;
    std::memset(image.data() + fill.single * BLOCK_SIZE, 0, BLOCK_SIZE);
    std::memcpy(image.data() + fill.single * BLOCK_SIZE, ids.data() + 10, 288 * 4);
    write_node(1, dir);
    write_node(3, fill);
    host_write(path, image);
}
static Bytes bytes(size_t n, unsigned seed) {
    Bytes b(n);
    for (size_t i = 0; i < n; ++i)
        b[i] = (i * 71 + i / 511 + seed) % 256;
    return b;
}
int main(int argc, char **argv) {
    try {
        if (argc < 3)
            throw Error(EINVAL, "fs_driver MODE IMAGE [CACHE]");
        std::string mode = argv[1], path = argv[2];
        size_t cache = argc > 3 ? std::stoul(argv[3]) : 0;
        if (mode == "indexed_init")
            indexed_fixture(path, argc > 4 ? std::stoul(argv[4]) : 651);
        FileSystem fs(path, 2, cache);
        if (mode == "init") {
            fs.put("/keeper", bytes(8201, 3));
            fs.put("/target", bytes(12305, 7));
        } else if (mode == "overwrite")
            fs.put("/target", bytes(24607, 11));
        else if (mode == "create")
            fs.put("/created", bytes(16407, 17));
        else if (mode == "remove")
            fs.remove("/target");
        else if (mode == "mkdir")
            fs.mkdirs("/newdir");
        else if (mode == "batch")
            fs.put_many({{"/target", bytes(24607, 11)}, {"/created", bytes(16407, 17)}});
        else if (mode == "fullremove")
            fs.remove("/keep");
        else if (mode == "indexed_init") {
        } else if (mode == "indexed_head")
            fs.remove("/d/e0");
        else if (mode == "indexed_tail")
            fs.remove("/d/e649");
        else if (mode == "indexed_boundary")
            fs.remove("/d/e639");
        else if (mode == "indexed_verify") {
            auto names = fs.list("/d");
            std::string joined;
            for (auto &n : names)
                joined += n + '\n';
            bool keeper = fs.read("/keep") == Bytes(BLOCK_SIZE, 7) &&
                          fs.read("/d/fill") == Bytes(298 * BLOCK_SIZE, 42);
            std::cout << "{\"keeper_ok\":" << (keeper ? "true" : "false")
                      << ",\"entries\":" << names.size()
                      << ",\"names_crc\":" << crc32(joined.data(), joined.size())
                      << ",\"free\":" << fs.stats().free_blocks
                      << ",\"inodes\":" << fs.stats().used_inodes
                      << ",\"fsck\":" << fs.check().json() << "}\n";
            return 0;
        } else if (mode == "poison") {
            bool failed = false, read_blocked = false, write_blocked = false, check_blocked = false,
                 sync_blocked = false;
            try {
                fs.put("/created", bytes(16407, 17));
            } catch (const Error &e) {
                failed = e.code == EIO;
            }
            auto blocked = [&](auto action) {
                try {
                    action();
                } catch (const Error &e) {
                    return e.code == EIO;
                }
                return false;
            };
            read_blocked = blocked([&] { (void)fs.read("/created"); });
            write_blocked = blocked([&] { fs.put("/after-error", Bytes{9}); });
            check_blocked = blocked([&] { (void)fs.check(); });
            sync_blocked = blocked([&] { fs.sync(); });
            const std::vector<std::pair<std::string, bool>> guards = {
                {"remove_tree", blocked([&] { fs.remove_tree("/created"); })},
                {"exists", blocked([&] { (void)fs.exists("/created"); })},
                {"list", blocked([&] { (void)fs.list("/"); })},
                {"usage", blocked([&] { (void)fs.usage("/"); })},
                {"mkdirs", blocked([&] { fs.mkdirs("/after-error-dir"); })},
                {"metadata", blocked([&] { fs.put_metadata("/keeper", Bytes{1}); })},
                {"batch", blocked([&] { fs.put_many({{"/after-error-batch", Bytes{1}}}); })},
                {"remove", blocked([&] { fs.remove("/keeper"); })},
                {"xray", blocked([&] { (void)fs.xray(); })},
                {"cache_capacity", blocked([&] { fs.cache_capacity(0); })},
                {"cache_reset", blocked([&] { fs.cache_reset_stats(); })},
                {"backup", blocked([&] { fs.backup(path + ".bak"); })},
                {"restore", blocked([&] { fs.restore(path + ".bak"); })}};
            std::cout << "{\"injected_error_seen\":" << failed
                      << ",\"read_blocked\":" << read_blocked
                      << ",\"write_blocked\":" << write_blocked
                      << ",\"check_blocked\":" << check_blocked
                      << ",\"sync_blocked\":" << sync_blocked
                      << ",\"needs_remount\":" << fs.stats().needs_remount << ",\"guards\":{";
            for (size_t i = 0; i < guards.size(); ++i) {
                if (i)
                    std::cout << ',';
                std::cout << json_quote(guards[i].first) << ':' << guards[i].second;
            }
            std::cout << "}}\n";
            return 0;
        } else if (mode == "legacyverify") {
            bool keeper = fs.read("/d/fill") == Bytes(309 * BLOCK_SIZE, 42);
            std::cout << "{\"keeper_ok\":" << (keeper ? "true" : "false")
                      << ",\"keep_exists\":" << (fs.exists("/keep") ? "true" : "false")
                      << ",\"free\":" << fs.stats().free_blocks
                      << ",\"inodes\":" << fs.stats().used_inodes
                      << ",\"fsck\":" << fs.check().json() << "}\n";
            return 0;
        } else if (mode == "empty") {
        } else if (mode == "pad") {
            if (argc < 5)
                throw Error(EINVAL, "pad requires remaining block count");
            size_t wanted = std::stoul(argv[4]), free = fs.stats().free_blocks;
            if (free <= wanted + 12)
                throw Error(EINVAL, "padding geometry");
            fs.put("/strict-padding", Bytes((free - wanted - 1) * BLOCK_SIZE, 0x3c));
            if (fs.stats().free_blocks != wanted)
                throw Error(EINVAL, "padding did not reach requested free count");
        } else if (mode == "legacyfull") {
            if (fs.stats().free_blocks != 0 || !fs.check().ok)
                throw Error(EINVAL, "legacy fixture not full/valid");
            auto keep = fs.read("/d/fill");
            fs.remove("/keep");
            std::cout << "{\"full_verified\":true,\"delete_success\":"
                      << (!fs.exists("/keep") && keep == fs.read("/d/fill") ? "true" : "false")
                      << ",\"free\":" << fs.stats().free_blocks << ",\"fsck\":" << fs.check().json()
                      << "}\n";
            return 0;
        } else if (mode == "reserve") {
            fs.mkdirs("/d");
            fs.put("/meta", Bytes(BLOCK_SIZE, 1));
            auto f = fs.stats().free_blocks;
            fs.put("/d/fill", Bytes(size_t(f - METADATA_RESERVE - 2) * BLOCK_SIZE, 42));
            if (fs.stats().free_blocks != METADATA_RESERVE)
                throw Error(EINVAL, "reserve fixture incorrect");
            auto denied = [&](const std::string &p, const Bytes &b, bool meta) {
                try {
                    if (meta)
                        fs.put_metadata(p, b);
                    else
                        fs.put(p, b);
                } catch (const Error &e) {
                    return e.code == ENOSPC;
                }
                return false;
            };
            bool ordinary = denied("/ordinary", Bytes{1}, false),
                 new_meta = denied("/new-meta", Bytes{1}, true),
                 growth = denied("/meta", Bytes(2 * BLOCK_SIZE, 3), true);
            fs.put_metadata("/meta", Bytes(BLOCK_SIZE, 2));
            bool metadata = fs.read("/meta") == Bytes(BLOCK_SIZE, 2);
            fs.remove("/meta");
            std::cout << "{\"ordinary_denied\":" << (ordinary ? "true" : "false")
                      << ",\"new_metadata_denied\":" << (new_meta ? "true" : "false")
                      << ",\"growth_denied\":" << (growth ? "true" : "false")
                      << ",\"metadata_ok\":" << (metadata ? "true" : "false")
                      << ",\"free\":" << fs.stats().free_blocks << ",\"fsck\":" << fs.check().json()
                      << "}\n";
            return 0;
        } else if (mode == "full") {
            fs.mkdirs("/d");
            fs.put("/keep", Bytes(100, 1));
            auto f = fs.stats().free_blocks;
            if (f < 14)
                throw Error(EINVAL, "full fixture geometry");
            fs.put("/d/fill", Bytes(size_t(f - 2) * BLOCK_SIZE, 42));
            if (fs.stats().free_blocks != 0)
                throw Error(EINVAL, "fixture did not exhaust physical blocks");
            bool removed = false;
            int code = 0;
            std::string error;
            try {
                fs.remove("/keep");
                removed = true;
            } catch (const Error &e) {
                code = e.code;
                error = e.what();
            }
            std::cout << "{\"full_verified\":true,\"delete_success\":"
                      << (removed ? "true" : "false") << ",\"error_code\":" << code
                      << ",\"error\":" << json_quote(error)
                      << ",\"free\":" << fs.stats().free_blocks << ",\"fsck\":" << fs.check().json()
                      << "}\n";
            return 0;
        } else if (mode == "rollback") {
            fs.put("/keep", bytes(600000, 1));
            auto before = fs.stats();
            bool enospc = false;
            try {
                fs.put("/keep", bytes(900000, 2));
            } catch (const Error &e) {
                enospc = e.code == ENOSPC;
            }
            auto after = fs.stats();
            std::string xray = fs.xray();
            bool old_ok = fs.read("/keep") == bytes(600000, 1);
            std::cout << "{\"enospc\":" << (enospc ? "true" : "false")
                      << ",\"old_data_ok\":" << (old_ok ? "true" : "false")
                      << ",\"before_free\":" << before.free_blocks
                      << ",\"after_free\":" << after.free_blocks
                      << ",\"allocation_writes\":" << (after.cache.writes - before.cache.writes)
                      << ",\"fsck\":" << fs.check().json() << ",\"xray\":" << xray << "}\n";
            return 0;
        } else if (mode == "verify") {
            bool keeper = fs.read("/keeper") == bytes(8201, 3);
            std::string target = "missing";
            if (fs.exists("/target")) {
                auto b = fs.read("/target");
                target = b == bytes(12305, 7) ? "old" : b == bytes(24607, 11) ? "new" : "CORRUPT";
            }
            bool created = fs.exists("/created"),
                 created_ok = !created || fs.read("/created") == bytes(16407, 17);
            std::cout << "{\"keeper_ok\":" << (keeper ? "true" : "false")
                      << ",\"target\":" << json_quote(target)
                      << ",\"created\":" << (created ? "true" : "false")
                      << ",\"created_ok\":" << (created_ok ? "true" : "false")
                      << ",\"newdir\":" << (fs.exists("/newdir") ? "true" : "false")
                      << ",\"free\":" << fs.stats().free_blocks
                      << ",\"inodes\":" << fs.stats().used_inodes
                      << ",\"fsck\":" << fs.check().json() << "}\n";
            return 0;
        } else
            throw Error(EINVAL, "unknown driver mode");
        std::cout << "{\"ok\":true,\"free\":" << fs.stats().free_blocks
                  << ",\"fsck\":" << fs.check().json() << "}\n";
        return 0;
    } catch (const Error &e) {
        std::cout << "{\"error\":" << json_quote(e.what()) << ",\"code\":" << e.code << "}\n";
        return 2;
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 3;
    }
}
