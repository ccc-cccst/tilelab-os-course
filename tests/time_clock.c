#define _GNU_SOURCE
#include <fcntl.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
// Test-only wall-clock offset. CLOCK_MONOTONIC and all timer syscalls remain untouched.
int clock_gettime(clockid_t clock, struct timespec *value) {
    // ASan itself reads the clock during dynamic-loader initialization. Avoid
    // dlsym here: recursively entering the loader corrupts its error state.
    int result = (int)syscall(SYS_clock_gettime, clock, value);
    const char *path = getenv("OSLAB_CLOCK_OFFSET_FILE");
    if (result == 0 && clock == CLOCK_REALTIME && path) {
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        char data[64] = {0};
        if (fd >= 0) {
            ssize_t size = read(fd, data, sizeof(data) - 1);
            close(fd);
            if (size > 0) {
                long long offset = strtoll(data, 0, 10);
                value->tv_sec += offset / 1000;
                value->tv_nsec += (offset % 1000) * 1000000;
                if (value->tv_nsec < 0) {
                    value->tv_nsec += 1000000000;
                    --value->tv_sec;
                }
                if (value->tv_nsec >= 1000000000) {
                    value->tv_nsec -= 1000000000;
                    ++value->tv_sec;
                }
            }
        }
    }
    return result;
}
