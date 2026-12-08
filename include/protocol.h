#pragma once
#include "common.h"
namespace oslab {
constexpr uint32_t FRAME_MAGIC = 0x4f534950, PROTOCOL_VERSION = 1;
constexpr size_t TILE_EDGE = 128, HALO_RADIUS = 2;
constexpr size_t SHM_BYTES = (TILE_EDGE + 2 * HALO_RADIUS) * (TILE_EDGE + 2 * HALO_RADIUS) * 3;
enum class Message : uint32_t { TASK = 1, RESULT = 2 };
// Native little-endian ABI; all processes run on the same Linux host.
struct Frame {
    uint32_t magic = FRAME_MAGIC, version = PROTOCOL_VERSION, type = 1, operation = 0;
    uint64_t job = 0;
    uint32_t tile = 0, attempt = 0, width = 0, height = 0, radius = 0, delay_ms = 0;
    uint32_t length = 0, checksum = 0, shared = 0, reserved = 0;
};
static_assert(sizeof(Frame) == 64, "IPC header ABI");
int worker_main(int socket_fd, int shared_fd);
} // namespace oslab
