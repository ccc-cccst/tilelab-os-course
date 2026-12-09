#pragma once
#include "fs.h"
#include "scheduler.h"
namespace oslab {
struct Config {
    std::string image = "state/disk.img", web = "web", ipc = "socket", policy = "priority";
    uint32_t disk_mb = 64, workers = 4, port = 8080, delay_ms = 0, timeout_ms = 5000,
             aging_ms = 1000, group_tiles = 4, commit_wait_ms = 2;
    size_t cache_blocks = 0;
    bool speculative = false;
};
int server_main(const Config &config, const std::string &executable);
} // namespace oslab
