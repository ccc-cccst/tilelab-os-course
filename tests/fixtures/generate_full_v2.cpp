// Regression fixture generator: compile against the pre-reserve v2 filesystem.
#include "fs.h"
#include <iostream>
using namespace oslab;
int main(int argc, char** argv) {
    if (argc != 3) return 2;
    try {
        {
            FileSystem fs(argv[1], 2, 64);
            fs.mkdirs("/d");
            fs.put("/keep", Bytes(4096, 7));
            fs.put("/d/fill", Bytes(309 * 4096, 42));
            if (fs.stats().free_blocks != 0 || !fs.check().ok) return 3;
            try { fs.remove("/keep"); return 4; }
            catch (const Error& e) { if (e.code != 28) throw; }
            std::cout << "REPRODUCED: valid v2 disk, free=0, removing /keep raises ENOSPC\n";
        }
        {
            FileSystem fs(argv[2], 2, 64);
            fs.put("/keep", Bytes(600000, 7));
            try { fs.put("/keep", Bytes(900000, 9)); return 5; }
            catch (const Error& e) { if (e.code != 28) throw; }
            auto x=fs.xray(); host_write(std::string(argv[2])+".xray.json", Bytes(x.begin(),x.end()));
            std::cout << "RECORDED: post-rollback block/cache map\n";
        }
    } catch (const std::exception& e) { std::cerr << e.what() << '\n'; return 1; }
}
