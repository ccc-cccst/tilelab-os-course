#include "image.h"
#include "protocol.h"
#include "scheduler.h"
#include <algorithm>
#include <cerrno>
#include <csignal>
#include <cstring>
#include <iostream>
#include <poll.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
using namespace oslab;
struct Worker {
    pid_t pid = 0;
    int fd = -1, memfd = -1;
    uint8_t *shared = nullptr;
    int tile = -1;
};
int main(int argc, char **argv) {
    std::vector<Worker> workers;
    try {
        if (argc != 5)
            throw Error(EINVAL, "usage: ipc_bench OSLAB_EXECUTABLE socket|shm WORKERS REPETITION");
        std::string executable = argv[1], mode = argv[2];
        int count = std::stoi(argv[3]);
        if (count < 1 || count > 16 || (mode != "socket" && mode != "shm"))
            throw Error(EINVAL, "invalid transport benchmark configuration");
        signal(SIGPIPE, SIG_IGN);
        workers.resize(count);
        pid_t parent = getpid();
        for (auto &w : workers) {
            int pair[2];
            if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair) < 0)
                throw Error(errno, "benchmark socketpair");
            if (mode == "shm") {
                w.memfd = int(syscall(SYS_memfd_create, "oslab-bench", 0));
                if (w.memfd < 0 || ftruncate(w.memfd, SHM_BYTES * 2) < 0)
                    throw Error(errno, "benchmark memfd");
                void *m =
                    mmap(nullptr, SHM_BYTES * 2, PROT_READ | PROT_WRITE, MAP_SHARED, w.memfd, 0);
                if (m == MAP_FAILED)
                    throw Error(errno, "benchmark mmap");
                w.shared = static_cast<uint8_t *>(m);
            }
            w.pid = fork();
            if (w.pid == 0) {
                if (prctl(PR_SET_PDEATHSIG, SIGKILL) < 0 || getppid() != parent)
                    _exit(120);
                if (dup2(pair[1], 3) < 0 || (w.memfd >= 0 && dup2(w.memfd, 4) < 0))
                    _exit(121);
                if (w.memfd < 0)
                    close(4);
                syscall(SYS_close_range, 5u, ~0u, 0u);
                execl(executable.c_str(), executable.c_str(), "--worker", "3",
                      w.shared ? "4" : "-1", static_cast<char *>(nullptr));
                _exit(122);
            }
            if (w.pid < 0)
                throw Error(errno, "benchmark fork");
            close(pair[1]);
            w.fd = pair[0];
        }
        Image source{3840, 2160, Bytes(size_t(3840) * 2160 * 3)};
        for (size_t i = 0; i < source.pixels.size(); ++i)
            source.pixels[i] = uint8_t((i * 71 + i / 511) % 256);
        auto expected = serial(source, Operation::BLUR);
        Image output{source.width, source.height, Bytes(source.pixels.size())};
        auto tiles = partition(source.width, source.height);
        size_t next = 0, done = 0;
        uint64_t payload_bytes = 0;
        uint64_t start = now_ms();
        while (done < tiles.size()) {
            for (auto &w : workers)
                if (w.tile < 0 && next < tiles.size()) {
                    auto &tile = tiles[next];
                    Image input = halo(source, tile.rect, 2);
                    Frame f;
                    f.job = 1;
                    f.tile = next;
                    f.attempt = 1;
                    f.operation = uint32_t(Operation::BLUR);
                    f.width = tile.rect.w;
                    f.height = tile.rect.h;
                    f.radius = 2;
                    f.length = input.pixels.size();
                    f.checksum = crc32(input.pixels.data(), input.pixels.size());
                    f.shared = w.shared ? 1 : 0;
                    if (w.shared)
                        std::memcpy(w.shared, input.pixels.data(), input.pixels.size());
                    write_exact(w.fd, &f, sizeof(f));
                    if (!w.shared) {
                        write_exact(w.fd, input.pixels.data(), input.pixels.size());
                        payload_bytes += input.pixels.size();
                    }
                    w.tile = int(next++);
                }
            std::vector<pollfd> fds;
            for (auto &w : workers)
                fds.push_back({w.fd, short(w.tile >= 0 ? POLLIN : 0), 0});
            int ready = poll(fds.data(), fds.size(), 10000);
            if (ready < 0 && errno == EINTR)
                continue;
            if (ready <= 0)
                throw Error(ETIMEDOUT, "benchmark worker did not respond");
            for (size_t i = 0; i < workers.size(); ++i)
                if (fds[i].revents & POLLIN) {
                    auto &w = workers[i];
                    Frame f;
                    read_exact(w.fd, &f, sizeof(f));
                    auto r = tiles.at(size_t(w.tile)).rect;
                    if (f.magic != FRAME_MAGIC || f.type != uint32_t(Message::RESULT) ||
                        f.tile != uint32_t(w.tile) || f.length != size_t(r.w) * r.h * 3)
                        throw Error(EIO, "benchmark invalid result");
                    Bytes pixels(f.length);
                    if (w.shared)
                        std::memcpy(pixels.data(), w.shared + SHM_BYTES, pixels.size());
                    else {
                        read_exact(w.fd, pixels.data(), pixels.size());
                        payload_bytes += pixels.size();
                    }
                    if (crc32(pixels.data(), pixels.size()) != f.checksum)
                        throw Error(EIO, "benchmark result CRC");
                    for (uint32_t y = 0; y < r.h; ++y)
                        std::copy_n(pixels.begin() + size_t(y) * r.w * 3, r.w * 3,
                                    output.pixels.begin() +
                                        (size_t(r.y + y) * output.width + r.x) * 3);
                    w.tile = -1;
                    ++done;
                }
        }
        uint64_t elapsed = now_ms() - start;
        if (output.pixels != expected.pixels)
            throw Error(EIO, "benchmark serial mismatch");
        for (auto &w : workers) {
            close(w.fd);
            w.fd = -1;
            int status = 0;
            while (waitpid(w.pid, &status, 0) < 0 && errno == EINTR) {
            }
            if (!WIFEXITED(status) || WEXITSTATUS(status) != 0)
                throw Error(EIO, "benchmark worker shutdown");
            w.pid = 0;
            if (w.shared) {
                munmap(w.shared, SHM_BYTES * 2);
                w.shared = nullptr;
            }
            if (w.memfd >= 0) {
                close(w.memfd);
                w.memfd = -1;
            }
        }
        std::cout << mode << ',' << count << ',' << argv[4] << ",3840,2160," << elapsed << ','
                  << tiles.size() << ',' << payload_bytes << ",true\n";
        return 0;
    } catch (const std::exception &e) {
        for (auto &w : workers) {
            if (w.pid > 0) {
                kill(w.pid, SIGKILL);
                int status;
                while (waitpid(w.pid, &status, 0) < 0 && errno == EINTR) {
                }
            }
            if (w.fd >= 0)
                close(w.fd);
            if (w.shared)
                munmap(w.shared, SHM_BYTES * 2);
            if (w.memfd >= 0)
                close(w.memfd);
        }
        std::cerr << e.what() << '\n';
        return 1;
    }
}
