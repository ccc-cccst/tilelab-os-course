#include "protocol.h"
#include "server.h"
#include <algorithm>
#include <cerrno>
#include <filesystem>
#include <iostream>
#include <unistd.h>
using namespace oslab;
static uint32_t number(const std::string &s, uint32_t maximum) {
    size_t n = 0;
    unsigned long long v;
    try {
        v = std::stoull(s, &n);
    } catch (...) {
        throw Error(EINVAL, "invalid integer");
    }
    if (n != s.size() || s.empty() || s[0] == '-' || v > maximum)
        throw Error(EINVAL, "integer outside allowed range");
    return uint32_t(v);
}
int main(int argc, char **argv) {
    try {
        if (argc == 4 && std::string(argv[1]) == "--worker")
            return worker_main(std::stoi(argv[2]), std::stoi(argv[3]));
        if (argc >= 2 && std::string(argv[1]) == "serial") {
            if (argc != 5) {
                throw Error(EINVAL, "usage: oslab serial gray|invert|blur INPUT OUTPUT.bmp");
            }
            auto im = serial(decode_image(host_read(argv[3])), parse_operation(argv[2]));
            host_write(argv[4], encode_bmp(im));
            return 0;
        }
        if (argc >= 2 && std::string(argv[1]) == "verify") {
            if (argc != 5) {
                throw Error(EINVAL, "usage: oslab verify gray|invert|blur INPUT RESULT");
            }
            auto reference = serial(decode_image(host_read(argv[3])), parse_operation(argv[2])),
                 result = decode_image(host_read(argv[4]));
            if (reference.width != result.width || reference.height != result.height) {
                throw Error(EINVAL, "image dimensions differ");
            }
            int max = 0;
            for (size_t i = 0; i < reference.pixels.size(); ++i)
                max = std::max(max, std::abs(int(reference.pixels[i]) - int(result.pixels[i])));
            std::cout << "Max Pixel Diff = " << max << '\n';
            return max ? 1 : 0;
        }
        if (argc == 3 && std::string(argv[1]) == "fsck") {
            FileSystem fs(argv[2]);
            auto c = fs.check();
            std::cout << c.json() << '\n';
            return c.ok ? 0 : 1;
        }
        Config c;
        for (int i = 1; i < argc; ++i) {
            std::string key = argv[i];
            if (key == "--help") {
                std::cout << "oslab [--disk PATH] [--disk-mb 2..128] [--workers 1..16] [--port "
                             "PORT] [--web DIR] [--cache BLOCKS] [--ipc socket|shm] [--policy "
                             "priority|fcfs|aging|fair] [--delay MS] [--timeout MS] "
                             "[--aging-ms MS] [--group-tiles 1..16] [--commit-wait-ms 0..20] "
                             "[--speculative]\nCommands: serial, verify, fsck\n";
                return 0;
            }
            if (key == "--speculative") {
                c.speculative = true;
                continue;
            }
            if (i + 1 == argc)
                throw Error(EINVAL, "missing option value");
            std::string value = argv[++i];
            if (key == "--disk")
                c.image = value;
            else if (key == "--web")
                c.web = value;
            else if (key == "--ipc")
                c.ipc = value;
            else if (key == "--policy")
                c.policy = value;
            else if (key == "--disk-mb")
                c.disk_mb = number(value, 128);
            else if (key == "--workers")
                c.workers = number(value, 16);
            else if (key == "--port")
                c.port = number(value, 65535);
            else if (key == "--cache")
                c.cache_blocks = number(value, 4096);
            else if (key == "--delay")
                c.delay_ms = number(value, 2000);
            else if (key == "--timeout")
                c.timeout_ms = number(value, 600000);
            else if (key == "--aging-ms")
                c.aging_ms = number(value, 600000);
            else if (key == "--group-tiles")
                c.group_tiles = number(value, 16);
            else if (key == "--commit-wait-ms")
                c.commit_wait_ms = number(value, 20);
            else
                throw Error(EINVAL, "unknown option: " + key);
        }
        if (!c.workers || !c.port || !c.aging_ms || !c.group_tiles || c.timeout_ms < 100 ||
            c.timeout_ms <= c.delay_ms + 100 || (c.ipc != "socket" && c.ipc != "shm")) {
            throw Error(EINVAL, "invalid workers/port/timeout/ipc configuration");
        }
        (void)parse_policy(c.policy);
        auto parent = std::filesystem::path(c.image).parent_path();
        if (!parent.empty())
            std::filesystem::create_directories(parent);
        char executable[4096];
        ssize_t n = readlink("/proc/self/exe", executable, sizeof(executable) - 1);
        if (n <= 0)
            throw Error(errno, "cannot locate worker executable");
        executable[n] = 0;
        return server_main(c, executable);
    } catch (const std::exception &e) {
        std::cerr << "oslab: " << e.what() << '\n';
        return 1;
    }
}
