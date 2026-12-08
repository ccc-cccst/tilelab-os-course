#include "fs.h"
#include "image.h"
#include "scheduler.h"
#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <iostream>
#include <set>
#include <sys/wait.h>
#include <thread>
#include <unistd.h>
using namespace oslab;
static void require(bool ok, const char *message) {
    if (!ok)
        throw std::runtime_error(message);
}
static Bytes pattern(size_t n) {
    Bytes b(n);
    for (size_t i = 0; i < n; ++i)
        b[i] = uint8_t((i * 71 + i / 511) % 256);
    return b;
}
static void journal_matches_metadata(const std::string &path, const Bytes &before,
                                     const FsStats &stats, std::set<uint32_t> &seen) {
    const auto after = host_read(path);
    std::set<uint32_t> recorded, expected;
    for (uint32_t i = 0; i < stats.last_journal_records; ++i) {
        uint32_t id;
        std::memcpy(&id, after.data() + (JOURNAL_START + 1) * BLOCK_SIZE + i * (BLOCK_SIZE + 4), 4);
        require(recorded.insert(id).second, "duplicate physical page in journal");
    }
    for (uint32_t i = 0; i < JOURNAL_START; ++i) {
        if (!std::equal(before.begin() + i * BLOCK_SIZE, before.begin() + (i + 1) * BLOCK_SIZE,
                        after.begin() + i * BLOCK_SIZE))
            expected.insert(i);
    }
    std::set<uint32_t> metadata;
    for (auto id : recorded)
        if (id < JOURNAL_START)
            metadata.insert(id);
    require(metadata == expected, "journal marks do not match independent disk metadata diff");
    seen.insert(expected.begin(), expected.end());
}
template <class F> static void error(int code, F action) {
    try {
        action();
    } catch (const Error &e) {
        require(e.code == code, "unexpected error code");
        return;
    }
    throw std::runtime_error("expected error not raised");
}
int main(int argc, char **argv) {
    try {
        require(argc == 2, "usage: unit TEST_DIRECTORY");
        {
            const std::string first="00000000-0000-0000-0000-000000000001";
            const std::string second="00000000-0000-0000-0000-000000000002";
            TimePoint start{20000,1000,first}, end{21000,1250,first};
            require(elapsed_ms(start,end)==250,"same-boot duration must use monotonic clock");
            end.unix_ms=1000;
            require(elapsed_ms(start,end)==250&&std::string(timing_status(start,end))=="wall_clock_adjusted","wall clock reversal changed elapsed duration");
            end.boot_id=second;
            require(!elapsed_ms(start,end)&&std::string(timing_status(start,end))=="cross_boot","cross-boot clocks must not be subtracted");
            require(!elapsed_ms(TimePoint{0,50000,{}},TimePoint{0,100,{}}),"legacy clocks must remain incomparable");
            require(!elapsed_ms(start,TimePoint{22000,999,first}),"invalid monotonic interval accepted");
            require(valid_boot_id(kernel_boot_id())&&record_time().boot_id==kernel_boot_id(),"kernel boot identity unavailable");
            std::cout<<"PASS timing: boot domains, monotonic durations, reversed wall clock and unknown legacy times\n";
        }
        std::filesystem::path root = std::filesystem::absolute(argv[1]);
        std::filesystem::create_directories(root);
        auto disk = (root / "unit.img").string();
        auto backup = (root / "unit.bak").string();
        Bytes big = pattern(5 * 1024 * 1024 + 17);
        {
            FileSystem fs(disk, 12, 16);
            auto initial = fs.stats();
            fs.mkdirs("/jobs/j1/tiles");
            fs.put("/jobs/j1/tiles/t0", pattern(5001));
            fs.put("/big", big);
            require(fs.read("/big") == big, "double indirect roundtrip");
            require(fs.check().ok, "fsck after writes");
            error(EBUSY, [&] { FileSystem duplicate(disk); });
            error(EINVAL, [&] { fs.put("/../escape", {}); });
            error(ENOTDIR, [&] { fs.mkdirs("/big/child"); });
            auto before = fs.stats();
            error(ENOSPC, [&] { fs.put("/too-large", Bytes(13 * 1024 * 1024)); });
            auto after = fs.stats();
            require(before.free_blocks == after.free_blocks &&
                        before.used_inodes == after.used_inodes,
                    "ENOSPC leaked blocks or inodes");
            require(!fs.exists("/too-large") && fs.check().ok, "failed file exposed");
            fs.backup(backup);
            fs.put("/after-backup", pattern(800));
            fs.restore(backup);
            require(!fs.exists("/after-backup") && fs.read("/big") == big && fs.check().ok,
                    "backup restore");
            Bytes bad = host_read(backup);
            bad.back() ^= 1;
            host_write((root / "bad.bak").string(), bad);
            error(EINVAL, [&] { fs.restore((root / "bad.bak").string()); });
            require(fs.read("/big") == big, "invalid backup changed disk");
            fs.remove("/big");
            require(!fs.exists("/big") && fs.check().ok, "reclaim indirect blocks");
            for (auto name : fs.list("/jobs/j1/tiles")) {
                fs.remove("/jobs/j1/tiles/" + name);
            }
            fs.remove("/jobs/j1/tiles");
            fs.remove("/jobs/j1");
            fs.remove("/jobs");
            require(fs.stats().free_blocks == initial.free_blocks, "full reclaim not restored");
            fs.mkdirs("/threads");
            std::vector<std::thread> threads;
            for (int k = 0; k < 3; ++k)
                threads.emplace_back([&, k] {
                    auto name = "/threads/f" + std::to_string(k);
                    for (int n = 0; n < 3; ++n) {
                        fs.put(name, pattern(5000 + n));
                        require(fs.read(name) == pattern(5000 + n), "thread read/write");
                    }
                });
            for (auto &t : threads)
                t.join();
            require(fs.check().ok, "thread safety fsck");
            fs.put("/crash", Bytes{1});
        }
        pid_t child = fork();
        require(child >= 0, "fork crash test");
        if (child == 0) {
            FileSystem fs(disk);
            setenv("OSLAB_CRASH_AT", "journal_committed", 1);
            fs.put("/crash", Bytes{2, 3, 4});
            _exit(91);
        }
        int status = 0;
        waitpid(child, &status, 0);
        require(WIFEXITED(status) && WEXITSTATUS(status) == 90,
                "journal fault injection did not execute");
        {
            FileSystem fs(disk);
            require(fs.read("/crash") == Bytes({2, 3, 4}), "committed journal not replayed");
            require(fs.check().ok, "replay fsck");
        }
        {
            FileSystem fs((root / "full.img").string(), 2, 4);
            fs.put("/keep", pattern(600000));
            auto before = fs.stats();
            const auto replacement = pattern(900000);
            const uint64_t usable_bytes = uint64_t(before.total_blocks - DATA_START) * BLOCK_SIZE;
            require(replacement.size() < usable_bytes &&
                        (replacement.size() + BLOCK_SIZE - 1) / BLOCK_SIZE > before.free_blocks,
                    "rollback fixture must pass size precheck but exhaust current free blocks");
            try {
                fs.put("/keep", replacement);
                require(false, "mid-allocation ENOSPC expected");
            } catch (const Error &e) {
                require(e.code == ENOSPC && std::string(e.what()) == "custom filesystem is full",
                        "must fail inside block allocation, not file-size precheck");
            }
            require(fs.stats().cache.writes > before.cache.writes,
                    "rollback test did not write any allocated COW data blocks");
            require(fs.stats().cache.free_cached == 0 && fs.stats().cache.dirty == 0,
                    "rollback left dirty or cached free blocks");
            auto rollback_writes = fs.stats().cache.writes;
            fs.sync();
            require(fs.stats().cache.writes == rollback_writes,
                    "sync wrote discarded rollback blocks");
            require(fs.read("/keep") == pattern(600000) &&
                        fs.stats().free_blocks == before.free_blocks &&
                        fs.stats().used_inodes == before.used_inodes && fs.check().ok,
                    "mid-allocation rollback");
            fs.put("/reuse", pattern(16000));
            require(fs.read("/reuse") == pattern(16000), "allocation after rollback failed");
            fs.remove("/reuse");
            require(fs.stats().free_blocks == before.free_blocks && fs.check().ok,
                    "post-rollback allocation/reclamation leaked blocks");
            auto names = fs.list("/");
            error(ENOSPC, [&] { fs.put_many({{"/new", pattern(16000)}, {"/keep", replacement}}); });
            require(fs.list("/") == names && fs.read("/keep") == pattern(600000) &&
                        fs.stats().free_blocks == before.free_blocks &&
                        fs.stats().cache.free_cached == 0 && fs.check().ok,
                    "batch rollback reused pre-transaction blocks or exposed partial files");
            std::cout
                << "PASS ENOSPC: 900000 bytes fit total data area, exceed free blocks, "
                   "reach allocator failure after real COW writes; old file and counts preserved\n";
        }
        {
            FileSystem fs((root / "full.img").string(), 2, 4);
            require(fs.read("/keep") == pattern(600000) && fs.check().ok,
                    "rollback invariant lost after remount");
        }
        for (size_t capacity : {size_t(0), size_t(1), size_t(64)}) {
            auto target = root / ("legacy-full-" + std::to_string(capacity) + ".img");
            std::filesystem::copy_file("tests/fixtures/full-v2.img", target);
            FileSystem fs(target.string(), 2, capacity);
            require(fs.stats().free_blocks == 0 && fs.check().ok,
                    "legacy fixture is not truly full");
            fs.remove("/keep");
            require(!fs.exists("/keep") && fs.read("/d/fill") == Bytes(309 * 4096, 42) &&
                        fs.check().ok,
                    "free=0 delete could not recover space or damaged retained file");
            fs.remove("/d/fill");
            fs.remove("/d");
            require(fs.stats().free_blocks == fs.stats().total_blocks - DATA_START && fs.check().ok,
                    "full-disk removal did not reclaim all blocks");
        }
        {
            FileSystem fs((root / "reserve.img").string(), 2, 64);
            fs.mkdirs("/d");
            fs.put("/meta", Bytes(BLOCK_SIZE, 1));
            fs.put("/d/fill", Bytes(293 * BLOCK_SIZE, 42));
            require(fs.stats().free_blocks == METADATA_RESERVE, "reserve fixture incorrect");
            error(ENOSPC, [&] { fs.put("/ordinary", Bytes{1}); });
            fs.put_metadata("/meta", Bytes(BLOCK_SIZE, 2));
            require(fs.read("/meta") == Bytes(BLOCK_SIZE, 2) &&
                        fs.stats().free_blocks == METADATA_RESERVE && fs.check().ok,
                    "same-size metadata overwrite cannot use its reserve");
            require(fs.stats().last_journal_records < 10,
                    "metadata update still journals all 67 blocks");
        }
        {
            FileSystem fs((root / "log-absorption.img").string(), 2, 64);
            fs.put_many({{"/a", Bytes(1, 1)}, {"/b", Bytes(1, 2)}, {"/a", Bytes(1, 3)}});
            require(fs.read("/a") == Bytes(1, 3) && fs.read("/b") == Bytes(1, 2) &&
                        fs.stats().last_journal_records == 4 && fs.check().ok,
                    "same metadata page must appear once with its final transaction contents");
        }
        {
            FileSystem fs((root / "log-absorption.img").string(), 2, 64);
            require(fs.read("/a") == Bytes(1, 3) && fs.read("/b") == Bytes(1, 2) && fs.check().ok,
                    "absorbed metadata updates did not survive remount");
            std::cout << "PASS log absorption: repeated writes to shared inode/bitmap pages, "
                         "four distinct journal records, final contents survive remount\n";
        }
        {
            FileSystem fs((root / "directory-shrink.img").string(), 2, 1);
            fs.mkdirs("/many");
            for (int i = 0; i < 652; ++i)
                fs.put("/many/f" + std::to_string(i), {});
            fs.remove("/many/f651");
            require(fs.list("/many").size() == 651 && fs.stats().last_journal_records <= 5 &&
                        fs.check().ok,
                    "tail unlink journaled unchanged directory/index pages");
            std::cout << "PASS tail unlink: 11-page directory + single index, only "
                      << fs.stats().last_journal_records << " changed journal pages\n";
            auto before = fs.stats().free_blocks;
            fs.remove("/many/f0");
            require(fs.list("/many").front() == "f1" && fs.list("/many").size() == 650 &&
                        fs.stats().free_blocks == before && fs.check().ok,
                    "journaled multi-block directory compaction damaged entries");
            for (int i = 1; i < 11; ++i)
                fs.remove("/many/f" + std::to_string(i));
            require(fs.list("/many").size() == 640 && fs.stats().free_blocks == before + 2 &&
                        fs.check().ok,
                    "directory shrink did not reclaim data and single-indirect blocks");
        }
        {
            FileSystem fs((root / "directory-shrink.img").string(), 2, 0);
            auto entries = fs.list("/many");
            require(entries.size() == 640 && entries.front() == "f11" && entries.back() == "f650",
                    "compacted directory order changed after remount");
            for (const auto &name : entries)
                fs.remove("/many/" + name);
            fs.remove("/many");
            require(fs.stats().free_blocks == fs.stats().total_blocks - DATA_START &&
                        fs.stats().used_inodes == 1 && fs.check().ok,
                    "large-directory deletion did not reclaim all blocks and inodes");
            std::cout
                << "PASS directory shrink: 651 entries, journaled compaction, single-to-direct "
                   "transition, remount and complete reclamation\n";
        }
        {
            const auto path = (root / "metadata-pages.img").string();
            auto fs = std::make_unique<FileSystem>(path, 2, 1);
            fs->mkdirs("/all");
            std::set<uint32_t> seen;
            for (uint32_t id = 2; id < INODE_COUNT; ++id) {
                const bool watch = id % 32 == 0 || id % 32 == 31;
                const auto before = watch ? host_read(path) : Bytes{};
                const Bytes value = id % 32 == 0 ? Bytes{uint8_t(id)} : Bytes{};
                fs->put("/all/f" + std::to_string(id), value);
                if (watch) {
                    journal_matches_metadata(path, before, fs->stats(), seen);
                    fs.reset();
                    fs = std::make_unique<FileSystem>(path, 2, 1);
                    require(fs->list("/all").size() == id - 1 &&
                                fs->read("/all/f" + std::to_string(id)) == value && fs->check().ok,
                            "inode-page boundary allocation did not survive cold remount");
                }
            }
            error(ENOSPC, [&] { fs->put("/all/overflow", {}); });
            for (uint32_t id = INODE_COUNT - 1; id >= 2; --id) {
                const bool watch = id % 32 == 0 || id % 32 == 31;
                const auto before = watch ? host_read(path) : Bytes{};
                fs->remove("/all/f" + std::to_string(id));
                if (watch) {
                    journal_matches_metadata(path, before, fs->stats(), seen);
                    fs.reset();
                    fs = std::make_unique<FileSystem>(path, 2, 0);
                    require(fs->list("/all").size() == id - 2 && fs->check().ok,
                            "inode-page boundary deletion did not survive cold remount");
                }
            }
            fs->remove("/all");
            require(fs->stats().free_blocks == fs->stats().total_blocks - DATA_START &&
                        fs->stats().used_inodes == 1 && fs->check().ok,
                    "inode exhaustion/reclamation leaked resources");
            require(seen.size() == JOURNAL_START, "metadata oracle did not cover all 67 pages");
            std::cout << "PASS metadata oracle: all 67 metadata pages, all 2048 inode slots, "
                         "page-boundary allocation/deletion, inode exhaustion, cold remounts\n";
        }
        // Every durable journal window is checked for both COW batches and full-disk deletion.
        const std::vector<std::string> points = {
            "before_data_flush", "after_data_flush", "journal_records", "journal_committed",
            "home_first",        "home_half",        "home_applied",    "journal_cleared"};
        for (int deletion = 0; deletion < 2; ++deletion)
            for (size_t index = 0; index < points.size(); ++index) {
                auto path = (root / ("window-" + std::to_string(deletion) + "-" +
                                     std::to_string(index) + ".img"))
                                .string();
                if (deletion)
                    std::filesystem::copy_file("tests/fixtures/full-v2.img", path);
                else {
                    FileSystem fs(path, 2, 64);
                    fs.put("/guard", Bytes(5000, 1));
                }
                pid_t pid = fork();
                require(pid >= 0, "fork journal matrix");
                if (pid == 0) {
                    FileSystem fs(path, 2, 64);
                    setenv("OSLAB_CRASH_AT", points[index].c_str(), 1);
                    if (deletion)
                        fs.remove("/keep");
                    else
                        fs.put_many({{"/guard", Bytes(6000, 2)}, {"/new", Bytes(9000, 3)}});
                    _exit(91);
                }
                int exit_status = 0;
                waitpid(pid, &exit_status, 0);
                require(WIFEXITED(exit_status) && WEXITSTATUS(exit_status) == 90,
                        "journal matrix hook not reached");
                FileSystem fs(path, 2, 64);
                bool committed = index >= 3;
                if (deletion)
                    require(fs.exists("/keep") != committed &&
                                fs.read("/d/fill") == Bytes(309 * 4096, 42),
                            "full-disk delete crash atomicity");
                else
                    require(fs.read("/guard") ==
                                    Bytes(committed ? 6000 : 5000, committed ? 2 : 1) &&
                                fs.exists("/new") == committed,
                            "COW batch crash atomicity");
                require(fs.check().ok, "journal window fsck failed");
            }
        {
            // Reconstruct a committed legacy JNL1 record and damage its home superblock.
            auto bytes = host_read("tests/fixtures/full-v2.img");
            Bytes records(67 * (BLOCK_SIZE + 4));
            for (uint32_t block = 0; block < 67; ++block) {
                size_t off = size_t(block) * (BLOCK_SIZE + 4);
                std::memcpy(records.data() + off, &block, 4);
                std::memcpy(records.data() + off + 4, bytes.data() + size_t(block) * BLOCK_SIZE,
                            BLOCK_SIZE);
            }
            uint32_t header[4] = {0x4a4e4c31, 67, crc32(records.data(), records.size()), 0};
            header[3] = crc32(header, 12);
            std::memcpy(bytes.data() + size_t(JOURNAL_START) * BLOCK_SIZE, header, sizeof(header));
            std::memcpy(bytes.data() + size_t(JOURNAL_START + 1) * BLOCK_SIZE, records.data(),
                        records.size());
            bytes[0] = 0;
            auto path = (root / "legacy-journal.img").string();
            host_write(path, bytes);
            FileSystem fs(path, 2, 64);
            require(fs.check().ok && fs.stats().free_blocks == 0, "legacy JNL1 recovery broken");
        }
        std::cout << "PASS boundaries: literal full-disk delete, metadata reserve, cache rollback, "
                     "atomic batches, 16 crash windows, legacy journal replay\n";
        std::cout << "PASS filesystem: addressing, ENOSPC rollback, persistence, journal replay, "
                     "backup, locking, reclamation\n";
        {
            FileSystem fs(disk);
            for (int i = 0; i < 12; ++i)
                fs.put("/b" + std::to_string(i), pattern(4096));
            double previous = 0;
            std::cout << "CACHE capacity,hits,misses\n";
            for (int capacity : {0, 4, 8, 16, 32, 64, 128}) {
                fs.cache_capacity(capacity);
                fs.cache_reset_stats();
                for (int round = 0; round < 4; ++round)
                    for (int i = 0; i < 12; ++i)
                        (void)fs.read("/b" + std::to_string(i));
                auto c = fs.stats().cache;
                double rate = double(c.hits) / double(c.hits + c.misses);
                require(rate >= previous, "LRU monotonicity");
                previous = rate;
                std::cout << "CACHE " << capacity << ',' << c.hits << ',' << c.misses << '\n';
            }
            require(previous > 0.7, "cache hits missing");
        }
        {
            Scheduler s;
            Ready r;
            s.push(1, 0, false, 0);
            s.push(2, 0, false, 1);
            s.push(3, 0, true, 2);
            s.push(4, 0, true, 3);
            require(s.pop(r, 4) && r.job == 3, "priority");
            require(s.pop(r, 4) && r.job == 4, "same priority FIFO");
            require(s.pop(r, 4) && r.job == 1, "normal FIFO");
            s.clear();
            s.policy = Policy::FCFS;
            s.push(1, 0, false, 0);
            s.push(2, 0, true, 1);
            require(s.pop(r, 5) && r.job == 1, "FCFS");
            s.clear();
            s.policy = Policy::AGING;
            s.push(1, 0, false, 0);
            s.push(2, 0, true, 1);
            require(s.pop(r, 2000) && r.job == 1, "aging");
            s.clear();
            s.policy = Policy::FAIR;
            s.push(1, 0, false, 0);
            for (int i = 0; i < 4; ++i)
                s.push(2, i, true, 1);
            for (int i = 0; i < 3; ++i)
                require(s.pop(r, 5) && r.high, "fair high quota");
            require(s.pop(r, 5) && !r.high, "fair normal guarantee");
        }
        std::cout << "PASS scheduler: priority, FIFO, FCFS, aging, weighted fairness\n";
        for (auto size : {std::pair<uint32_t, uint32_t>{1, 1}, {129, 131}, {257, 259}}) {
            Image im{size.first, size.second, pattern(size_t(size.first) * size.second * 3)};
            require(decode_image(encode_bmp(im)).pixels == im.pixels, "BMP codec");
            require(decode_image(encode_ppm(im)).pixels == im.pixels, "PPM codec");
            for (auto op : {Operation::GRAY, Operation::INVERT, Operation::BLUR}) {
                Image result = im;
                for (const auto &tile : partition(im.width, im.height)) {
                    auto r = tile.rect;
                    auto processed = process(halo(im, r, op == Operation::BLUR ? 2 : 0), op,
                                             op == Operation::BLUR ? 2 : 0);
                    for (uint32_t y = 0; y < r.h; ++y)
                        std::copy_n(processed.pixels.begin() + size_t(y) * r.w * 3, r.w * 3,
                                    result.pixels.begin() + (size_t(r.y + y) * im.width + r.x) * 3);
                }
                require(result.pixels == serial(im, op).pixels, "tile/serial boundary mismatch");
            }
        }
        error(EINVAL, [&] {
            decode_image(Bytes{'P', '6', '\n', '1', ' ', '1', '\n', '2', '5', '5', '\n', 0});
        });
        std::cout << "PASS images: codecs, odd dimensions, halo seams, all operators\nALL UNIT "
                     "CHECKS PASSED\n";
        return 0;
    } catch (const std::exception &e) {
        std::cerr << "FAIL " << e.what() << '\n';
        return 1;
    }
}
