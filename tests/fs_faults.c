#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>
static ssize_t (*real_pwrite)(int, const void *, size_t, off_t);
static int (*real_sync)(int);
static int (*real_execv)(const char *, char *const[]);
static unsigned sequence = 0;
__attribute__((constructor)) static void initialize(void) {
    *(void **)(&real_pwrite) = dlsym(RTLD_NEXT, "pwrite");
    *(void **)(&real_sync) = dlsym(RTLD_NEXT, "fdatasync");
    *(void **)(&real_execv) = dlsym(RTLD_NEXT, "execv");
    if (!real_pwrite || !real_sync || !real_execv)
        _exit(125);
}
static int tracked(int fd) {
    const char *target = getenv("STRICT_IMAGE");
    if (!target)
        return 0;
    char name[64], actual[4096];
    snprintf(name, sizeof(name), "/proc/self/fd/%d", fd);
    ssize_t n = readlink(name, actual, sizeof(actual) - 1);
    if (n < 0)
        return 0;
    actual[n] = 0;
    return strcmp(actual, target) == 0;
}
static void trace(const char *kind, off_t offset, size_t length, uint32_t magic,
                  const char *phase) {
    const char *path = getenv("STRICT_TRACE");
    if (!path)
        return;
    int fd = open(path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd < 0)
        _exit(126);
    char row[256];
    int n = snprintf(row, sizeof(row), "%u,%s,%lld,%zu,%u,%s\n", sequence, kind, (long long)offset,
                     length, magic, phase);
    if (write(fd, row, n) != n)
        _exit(126);
    close(fd);
}
static int cutoff(void) {
    const char *c = getenv("STRICT_CUT");
    return c && strtoul(c, 0, 10) == sequence;
}
static int before(void) {
    const char *p = getenv("STRICT_PHASE");
    return p && strcmp(p, "before") == 0;
}
ssize_t pwrite(int fd, const void *buf, size_t count, off_t offset) {
    if (!tracked(fd))
        return real_pwrite(fd, buf, count, offset);
    ++sequence;
    uint32_t magic = 0;
    if (count >= 4)
        memcpy(&magic, buf, 4);
    if (cutoff() && before()) {
        trace("pwrite", offset, count, magic, "before");
        _exit(90);
    }
    if (cutoff() && getenv("STRICT_EIO")) {
        trace("pwrite", offset, count, magic, "eio");
        errno = EIO;
        return -1;
    }
    const char *short_at = getenv("STRICT_SHORT_AT");
    size_t wanted =
        short_at && strtoul(short_at, 0, 10) == sequence && count > 1 ? count / 2 : count;
    ssize_t n = real_pwrite(fd, buf, wanted, offset);
    trace("pwrite", offset, wanted, magic, wanted < count ? "short" : "after");
    if (cutoff())
        _exit(90);
    return n;
}
int fdatasync(int fd) {
    if (!tracked(fd))
        return real_sync(fd);
    ++sequence;
    if (cutoff() && before()) {
        trace("fdatasync", 0, 0, 0, "before");
        _exit(90);
    }
    if (cutoff() && getenv("STRICT_EIO")) {
        trace("fdatasync", 0, 0, 0, "eio");
        errno = EIO;
        return -1;
    }
    int r = real_sync(fd);
    trace("fdatasync", 0, 0, 0, "after");
    if (cutoff())
        _exit(90);
    return r;
}
int execv(const char *path, char *const argv[]) {
    const char *worker = getenv("STRICT_FAULT_WORKER");
    if (worker && argv[1] && strcmp(argv[1], "--worker") == 0)
        return real_execv(worker, argv);
    return real_execv(path, argv);
}
