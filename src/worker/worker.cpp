#include "image.h"
#include "protocol.h"
#include <cerrno>
#include <csignal>
#include <cstring>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <time.h>
#include <unistd.h>
namespace oslab {
int worker_main(int fd, int shared_fd) {
    sigset_t empty;
    sigemptyset(&empty);
    sigprocmask(SIG_SETMASK, &empty, nullptr);
    signal(SIGPIPE, SIG_IGN);
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) < 0 || getppid() == 1)
        return 1;
    uint8_t *shared = nullptr;
    if (shared_fd >= 0) {
        void *p = mmap(nullptr, SHM_BYTES * 2, PROT_READ | PROT_WRITE, MAP_SHARED, shared_fd, 0);
        if (p == MAP_FAILED)
            return 2;
        shared = static_cast<uint8_t *>(p);
    }
    try {
        for (;;) {
            Frame f;
            read_exact(fd, &f, sizeof(f));
            if (f.magic != FRAME_MAGIC || f.version != PROTOCOL_VERSION ||
                f.type != uint32_t(Message::TASK) || !f.width || !f.height || f.width > TILE_EDGE ||
                f.height > TILE_EDGE || f.radius > HALO_RADIUS || f.delay_ms > 2000 ||
                f.shared > 1 || bool(f.shared) != (shared != nullptr))
                throw Error(EINVAL, "invalid worker task header");
            Image input{f.width + 2 * f.radius, f.height + 2 * f.radius, {}};
            size_t expected = size_t(input.width) * input.height * 3;
            if (f.length != expected || expected > SHM_BYTES)
                throw Error(EINVAL, "invalid task payload size");
            input.pixels.resize(expected);
            if (shared)
                std::memcpy(input.pixels.data(), shared, expected);
            else
                read_exact(fd, input.pixels.data(), expected);
            if (crc32(input.pixels.data(), expected) != f.checksum)
                throw Error(EINVAL, "input checksum mismatch");
            auto output = process(input, Operation(f.operation), f.radius);
            if (f.delay_ms) {
                timespec t{time_t(f.delay_ms / 1000), long(f.delay_ms % 1000) * 1000000};
                while (nanosleep(&t, &t) < 0 && errno == EINTR) {
                }
            }
            f.type = uint32_t(Message::RESULT);
            f.radius = 0;
            f.length = output.pixels.size();
            f.checksum = crc32(output.pixels.data(), output.pixels.size());
            if (shared) {
                std::memcpy(shared + SHM_BYTES, output.pixels.data(), output.pixels.size());
            }
            write_exact(fd, &f, sizeof(f));
            if (!shared)
                write_exact(fd, output.pixels.data(), output.pixels.size());
        }
    } catch (const Error &e) {
        if (shared)
            munmap(shared, SHM_BYTES * 2);
        return e.code == EPIPE ? 0 : 3;
    }
}
} // namespace oslab
