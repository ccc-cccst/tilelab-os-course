#define _GNU_SOURCE
#include <errno.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <unistd.h>
// Test-only one-shot fdatasync error, armed after healthy startup via an owned file.
int fdatasync(int fd) {
    const char *path = getenv("OSLAB_TEST_SYNC_FAULT_FILE");
    if (path && syscall(SYS_unlink, path) == 0) {
        errno = EIO;
        return -1;
    }
    return (int)syscall(SYS_fdatasync, fd);
}
