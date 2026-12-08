#include "fs.h"
#include <iostream>
using namespace oslab;
int main(int argc, char **argv) {
    try {
        if (argc != 2)
            throw Error(22, "usage: cache_bench NEW_IMAGE_PATH");
        FileSystem fs(argv[1], 2);
        for (int i = 0; i < 48; ++i)
            fs.put("/b" + std::to_string(i), Bytes(BLOCK_SIZE, i));
        std::cout << "capacity_blocks,hits,misses,hit_rate\n";
        std::vector<uint32_t> trace;
        uint32_t random = 20261207;
        auto next = [&]() {
            random = random * 1664525u + 1013904223u;
            return random;
        };
        for (int i = 0; i < 8192; ++i) {
            uint32_t band = next() % 100, value = next() >> 8;
            trace.push_back(band < 55   ? value % 3
                            : band < 80 ? 3 + value % 6
                            : band < 95 ? 9 + value % 12
                                        : 21 + value % 27);
        }
        std::cerr << "trace_requests=" << trace.size()
                  << " crc32=" << crc32(trace.data(), trace.size() * 4) << " seed=20261207\n";
        double previous = -1;
        for (size_t capacity : {0, 4, 8, 16, 32, 64, 128}) {
            fs.cache_capacity(capacity);
            fs.cache_reset_stats();
            for (auto id : trace)
                (void)fs.read("/b" + std::to_string(id));
            auto c = fs.stats().cache;
            double rate = double(c.hits) / double(c.hits + c.misses);
            if (rate < previous || (capacity >= 4 && capacity <= 32 && rate <= previous))
                throw Error(5, "hotspot trace did not differentiate capacities");
            previous = rate;
            std::cout << capacity << ',' << c.hits << ',' << c.misses << ','
                      << double(c.hits) / double(c.hits + c.misses) << '\n';
        }
        if (!fs.check().ok)
            throw Error(5, "cache benchmark fsck failed");
        return 0;
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
