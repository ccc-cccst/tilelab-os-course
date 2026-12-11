#include "server.h"
#include "protocol.h"
#include <algorithm>
#include <arpa/inet.h>
#include <cerrno>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <iomanip>
#include <iostream>
#include <map>
#include <netinet/in.h>
#include <poll.h>
#include <sstream>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
namespace oslab {
namespace {
std::string base(uint64_t id) { return "/jobs/job_" + std::to_string(id); }
std::string tilepath(uint64_t id, uint32_t tile) {
    return base(id) + "/tiles/tile_" + std::to_string(tile) + ".bin";
}
constexpr size_t MAX_TILE_ATTEMPTS = 32;
struct Budget {
    uint64_t blocks = 0, inodes = 0;
};
Budget job_budget(const Job &j) {
    const uint64_t rgb = uint64_t(j.width) * j.height * 3;
    const uint64_t meta = 1536 + j.tiles.size() * (160 + MAX_TILE_ATTEMPTS * 256);
    Budget b;
    b.blocks =
        FileSystem::storage_blocks(rgb + 64) +
        FileSystem::storage_blocks(54 + ((uint64_t(j.width) * 3 + 3) & ~uint64_t(3)) * j.height) +
        2 * FileSystem::storage_blocks(meta) + FileSystem::storage_blocks(j.tiles.size() * 64) +
        FileSystem::storage_blocks(6 * 64) + 4;
    for (const auto &t : j.tiles)
        b.blocks += FileSystem::storage_blocks(20 + uint64_t(t.rect.w) * t.rect.h * 3);
    b.inodes = j.tiles.size() + 5;
    return b;
}
struct TileFile {
    uint32_t magic = 0x54494c45, width = 0, height = 0, length = 0, crc = 0;
};
Bytes pack_tile(const Image &im) {
    TileFile h{0x54494c45, im.width, im.height, uint32_t(im.pixels.size()),
               crc32(im.pixels.data(), im.pixels.size())};
    Bytes b(sizeof(h) + im.pixels.size());
    std::memcpy(b.data(), &h, sizeof(h));
    std::memcpy(b.data() + sizeof(h), im.pixels.data(), im.pixels.size());
    return b;
}
Image unpack_tile(const Bytes &b, Rect r) {
    TileFile h{};
    if (b.size() < sizeof(h))
        throw Error(EINVAL, "truncated saved tile");
    std::memcpy(&h, b.data(), sizeof(h));
    if (h.magic != 0x54494c45 || h.width != r.w || h.height != r.h ||
        h.length != size_t(r.w) * r.h * 3 || b.size() != sizeof(h) + h.length ||
        h.crc != crc32(b.data() + sizeof(h), h.length))
        throw Error(EINVAL, "invalid saved tile");
    return Image{h.width, h.height, Bytes(b.begin() + sizeof(h), b.end())};
}
void write_time(std::ostream &out, const TimePoint &time) {
    out << time.unix_ms << ' ' << time.monotonic_ms << ' ' << std::quoted(time.boot_id);
}
void read_time(std::istream &in, TimePoint &time) {
    in >> time.unix_ms >> time.monotonic_ms >> std::quoted(time.boot_id);
    if (!in || (time.boot_id.empty() ? time.unix_ms != 0
                                     : !valid_boot_id(time.boot_id) || time.unix_ms == 0))
        throw Error(EINVAL, "invalid persisted clock domain");
}
std::string optional_duration(const TimePoint &start, const TimePoint &end) {
    auto duration = elapsed_ms(start, end);
    return duration ? std::to_string(*duration) : "null";
}
std::string metadata(const Job &j) {
    std::ostringstream s;
    s << "OSJOB3 " << j.id << ' ' << std::quoted(j.owner) << ' ' << uint32_t(j.operation) << ' '
      << j.high << ' ' << j.width << ' ' << j.height << ' ';
    write_time(s, j.submitted);
    s << ' ';
    write_time(s, j.completed);
    s << ' ' << std::quoted(j.status) << ' ' << std::quoted(j.error) << '\n';
    for (const auto &t : j.tiles) {
        s << t.id << ' ' << t.retries << ' ' << t.next_attempt << ' ' << t.attempts.size() << '\n';
        for (const auto &a : t.attempts) {
            s << a.id << ' ' << a.pid << ' ';
            write_time(s, a.start);
            s << ' ';
            write_time(s, a.end);
            s << ' ' << std::quoted(a.outcome) << '\n';
        }
    }
    return s.str();
}
Job parse_metadata(const Bytes &b) {
    std::istringstream s(std::string(b.begin(), b.end()));
    Job j;
    std::string magic;
    uint32_t op;
    s >> magic >> j.id >> std::quoted(j.owner) >> op >> j.high >> j.width >> j.height;
    if (magic == "OSJOB2") {
        // Legacy values have no boot identity. Preserve them without inventing UTC dates.
        s >> j.submitted.monotonic_ms >> j.completed.monotonic_ms;
    } else if (magic == "OSJOB3") {
        read_time(s, j.submitted);
        read_time(s, j.completed);
    }
    s >> std::quoted(j.status) >> std::quoted(j.error);
    if (!s || (magic != "OSJOB2" && magic != "OSJOB3") || op > 2 || !j.id || j.width == 0 ||
        j.height == 0 || j.width > 8192 || j.height > 8192 ||
        uint64_t(j.width) * j.height > 24 * 1024 * 1024 ||
        (j.owner != "alice" && j.owner != "bob" && j.owner != "admin") ||
        (j.status != "RUNNING" && j.status != "COMPLETED" && j.status != "FAILED"))
        throw Error(EINVAL, "invalid job metadata");
    j.operation = Operation(op);
    j.tiles = partition(j.width, j.height);
    for (auto &t : j.tiles) {
        uint32_t id;
        size_t count;
        s >> id >> t.retries >> t.next_attempt >> count;
        if (!s || id != t.id || count > 1000)
            throw Error(EINVAL, "invalid tile metadata");
        for (size_t i = 0; i < count; ++i) {
            Attempt a;
            s >> a.id >> a.pid;
            if (magic == "OSJOB2")
                s >> a.start.monotonic_ms >> a.end.monotonic_ms;
            else {
                read_time(s, a.start);
                read_time(s, a.end);
            }
            s >> std::quoted(a.outcome);
            if (!s || a.id > t.next_attempt)
                throw Error(EINVAL, "invalid attempt metadata");
            t.attempts.push_back(std::move(a));
        }
    }
    return j;
}
std::string lower(std::string s) {
    for (char &c : s)
        if (c >= 'A' && c <= 'Z')
            c = char(c - 'A' + 'a');
    return s;
}
std::string trim(std::string s) {
    auto a = s.find_first_not_of(" \t\r");
    if (a == std::string::npos)
        return {};
    return s.substr(a, s.find_last_not_of(" \t\r") - a + 1);
}
std::string url_decode(const std::string &s) {
    std::string out;
    for (size_t i = 0; i < s.size(); ++i) {
        if (s[i] == '+')
            out += ' ';
        else if (s[i] == '%') {
            if (i + 2 >= s.size())
                throw Error(EINVAL, "bad URL escape");
            auto digit = [](char c) -> int {
                if (c >= '0' && c <= '9')
                    return c - '0';
                if (c >= 'a' && c <= 'f')
                    return c - 'a' + 10;
                if (c >= 'A' && c <= 'F')
                    return c - 'A' + 10;
                return -1;
            };
            int a = digit(s[i + 1]), b = digit(s[i + 2]);
            if (a < 0 || b < 0 || (!a && !b))
                throw Error(EINVAL, "bad URL escape");
            out += char(a * 16 + b);
            i += 2;
        } else
            out += s[i];
    }
    return out;
}
std::map<std::string, std::string> parameters(const std::string &s) {
    std::map<std::string, std::string> p;
    std::istringstream in(s);
    std::string kv;
    while (std::getline(in, kv, '&')) {
        auto n = kv.find('=');
        p[url_decode(kv.substr(0, n))] = n == std::string::npos ? "" : url_decode(kv.substr(n + 1));
    }
    return p;
}
uint64_t integer(const std::string &s, uint64_t maximum = UINT64_MAX) {
    if (s.empty() || s.size() > 20)
        throw Error(EINVAL, "invalid integer");
    uint64_t value = 0;
    for (char c : s) {
        if (c < '0' || c > '9' || uint64_t(c - '0') > maximum ||
            value > (maximum - uint64_t(c - '0')) / 10)
            throw Error(EINVAL, "integer out of range");
        value = value * 10 + uint64_t(c - '0');
    }
    return value;
}
struct Session {
    std::string user;
    uint64_t expires;
};
struct Connection {
    int fd = -1;
    Bytes input, output;
    size_t sent = 0;
    uint64_t opened = 0;
};
struct Request {
    std::string method, path;
    std::map<std::string, std::string> query, headers;
    Bytes body;
};
struct Slot {
    pid_t pid = 0;
    int fd = -1, shared_fd = -1;
    uint8_t *shared = nullptr;
    bool busy = false, dying = false, ready = false;
    Ready task;
    uint32_t attempt = 0;
    uint64_t started = 0;
    std::string failure;
    Bytes tx, rx;
    size_t sent = 0;
};
struct Event {
    uint64_t seq = 0, time = 0, job = 0;
    uint32_t tile = 0, attempt = 0;
    int pid = 0;
    std::string action;
};
struct TileResult {
    uint64_t job;
    uint32_t tile, attempt;
    pid_t pid;
    Bytes pixels;
};
class Server {
    Config cfg;
    std::string executable;
    FileSystem fs;
    Scheduler scheduler;
    int listener = -1, signals = -1;
    bool stopping = false;
    uint64_t next_job = 1, event_seq = 0;
    uint32_t attempt_epoch = 0;
    std::vector<Slot> workers;
    std::vector<Connection> connections;
    std::map<uint64_t, Job> jobs;
    std::map<uint64_t, Image> sources;
    std::map<std::string, Session> sessions;
    std::vector<Event> events;
    std::vector<TileResult> pending_results;
    uint64_t commit_deadline = 0, result_batches = 0;
    size_t max_result_batch = 0;

  public:
    Server(const Config &c, const std::string &exe)
        : cfg(c), executable(exe), fs(c.image, c.disk_mb, c.cache_blocks) {
        scheduler.policy = parse_policy(c.policy);
        scheduler.aging_ms = c.aging_ms;
        if (const char *test_worker = std::getenv("OSLAB_TEST_WORKER_PROGRAM"))
            executable = test_worker;
    }
    ~Server() { shutdown(); }
    int run();

  private:
    void save(const Job &j) {
        std::string s = metadata(j);
        fs.put_metadata(base(j.id) + "/job.meta", Bytes(s.begin(), s.end()));
    }
    void admit(const Job &incoming) {
        Budget needed = job_budget(incoming);
        for (const auto &entry : jobs)
            if (entry.second.status == "RUNNING") {
                auto budget = job_budget(entry.second);
                auto used = fs.usage(base(entry.first));
                needed.blocks += budget.blocks > used.blocks ? budget.blocks - used.blocks : 0;
                needed.inodes += budget.inodes > used.inodes ? budget.inodes - used.inodes : 0;
            }
        auto available = fs.stats();
        if (needed.blocks + METADATA_RESERVE > available.free_blocks ||
            needed.inodes > INODE_COUNT - available.used_inodes)
            throw Error(
                ENOSPC,
                "insufficient space for source, tiles, final image and active-job reservations");
    }
    void event(const std::string &action, uint64_t job = 0, uint32_t tile = 0, uint32_t attempt = 0,
               int pid = 0) {
        events.push_back({++event_seq, unix_ms(), job, tile, attempt, pid, action});
        if (events.size() > 2000)
            events.erase(events.begin(), events.begin() + 500);
    }
    void recover();
    void finish(Job &j);
    void submit(Connection &c, const Request &r, const std::string &user);
    void spawn(size_t index);
    void reap();
    void shutdown();
    void assign(Slot &slot, Job &job, Tile &tile, bool speculative = false);
    void dispatch();
    void tick();
    void worker_io(Slot &slot, short revents);
    void result(Slot &slot, const Frame &frame, const Bytes &payload);
    void flush_results(bool force = false);
    void terminate(Slot &slot, const std::string &reason) {
        if (!slot.dying && slot.pid > 0) {
            slot.failure = reason;
            slot.dying = true;
            if (kill(slot.pid, SIGKILL) < 0 && errno != ESRCH)
                throw Error(errno, "kill worker failed");
        }
    }
    void fail(Job &j, const std::string &message) {
        j.status = "FAILED";
        j.error = message;
        scheduler.erase(j.id);
        for (auto &w : workers)
            if (w.busy && w.task.job == j.id)
                terminate(w, "JOB_FAILED");
        try {
            save(j);
        } catch (const Error &e) {
            event("JOB_FAILURE_CHECKPOINT_ERROR", j.id);
            std::cerr << "job " << j.id << " failure checkpoint: " << e.what() << '\n';
        }
        sources.erase(j.id);
        event("JOB_FAILED", j.id);
    }
    void reply(Connection &c, int code, const Bytes &body,
               const std::string &type = "application/json", const std::string &extra = "");
    void json(Connection &c, int code, const std::string &body, const std::string &extra = "") {
        reply(c, code, Bytes(body.begin(), body.end()), "application/json", extra);
    }
    void route(Connection &c, const Request &r);
    void client_io(Connection &c, short revents);
    std::string user(const Request &r);
    std::string state(const std::string &user);
    bool allowed(const std::string &user, uint64_t id) {
        auto it = jobs.find(id);
        return it != jobs.end() && (user == "admin" || it->second.owner == user);
    }
};
void Server::recover() {
    jobs.clear();
    sources.clear();
    scheduler.clear();
    fs.mkdirs("/jobs");
    if (!fs.exists("/users.dat")) {
        std::string users = "alice alice123 user\nbob bob123 user\nadmin admin123 admin\n";
        fs.put("/users.dat", Bytes(users.begin(), users.end()));
    }
    uint32_t stored_epoch = 0;
    if (fs.exists("/attempt.epoch")) {
        auto b = fs.read("/attempt.epoch");
        if (b.size() != 4)
            throw Error(EIO, "invalid attempt epoch");
        std::memcpy(&stored_epoch, b.data(), 4);
    }
    attempt_epoch = std::max(attempt_epoch, stored_epoch);
    if (attempt_epoch >= 65535)
        throw Error(EOVERFLOW, "attempt epoch exhausted");
    ++attempt_epoch;
    Bytes epoch(4);
    std::memcpy(epoch.data(), &attempt_epoch, 4);
    fs.put_metadata("/attempt.epoch", epoch);
    if (fs.exists("/nextid")) {
        auto b = fs.read("/nextid");
        if (b.size() != 8)
            throw Error(EIO, "invalid job counter");
        std::memcpy(&next_job, b.data(), 8);
        if (!next_job)
            throw Error(EIO, "invalid job counter");
    } else {
        Bytes counter(8);
        std::memcpy(counter.data(), &next_job, 8);
        fs.put("/nextid", counter);
    }
    for (const auto &name : fs.list("/jobs")) {
        if (name.rfind("job_", 0) != 0) {
            continue;
        }
        std::string path = "/jobs/" + name;
        if (!fs.exists(path + "/job.meta")) {
            for (auto f : fs.list(path)) {
                if (f == "tiles") {
                    for (auto t : fs.list(path + "/tiles"))
                        fs.remove(path + "/tiles/" + t);
                    fs.remove(path + "/tiles");
                } else
                    fs.remove(path + "/" + f);
            }
            fs.remove(path);
            continue;
        }
        Job j = parse_metadata(fs.read(path + "/job.meta"));
        if (name != "job_" + std::to_string(j.id))
            throw Error(EIO, "job ID/path mismatch");
        next_job = std::max(next_job, j.id + 1);
        auto source = decode_image(fs.read(path + "/source.ppm"));
        if (source.width != j.width || source.height != j.height)
            throw Error(EIO, "source/metadata dimensions differ");
        for (auto &t : j.tiles) {
            for (auto &a : t.attempts)
                if (a.outcome == "RUNNING") {
                    a.outcome = a.start.boot_id.empty()               ? "LEGACY_RESTART"
                                : a.start.boot_id == kernel_boot_id() ? "SERVER_RESTART"
                                                                      : "HOST_REBOOT";
                    // The actual end was not checkpointed; recovery time is not an execution end.
                    a.end = {};
                    ++t.retries;
                }
            if (fs.exists(tilepath(j.id, t.id))) {
                try {
                    (void)unpack_tile(fs.read(tilepath(j.id, t.id)), t.rect);
                    t.state = TileState::COMPLETED;
                    ++j.done;
                } catch (const Error &) {
                    fs.remove(tilepath(j.id, t.id));
                }
            }
        }
        if (j.status != "FAILED") {
            if (j.done == j.tiles.size())
                finish(j);
            else {
                j.status = "RUNNING";
                j.completed = {};
                sources.emplace(j.id, std::move(source));
                for (auto &t : j.tiles)
                    if (t.state != TileState::COMPLETED)
                        scheduler.push(j.id, t.id, j.high, now_ms());
                save(j);
            }
        }
        event("JOB_RECOVERED", j.id);
        jobs.emplace(j.id, std::move(j));
    }
}
void Server::finish(Job &j) {
    Image out{j.width, j.height, Bytes(size_t(j.width) * j.height * 3)};
    for (auto &t : j.tiles) {
        auto im = unpack_tile(fs.read(tilepath(j.id, t.id)), t.rect);
        for (uint32_t y = 0; y < t.rect.h; ++y)
            std::copy_n(im.pixels.begin() + size_t(y) * t.rect.w * 3, t.rect.w * 3,
                        out.pixels.begin() + (size_t(t.rect.y + y) * j.width + t.rect.x) * 3);
    }
    Bytes encoded = encode_bmp(out);
    std::string final = base(j.id) + "/final.bmp";
    bool write_final = !fs.exists(final) || fs.read(final) != encoded;
    const bool already_complete = j.status == "COMPLETED";
    if (!already_complete)
        j.completed = record_time();
    j.status = "COMPLETED";
    if (write_final) {
        auto s = metadata(j);
        fs.put_many(
            {{final, std::move(encoded)}, {base(j.id) + "/job.meta", Bytes(s.begin(), s.end())}});
    } else if (!already_complete)
        save(j);
    sources.erase(j.id);
    scheduler.erase(j.id);
    event("JOB_COMPLETED", j.id);
}
void Server::spawn(size_t index) {
    Slot &w = workers[index];
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair) < 0)
        throw Error(errno, "socketpair failed");
    int shm = -1;
    uint8_t *mapping = nullptr;
    if (cfg.ipc == "shm") {
        shm = int(syscall(SYS_memfd_create, "oslab-worker", 0));
        if (shm < 0 || ftruncate(shm, SHM_BYTES * 2) < 0) {
            close(pair[0]);
            close(pair[1]);
            if (shm >= 0)
                close(shm);
            throw Error(errno, "shared memory allocation failed");
        }
        void *m = mmap(nullptr, SHM_BYTES * 2, PROT_READ | PROT_WRITE, MAP_SHARED, shm, 0);
        if (m == MAP_FAILED) {
            close(pair[0]);
            close(pair[1]);
            close(shm);
            throw Error(errno, "shared memory mapping failed");
        }
        mapping = static_cast<uint8_t *>(m);
        fcntl(shm, F_SETFD, FD_CLOEXEC);
    }
    int child_socket = fcntl(pair[1], F_DUPFD_CLOEXEC, 100),
        child_shm = shm < 0 ? -1 : fcntl(shm, F_DUPFD_CLOEXEC, 101);
    pid_t parent = getpid();
    if (child_socket < 0 || (shm >= 0 && child_shm < 0)) {
        close(pair[0]);
        close(pair[1]);
        if (child_socket >= 0)
            close(child_socket);
        if (shm >= 0) {
            close(shm);
            munmap(mapping, SHM_BYTES * 2);
        }
        throw Error(errno, "worker descriptor setup failed");
    }
    pid_t pid = fork();
    if (pid == 0) {
        if (prctl(PR_SET_PDEATHSIG, SIGKILL) < 0 || getppid() != parent)
            _exit(120);
        if (dup2(child_socket, 3) < 0 || (child_shm >= 0 && dup2(child_shm, 4) < 0))
            _exit(121);
        if (child_shm < 0)
            close(4);
        syscall(SYS_close_range, 5u, ~0u, 0u);
        const char *args[] = {executable.c_str(), "--worker", "3", child_shm >= 0 ? "4" : "-1",
                              nullptr};
        execv(executable.c_str(), const_cast<char *const *>(args));
        _exit(122);
    }
    close(child_socket);
    if (child_shm >= 0)
        close(child_shm);
    close(pair[1]);
    if (pid < 0) {
        close(pair[0]);
        if (shm >= 0) {
            close(shm);
            munmap(mapping, SHM_BYTES * 2);
        }
        throw Error(errno, "fork worker failed");
    }
    fcntl(pair[0], F_SETFL, fcntl(pair[0], F_GETFL) | O_NONBLOCK);
    w = Slot{};
    w.pid = pid;
    w.fd = pair[0];
    w.shared_fd = shm;
    w.shared = mapping;
    event("WORKER_STARTED", 0, 0, 0, pid);
}
void Server::reap() {
    for (;;) {
        int status = 0;
        pid_t pid = waitpid(-1, &status, WNOHANG);
        if (pid == 0)
            break;
        if (pid < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        for (size_t i = 0; i < workers.size(); ++i) {
            auto &w = workers[i];
            if (w.pid != pid)
                continue;
            std::string reason =
                w.failure.empty()
                    ? (WIFSIGNALED(status) ? "SIGNAL_" + std::to_string(WTERMSIG(status))
                                           : "EXIT_" + std::to_string(WEXITSTATUS(status)))
                    : w.failure;
            if (w.busy) {
                auto found = jobs.find(w.task.job);
                if (found != jobs.end()) {
                    auto &j = found->second;
                    auto &t = j.tiles.at(w.task.tile);
                    t.active.erase(w.attempt);
                    for (auto &a : t.attempts)
                        if (a.id == w.attempt && a.outcome == "RUNNING") {
                            a.end = record_time();
                            a.outcome = reason;
                        }
                    event("WORKER_EXIT_" + reason, j.id, t.id, w.attempt, pid);
                    if (t.state != TileState::COMPLETED && j.status == "RUNNING") {
                        ++t.retries;
                        if (t.retries > 20)
                            fail(j, "tile exceeded 20 recovery attempts");
                        else if (t.active.empty()) {
                            t.state = TileState::WAITING;
                            scheduler.push(j.id, t.id, j.high, now_ms());
                            event("REQUEUED", j.id, t.id, w.attempt, pid);
                        }
                    }
                    try {
                        save(j);
                    } catch (const Error &e) {
                        fail(j, e.what());
                    }
                }
            }
            close(w.fd);
            if (w.shared)
                munmap(w.shared, SHM_BYTES * 2);
            if (w.shared_fd >= 0)
                close(w.shared_fd);
            w = Slot{};
            if (!stopping)
                spawn(i);
            break;
        }
    }
}
void Server::assign(Slot &w, Job &j, Tile &t, bool speculative) {
    auto source = sources.find(j.id);
    if (source == sources.end())
        throw Error(EIO, "missing running source image");
    uint32_t radius = j.operation == Operation::BLUR ? 2 : 0;
    Image in = halo(source->second, t.rect, radius);
    if (t.attempts.size() >= MAX_TILE_ATTEMPTS)
        throw Error(EIO, "tile attempt history budget exhausted");
    t.next_attempt = std::max(t.next_attempt, attempt_epoch << 16);
    if ((t.next_attempt & 65535) == 65535)
        throw Error(EOVERFLOW, "tile attempt counter exhausted");
    w.busy = true;
    w.task = {j.id, t.id, j.high, now_ms(), 0};
    w.attempt = ++t.next_attempt;
    w.started = now_ms();
    t.state = TileState::RUNNING;
    t.active.insert(w.attempt);
    t.attempts.push_back({w.attempt, w.pid, record_time(), {}, "RUNNING"});
    event(speculative ? "SPECULATIVE_DISPATCH" : "DISPATCH", j.id, t.id, w.attempt, w.pid);
    Frame f;
    f.job = j.id;
    f.tile = t.id;
    f.attempt = w.attempt;
    f.operation = uint32_t(j.operation);
    f.width = t.rect.w;
    f.height = t.rect.h;
    f.radius = radius;
    f.delay_ms = cfg.delay_ms;
    f.length = in.pixels.size();
    f.checksum = crc32(in.pixels.data(), in.pixels.size());
    f.shared = w.shared ? 1 : 0;
    w.tx.resize(sizeof(f) + (w.shared ? 0 : in.pixels.size()));
    std::memcpy(w.tx.data(), &f, sizeof(f));
    if (w.shared)
        std::memcpy(w.shared, in.pixels.data(), in.pixels.size());
    else
        std::memcpy(w.tx.data() + sizeof(f), in.pixels.data(), in.pixels.size());
    w.sent = 0;
    w.rx.clear();
}
void Server::dispatch() {
    for (auto &w : workers)
        if (!w.busy && !w.dying && w.pid > 0) {
            Ready r;
            while (scheduler.pop(r, now_ms())) {
                auto it = jobs.find(r.job);
                if (it == jobs.end() || it->second.status != "RUNNING")
                    continue;
                auto &j = it->second;
                auto &t = j.tiles.at(r.tile);
                if (t.state != TileState::WAITING)
                    continue;
                try {
                    assign(w, j, t);
                    if (r.aged)
                        event("AGING_DISPATCH", j.id, t.id, w.attempt, w.pid);
                } catch (const Error &e) {
                    fail(j, e.what());
                }
                break;
            }
        }
}
void Server::tick() {
    uint64_t now = now_ms();
    for (auto &w : workers)
        if (w.busy && !w.dying && !w.ready && now - w.started >= cfg.timeout_ms)
            terminate(w, "TIMEOUT");
    if (cfg.speculative && scheduler.entries().empty())
        for (auto &idle : workers)
            if (!idle.busy && !idle.dying) {
                bool assigned = false;
                for (auto &candidate : workers) {
                    if (!candidate.busy || candidate.dying || candidate.ready ||
                        now - candidate.started < cfg.timeout_ms / 2)
                        continue;
                    auto &j = jobs.at(candidate.task.job);
                    auto &t = j.tiles.at(candidate.task.tile);
                    if (j.status == "RUNNING" && t.state == TileState::RUNNING &&
                        t.active.size() == 1) {
                        try {
                            assign(idle, j, t, true);
                        } catch (const Error &e) {
                            fail(j, e.what());
                        }
                        assigned = true;
                        break;
                    }
                }
                if (!assigned)
                    break;
            }
}
void Server::result(Slot &w, const Frame &f, const Bytes &bytes) {
    auto &j = jobs.at(w.task.job);
    auto &t = j.tiles.at(w.task.tile);
    if (f.job != j.id || f.tile != t.id || f.attempt != w.attempt || f.width != t.rect.w ||
        f.height != t.rect.h || f.operation != uint32_t(j.operation) ||
        bytes.size() != size_t(t.rect.w) * t.rect.h * 3 ||
        f.checksum != crc32(bytes.data(), bytes.size())) {
        terminate(w, "INVALID_RESULT");
        return;
    }
    if (j.status != "RUNNING" || t.state == TileState::COMPLETED || !t.active.count(f.attempt)) {
        w.busy = false;
        w.rx.clear();
        w.tx.clear();
        return;
    }
    if (w.ready)
        return;
    w.ready = true;
    if (pending_results.empty())
        commit_deadline = now_ms() + cfg.commit_wait_ms;
    pending_results.push_back({j.id, t.id, f.attempt, w.pid, bytes});
}
void Server::flush_results(bool force) {
    if (pending_results.empty())
        return;
    const size_t limit = std::min(cfg.group_tiles, cfg.workers);
    if (!force && pending_results.size() < limit && now_ms() < commit_deadline)
        return;
    std::map<uint64_t, std::vector<TileResult>> groups;
    for (auto &r : pending_results)
        groups[r.job].push_back(std::move(r));
    pending_results.clear();
    for (auto &group : groups) {
        auto &j = jobs.at(group.first);
        Job previous = j;
        std::vector<std::pair<std::string, Bytes>> files;
        std::vector<Slot *> winners;
        try {
            for (auto &r : group.second) {
                auto w = std::find_if(workers.begin(), workers.end(),
                                      [&](const Slot &slot) { return slot.pid == r.pid; });
                if (w == workers.end() || w->dying || !w->busy || !w->ready ||
                    w->attempt != r.attempt)
                    continue;
                auto &t = j.tiles.at(r.tile);
                if (j.status != "RUNNING" || t.state == TileState::COMPLETED ||
                    !t.active.count(r.attempt)) {
                    terminate(*w, "SUPERSEDED");
                    continue;
                }
                t.state = TileState::COMPLETED;
                ++j.done;
                t.active.erase(r.attempt);
                for (auto &a : t.attempts)
                    if (a.id == r.attempt) {
                        a.end = record_time();
                        a.outcome = "COMMITTED";
                    }
                files.push_back(
                    {tilepath(j.id, t.id), pack_tile({t.rect.w, t.rect.h, std::move(r.pixels)})});
                winners.push_back(&*w);
            }
            if (winners.empty())
                continue;
            auto checkpoint = metadata(j);
            files.push_back(
                {base(j.id) + "/job.meta", Bytes(checkpoint.begin(), checkpoint.end())});
            fs.put_many(files);
        } catch (const Error &e) {
            j = std::move(previous);
            fail(j, e.what());
            continue;
        }
        ++result_batches;
        max_result_batch = std::max(max_result_batch, winners.size());
        for (auto *w : winners) {
            event("COMMITTED", j.id, w->task.tile, w->attempt, w->pid);
            w->busy = false;
            w->ready = false;
            w->rx.clear();
            w->tx.clear();
            w->sent = 0;
            for (auto &other : workers)
                if (other.busy && other.task.job == j.id && other.task.tile == w->task.tile)
                    terminate(other, "SUPERSEDED");
        }
        if (j.done == j.tiles.size())
            try {
                finish(j);
            } catch (const Error &e) {
                fail(j, e.what());
            }
    }
}

void Server::worker_io(Slot &w, short flags) {
    if (w.dying)
        return;
    if (w.ready) {
        if (flags & (POLLIN | POLLHUP | POLLERR | POLLNVAL))
            terminate(w, "EXCESS_RESULT_BYTES");
        return;
    }
    if ((flags & POLLOUT) && w.sent < w.tx.size()) {
        ssize_t n = send(w.fd, w.tx.data() + w.sent, w.tx.size() - w.sent, MSG_NOSIGNAL);
        if (n > 0)
            w.sent += size_t(n);
        else if (n < 0 && errno != EAGAIN && errno != EINTR)
            terminate(w, "IPC_WRITE_ERROR");
    }
    if (flags & POLLIN) {
        uint8_t buf[65536];
        for (;;) {
            ssize_t n = recv(w.fd, buf, sizeof(buf), 0);
            if (n > 0) {
                w.rx.insert(w.rx.end(), buf, buf + n);
                if (w.rx.size() > SHM_BYTES + sizeof(Frame)) {
                    terminate(w, "OVERSIZED_RESULT");
                    break;
                }
            } else {
                if (n == 0)
                    terminate(w, "IPC_EOF");
                else if (errno != EAGAIN && errno != EINTR)
                    terminate(w, "IPC_READ_ERROR");
                break;
            }
        }
        if (!w.dying && w.rx.size() >= sizeof(Frame)) {
            Frame f;
            std::memcpy(&f, w.rx.data(), sizeof(f));
            if (!w.busy || f.magic != FRAME_MAGIC || f.version != PROTOCOL_VERSION ||
                f.type != uint32_t(Message::RESULT) || f.length > SHM_BYTES ||
                f.shared != uint32_t(w.shared != nullptr)) {
                terminate(w, "INVALID_FRAME");
                return;
            }
            size_t wanted = sizeof(f) + (w.shared ? 0 : f.length);
            if (w.rx.size() == wanted) {
                Bytes payload(f.length);
                if (w.shared)
                    std::memcpy(payload.data(), w.shared + SHM_BYTES, payload.size());
                else
                    std::copy(w.rx.begin() + sizeof(f), w.rx.end(), payload.begin());
                result(w, f, payload);
            } else if (w.rx.size() > wanted)
                terminate(w, "EXCESS_RESULT_BYTES");
        }
    }
    if (flags & (POLLERR | POLLHUP | POLLNVAL))
        terminate(w, "IPC_CLOSED");
}
void Server::shutdown() {
    stopping = true;
    for (auto &c : connections)
        if (c.fd >= 0)
            close(c.fd);
    connections.clear();
    for (auto &w : workers) {
        if (w.busy && w.pid > 0)
            kill(w.pid, SIGKILL);
        if (w.fd >= 0) {
            close(w.fd);
            w.fd = -1;
        }
    }
    for (auto &w : workers) {
        if (w.pid > 0) {
            int status = 0;
            uint64_t deadline = now_ms() + 1000;
            pid_t ended = 0;
            while (now_ms() < deadline) {
                ended = waitpid(w.pid, &status, WNOHANG);
                if (ended == w.pid || (ended < 0 && errno == ECHILD))
                    break;
                usleep(10000);
            }
            if (ended == 0) {
                kill(w.pid, SIGKILL);
                while (waitpid(w.pid, &status, 0) < 0 && errno == EINTR) {
                }
            }
        }
        if (w.shared)
            munmap(w.shared, SHM_BYTES * 2);
        if (w.shared_fd >= 0)
            close(w.shared_fd);
        w = Slot{};
    }
    if (listener >= 0) {
        close(listener);
        listener = -1;
    }
    if (signals >= 0) {
        close(signals);
        signals = -1;
    }
}
void Server::reply(Connection &c, int code, const Bytes &body, const std::string &type,
                   const std::string &extra) {
    std::string phrase = code == 200   ? "OK"
                         : code == 201 ? "Created"
                         : code == 400 ? "Bad Request"
                         : code == 401 ? "Unauthorized"
                         : code == 403 ? "Forbidden"
                         : code == 404 ? "Not Found"
                         : code == 409 ? "Conflict"
                         : code == 413 ? "Payload Too Large"
                         : code == 507 ? "Insufficient Storage"
                                       : "Error";
    std::string header =
        "HTTP/1.1 " + std::to_string(code) + " " + phrase + "\r\nContent-Type: " + type +
        "\r\nContent-Length: " + std::to_string(body.size()) +
        "\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: "
        "nosniff\r\nContent-Security-Policy: default-src 'self'; img-src 'self' blob: data:; "
        "style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors "
        "'none'\r\n" +
        extra + "\r\n";
    c.output.assign(header.begin(), header.end());
    c.output.insert(c.output.end(), body.begin(), body.end());
    c.input.clear();
    c.sent = 0;
}
std::string Server::user(const Request &r) {
    std::string token;
    auto auth = r.headers.find("authorization");
    if (auth != r.headers.end() && auth->second.rfind("Bearer ", 0) == 0)
        token = auth->second.substr(7);
    else {
        auto cookie = r.headers.find("cookie");
        if (cookie != r.headers.end()) {
            std::istringstream s(cookie->second);
            std::string part;
            while (std::getline(s, part, ';')) {
                part = trim(part);
                if (part.rfind("session=", 0) == 0)
                    token = part.substr(8);
            }
        }
    }
    auto it = sessions.find(token);
    if (it == sessions.end() || it->second.expires < now_ms())
        throw Error(401, "sign in required");
    return it->second.user;
}
std::string Server::state(const std::string &u) {
    std::ostringstream out;
    out << "{\"user\":" << json_quote(u) << ",\"admin\":" << (u == "admin" ? "true" : "false")
        << ",\"now\":" << unix_ms() << ",\"monotonic_now\":" << now_ms()
        << ",\"boot_id\":" << json_quote(kernel_boot_id())
        << ",\"timestamp_clock\":\"unix_ms\",\"policy\":"
        << json_quote(policy_name(scheduler.policy)) << ",\"delay\":" << cfg.delay_ms
        << ",\"ipc\":" << json_quote(cfg.ipc) << ",\"timeout\":" << cfg.timeout_ms
        << ",\"worker_count\":" << cfg.workers << ",\"port\":" << cfg.port
        << ",\"speculative\":" << (cfg.speculative ? "true" : "false")
        << (u == "admin" ? ",\"disk_path\":" + json_quote(cfg.image) +
                               ",\"web_root\":" + json_quote(cfg.web)
                         : "")
        << ",\"aging_ms\":" << scheduler.aging_ms << ",\"group_tiles\":" << cfg.group_tiles
        << ",\"commit_wait_ms\":" << cfg.commit_wait_ms << ",\"result_batches\":" << result_batches
        << ",\"max_result_batch\":" << max_result_batch
        << ",\"aging_dispatches\":" << scheduler.aging_dispatches << ",\"jobs\":[";
    bool first = true;
    for (const auto &kv : jobs) {
        const auto &j = kv.second;
        if (!allowed(u, j.id))
            continue;
        if (!first)
            out << ',';
        first = false;
        out << "{\"id\":" << j.id << ",\"owner\":" << json_quote(j.owner)
            << ",\"operation\":" << json_quote(operation_name(j.operation))
            << ",\"priority\":" << json_quote(j.high ? "high" : "normal")
            << ",\"width\":" << j.width << ",\"height\":" << j.height
            << ",\"submitted\":" << j.submitted.unix_ms << ",\"completed\":" << j.completed.unix_ms
            << ",\"submitted_monotonic\":" << j.submitted.monotonic_ms
            << ",\"completed_monotonic\":" << j.completed.monotonic_ms
            << ",\"submitted_boot_id\":" << json_quote(j.submitted.boot_id)
            << ",\"completed_boot_id\":" << json_quote(j.completed.boot_id)
            << ",\"duration_ms\":" << optional_duration(j.submitted, j.completed)
            << ",\"timing_status\":" << json_quote(timing_status(j.submitted, j.completed))
            << ",\"status\":" << json_quote(j.status) << ",\"error\":" << json_quote(j.error)
            << ",\"done\":" << j.done << ",\"total\":" << j.tiles.size() << ",\"tiles\":[";
        for (size_t k = 0; k < j.tiles.size(); ++k) {
            const auto &t = j.tiles[k];
            if (k)
                out << ',';
            out << "{\"id\":" << t.id << ",\"x\":" << t.rect.x << ",\"y\":" << t.rect.y
                << ",\"w\":" << t.rect.w << ",\"h\":" << t.rect.h << ",\"state\":"
                << json_quote(t.state == TileState::COMPLETED ? "COMPLETED"
                              : t.state == TileState::RUNNING ? "RUNNING"
                                                              : "WAITING")
                << ",\"retries\":" << t.retries << ",\"attempts\":[";
            for (size_t a = 0; a < t.attempts.size(); ++a) {
                auto &record = t.attempts[a];
                if (a)
                    out << ',';
                out << "{\"id\":" << record.id << ",\"pid\":" << record.pid
                    << ",\"start\":" << record.start.unix_ms << ",\"end\":" << record.end.unix_ms
                    << ",\"start_monotonic\":" << record.start.monotonic_ms
                    << ",\"end_monotonic\":" << record.end.monotonic_ms
                    << ",\"start_boot_id\":" << json_quote(record.start.boot_id)
                    << ",\"end_boot_id\":" << json_quote(record.end.boot_id)
                    << ",\"duration_ms\":" << optional_duration(record.start, record.end)
                    << ",\"timing_status\":" << json_quote(timing_status(record.start, record.end))
                    << ",\"outcome\":" << json_quote(record.outcome) << '}';
            }
            out << "]}";
        }
        out << "]}";
    }
    out << "],\"workers\":[";
    first = true;
    for (const auto &w : workers) {
        if (u != "admin" && (!w.busy || !allowed(u, w.task.job)))
            continue;
        if (!first)
            out << ',';
        first = false;
        out << "{\"pid\":" << w.pid << ",\"state\":"
            << json_quote(w.dying  ? "RECOVERING"
                          : w.busy ? "BUSY"
                                   : "IDLE")
            << ",\"job\":" << (w.busy ? w.task.job : 0)
            << ",\"tile\":" << (w.busy ? w.task.tile : 0)
            << ",\"attempt\":" << (w.busy ? w.attempt : 0) << '}';
    }
    out << "],\"queue\":[";
    first = true;
    for (const auto &r : scheduler.entries()) {
        if (!allowed(u, r.job))
            continue;
        if (!first)
            out << ',';
        first = false;
        out << "{\"job\":" << r.job << ",\"tile\":" << r.tile
            << ",\"priority\":" << json_quote(r.high ? "high" : "normal")
            << ",\"queued\":" << r.queued
            << ",\"queued_clock\":\"monotonic_ms\",\"sequence\":" << r.sequence << '}';
    }
    out << "],\"events\":[";
    first = true;
    for (const auto &e : events) {
        if (u != "admin" && !allowed(u, e.job))
            continue;
        if (!first)
            out << ',';
        first = false;
        out << "{\"sequence\":" << e.seq << ",\"time\":" << e.time << ",\"job\":" << e.job
            << ",\"tile\":" << e.tile << ",\"attempt\":" << e.attempt << ",\"pid\":" << e.pid
            << ",\"action\":" << json_quote(e.action) << '}';
    }
    auto f = fs.stats();
    out << "],\"fs\":{\"total\":" << f.total_blocks << ",\"free\":" << f.free_blocks
        << ",\"inodes\":" << f.used_inodes << ",\"cache\":" << f.cache.capacity
        << ",\"hits\":" << f.cache.hits << ",\"misses\":" << f.cache.misses
        << ",\"reserve\":" << f.reserve_blocks << ",\"cache_free\":" << f.cache.free_cached
        << ",\"cache_dirty\":" << f.cache.dirty << ",\"transactions\":" << f.transactions
        << ",\"journal_records\":" << f.journal_records << ",\"sync_calls\":" << f.sync_calls
        << ",\"needs_remount\":" << (f.needs_remount ? "true" : "false") << "}}";
    return out.str();
}
void Server::submit(Connection &c, const Request &r, const std::string &u) {
    size_t active = 0, memory = 0;
    for (const auto &j : jobs)
        if (j.second.status == "RUNNING")
            ++active;
    for (const auto &source : sources)
        memory += source.second.pixels.size();
    if (active >= 16 || memory + r.body.size() > 192 * 1024 * 1024)
        throw Error(409, "too many active jobs; wait for completion");
    std::string opname = r.query.count("op") ? r.query.at("op") : "gray",
                priority = r.query.count("priority") ? r.query.at("priority") : "normal";
    if (priority != "normal" && priority != "high")
        throw Error(EINVAL, "priority must be normal or high");
    auto op = parse_operation(opname);
    Image im = decode_image(r.body);
    if (memory + im.pixels.size() > 192 * 1024 * 1024)
        throw Error(409, "decoded image exceeds active-source memory budget");
    Job j;
    j.id = next_job;
    j.owner = u;
    j.operation = op;
    j.high = priority == "high";
    j.width = im.width;
    j.height = im.height;
    j.submitted = record_time();
    j.tiles = partition(j.width, j.height);
    admit(j);
    uint64_t after_id = next_job + 1;
    Bytes counter(8);
    std::memcpy(counter.data(), &after_id, 8);
    std::string path = base(j.id);
    try {
        fs.mkdirs(path + "/tiles");
        auto checkpoint = metadata(j);
        fs.put_many({{path + "/source.ppm", encode_ppm(im)},
                     {path + "/job.meta", Bytes(checkpoint.begin(), checkpoint.end())},
                     {"/nextid", counter}});
    } catch (...) {
        try {
            if (fs.exists(path + "/job.meta"))
                fs.remove(path + "/job.meta");
            if (fs.exists(path + "/source.ppm"))
                fs.remove(path + "/source.ppm");
            if (fs.exists(path + "/tiles"))
                fs.remove(path + "/tiles");
            if (fs.exists(path))
                fs.remove(path);
        } catch (const std::exception &cleanup_error) {
            event("SUBMIT_CLEANUP_ERROR", j.id);
            std::cerr << "job " << j.id << " submission cleanup: " << cleanup_error.what() << '\n';
        }
        throw;
    }
    next_job = after_id;
    for (auto &t : j.tiles) {
        scheduler.push(j.id, t.id, j.high, j.submitted.monotonic_ms);
    }
    sources.emplace(j.id, std::move(im));
    jobs.emplace(j.id, std::move(j));
    event("JOB_SUBMITTED", next_job - 1);
    json(c, 201, "{\"job\":" + std::to_string(next_job - 1) + "}");
}
void Server::route(Connection &c, const Request &r) {
    if (r.path == "/api/health" && r.method == "GET") {
        bool healthy = !fs.stats().needs_remount;
        json(c, healthy ? 200 : 503,
             "{\"ready\":" + std::string(healthy ? "true" : "false") +
                 ",\"workers\":" + std::to_string(workers.size()) +
                 ",\"needs_remount\":" + (healthy ? "false" : "true") + "}");
        return;
    }
    if (fs.stats().needs_remount && r.path.rfind("/api/", 0) == 0 && r.path != "/api/state")
        throw Error(503, "storage unavailable; stop and restart the server to recover the journal");
    if (r.path == "/api/login" && r.method == "POST") {
        auto form = parameters(std::string(r.body.begin(), r.body.end()));
        std::string u = form["user"], pw = form["password"];
        Bytes data = fs.read("/users.dat");
        std::istringstream in(std::string(data.begin(), data.end()));
        std::string name, password, role;
        bool valid = false;
        while (in >> name >> password >> role)
            if (u == name && pw == password)
                valid = true;
        if (!valid)
            throw Error(403, "incorrect demo username or password");
        if (sessions.size() >= 256) {
            for (auto it = sessions.begin(); it != sessions.end();)
                if (it->second.expires < now_ms())
                    it = sessions.erase(it);
                else
                    ++it;
            if (sessions.size() >= 256)
                throw Error(409, "session limit reached");
        }
        std::array<uint8_t, 24> random{};
        size_t offset = 0;
        while (offset < random.size()) {
            ssize_t n = getrandom(random.data() + offset, random.size() - offset, 0);
            if (n < 0 && errno == EINTR)
                continue;
            if (n <= 0)
                throw Error(errno, "session entropy unavailable");
            offset += size_t(n);
        }
        std::string token;
        const char *hex = "0123456789abcdef";
        for (auto b : random) {
            token += hex[b >> 4];
            token += hex[b & 15];
        }
        sessions[token] = {u, now_ms() + 8 * 3600 * 1000};
        json(c, 200, "{\"user\":" + json_quote(u) + ",\"token\":" + json_quote(token) + "}",
             "Set-Cookie: session=" + token +
                 "; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800\r\n");
        return;
    }
    if (r.path.rfind("/api/", 0) != 0) {
        if (r.method != "GET")
            throw Error(405, "method not allowed");
        std::string name = r.path == "/"            ? "index.html"
                           : r.path == "/app.js"    ? "app.js"
                           : r.path == "/style.css" ? "style.css"
                           : r.path == "/runtime.js" ? "runtime.js"
                           : r.path == "/runtime.css" ? "runtime.css"
                                                    : "";
        if (name.empty())
            throw Error(404, "page not found");
        reply(c, 200, host_read(cfg.web + "/" + name),
              name == "index.html" ? "text/html; charset=utf-8"
              : name == "app.js" || name == "runtime.js" ? "text/javascript; charset=utf-8"
                                   : "text/css; charset=utf-8");
        return;
    }
    std::string u = user(r);
    if (r.path == "/api/state" && r.method == "GET") {
        json(c, 200, state(u));
        return;
    }
    if (r.path == "/api/jobs" && r.method == "POST") {
        submit(c, r, u);
        return;
    }
    if (r.path == "/api/jobs/delete" && r.method == "POST") {
        if (!r.query.count("job"))
            throw Error(EINVAL, "job ID required");
        uint64_t id = integer(r.query.at("job"));
        if (!allowed(u, id))
            throw Error(403, "job access denied");
        if (jobs.at(id).status == "RUNNING" ||
            std::any_of(workers.begin(), workers.end(),
                        [&](const Slot &w) { return w.busy && w.task.job == id; }))
            throw Error(409, "wait for this job and its workers to stop before deleting");
        fs.remove_tree(base(id));
        scheduler.erase(id);
        sources.erase(id);
        jobs.erase(id);
        event("JOB_DELETED", id);
        json(c, 200, "{\"ok\":true}");
        return;
    }
    if ((r.path == "/api/result" || r.path == "/api/source" || r.path == "/api/tile") &&
        r.method == "GET") {
        if (!r.query.count("job")) {
            throw Error(EINVAL, "job ID required");
        }
        uint64_t id = integer(r.query.at("job"));
        if (!allowed(u, id))
            throw Error(403, "job access denied");
        auto &j = jobs.at(id);
        if (r.path == "/api/source") {
            reply(c, 200, encode_bmp(decode_image(fs.read(base(id) + "/source.ppm"))), "image/bmp");
            return;
        }
        if (r.path == "/api/result") {
            if (j.status != "COMPLETED")
                throw Error(409, "job has not completed");
            reply(c, 200, fs.read(base(id) + "/final.bmp"), "image/bmp",
                  "Content-Disposition: attachment; filename=job_" + std::to_string(id) +
                      ".bmp\r\n");
            return;
        }
        if (!r.query.count("tile")) {
            throw Error(EINVAL, "tile ID required");
        }
        uint64_t t = integer(r.query.at("tile"));
        if (t >= j.tiles.size() || j.tiles[t].state != TileState::COMPLETED)
            throw Error(404, "tile not committed");
        reply(c, 200, encode_bmp(unpack_tile(fs.read(tilepath(id, uint32_t(t))), j.tiles[t].rect)),
              "image/bmp");
        return;
    }
    if (u != "admin")
        throw Error(403, "administrator access required");
    if (r.path == "/api/kill" && r.method == "POST") {
        if (!r.query.count("pid")) {
            throw Error(EINVAL, "worker PID required");
        }
        uint64_t pid = integer(r.query.at("pid"), INT32_MAX);
        for (auto &w : workers)
            if (uint64_t(w.pid) == pid && w.busy && !w.dying) {
                terminate(w, "ADMIN_KILL");
                json(c, 200, "{\"ok\":true}");
                return;
            }
        throw Error(409, "select a busy worker");
    }
    if (r.path == "/api/config" && r.method == "POST") {
        Policy policy = scheduler.policy;
        uint64_t aging = scheduler.aging_ms;
        uint32_t delay = cfg.delay_ms;
        size_t cache = fs.stats().cache.capacity;
        if (r.query.count("policy"))
            policy = parse_policy(r.query.at("policy"));
        if (r.query.count("aging_ms")) {
            aging = integer(r.query.at("aging_ms"), 600000);
            if (!aging)
                throw Error(EINVAL, "aging threshold must be positive");
        }
        if (r.query.count("delay"))
            delay = integer(r.query.at("delay"), 2000);
        if (delay + 100 >= cfg.timeout_ms)
            throw Error(EINVAL, "demo delay must leave watchdog margin");
        if (r.query.count("cache"))
            cache = integer(r.query.at("cache"), 4096);
        if (cache != fs.stats().cache.capacity)
            fs.cache_capacity(cache);
        scheduler.policy = policy;
        scheduler.aging_ms = aging;
        cfg.delay_ms = delay;
        event("CONFIG_CHANGED");
        json(c, 200, "{\"ok\":true}");
        return;
    }
    if (r.path == "/api/fs/check" && r.method == "GET") {
        json(c, 200, fs.check().json());
        return;
    }
    if (r.path == "/api/fs/xray" && r.method == "GET") {
        json(c, 200, fs.xray());
        return;
    }
    if (r.path == "/api/backup" && r.method == "POST") {
        fs.backup(cfg.image + ".bak");
        event("BACKUP_CREATED");
        json(c, 200, "{\"ok\":true}");
        return;
    }
    if (r.path == "/api/restore" && r.method == "POST") {
        for (const auto &j : jobs) {
            if (j.second.status == "RUNNING")
                throw Error(409, "wait for active jobs before restoring");
        }
        for (const auto &w : workers) {
            if (w.busy)
                throw Error(409, "wait for workers to become idle");
        }
        fs.restore(cfg.image + ".bak");
        recover();
        event("BACKUP_RESTORED");
        json(c, 200, "{\"ok\":true}");
        return;
    }
    throw Error(404, "endpoint not found");
}
void Server::client_io(Connection &c, short flags) {
    if ((flags & POLLIN) && c.output.empty()) {
        bool eof = false;
        uint8_t buf[65536];
        for (;;) {
            ssize_t n = recv(c.fd, buf, sizeof(buf), 0);
            if (n > 0) {
                c.input.insert(c.input.end(), buf, buf + n);
                size_t total = 0;
                for (const auto &other : connections)
                    total += other.input.size();
                if (c.input.size() > 80 * 1024 * 1024 || total > 192 * 1024 * 1024) {
                    json(c, 413, "{\"error\":\"upload limit exceeded\"}");
                    break;
                }
            } else {
                if (n == 0)
                    eof = true;
                else if (errno != EAGAIN && errno != EINTR)
                    eof = true;
                break;
            }
        }
        if (c.output.empty())
            try {
                const uint8_t marker[] = {'\r', '\n', '\r', '\n'};
                auto end = std::search(c.input.begin(), c.input.end(), std::begin(marker),
                                       std::end(marker));
                if (end == c.input.end()) {
                    if (c.input.size() > 8192)
                        throw Error(400, "request headers too large");
                    if (eof) {
                        close(c.fd);
                        c.fd = -1;
                    }
                    return;
                }
                size_t head = size_t(end - c.input.begin()) + 4;
                if (head > 8192)
                    throw Error(400, "request headers too large");
                std::string text(c.input.begin(), c.input.begin() + head);
                std::istringstream in(text);
                Request r;
                std::string target, version, line;
                in >> r.method >> target >> version;
                if (!in || (r.method != "GET" && r.method != "POST") || version != "HTTP/1.1" ||
                    target.empty() || target[0] != '/')
                    throw Error(400, "invalid HTTP request line");
                std::getline(in, line);
                while (std::getline(in, line)) {
                    if (line == "\r" || line.empty())
                        break;
                    auto colon = line.find(':');
                    if (colon == std::string::npos)
                        throw Error(400, "invalid HTTP header");
                    std::string key = lower(trim(line.substr(0, colon))),
                                value = trim(line.substr(colon + 1));
                    if (r.headers.count(key))
                        throw Error(400, "duplicate HTTP header");
                    r.headers.emplace(key, value);
                }
                if (r.headers.count("transfer-encoding")) {
                    throw Error(400, "chunked requests are not supported");
                }
                if (!r.headers.count("host")) {
                    throw Error(400, "Host header required");
                }
                size_t length = r.headers.count("content-length")
                                    ? integer(r.headers.at("content-length"), 80 * 1024 * 1024)
                                    : 0;
                if (r.method == "POST" && !r.headers.count("content-length"))
                    throw Error(400, "Content-Length required");
                if (c.input.size() < head + length) {
                    if (eof)
                        throw Error(400, "truncated request body");
                    return;
                }
                if (c.input.size() != head + length)
                    throw Error(400, "pipelined requests are not supported");
                auto q = target.find('?');
                r.path = url_decode(target.substr(0, q));
                if (q != std::string::npos)
                    r.query = parameters(target.substr(q + 1));
                r.body.assign(c.input.begin() + head, c.input.end());
                route(c, r);
            } catch (const Error &e) {
                int code = e.code >= 400 && e.code <= 599 ? e.code
                           : e.code == ENOSPC             ? 507
                           : e.code == ENOENT             ? 404
                           : e.code == EBUSY              ? 409
                           : e.code == EACCES             ? 403
                           : e.code == EINVAL             ? 400
                                                          : 500;
                json(c, code, "{\"error\":" + json_quote(e.what()) + "}");
            } catch (const std::exception &e) {
                json(c, 500, "{\"error\":" + json_quote(e.what()) + "}");
            }
    }
    if ((flags & POLLOUT) && !c.output.empty()) {
        ssize_t n = send(c.fd, c.output.data() + c.sent, c.output.size() - c.sent, MSG_NOSIGNAL);
        if (n > 0) {
            c.sent += size_t(n);
            if (c.sent == c.output.size()) {
                close(c.fd);
                c.fd = -1;
            }
        } else if (n < 0 && errno != EAGAIN && errno != EINTR) {
            close(c.fd);
            c.fd = -1;
        }
    }
    if (c.fd >= 0 && ((flags & (POLLERR | POLLNVAL)) || now_ms() - c.opened > 30000)) {
        close(c.fd);
        c.fd = -1;
    }
}
int Server::run() {
    signal(SIGPIPE, SIG_IGN);
    sigset_t mask;
    sigemptyset(&mask);
    sigaddset(&mask, SIGCHLD);
    sigaddset(&mask, SIGTERM);
    sigaddset(&mask, SIGINT);
    if (sigprocmask(SIG_BLOCK, &mask, nullptr) < 0)
        throw Error(errno, "signal mask failed");
    signals = signalfd(-1, &mask, SFD_NONBLOCK | SFD_CLOEXEC);
    if (signals < 0)
        throw Error(errno, "signalfd failed");
    recover();
    workers.resize(cfg.workers);
    for (size_t i = 0; i < workers.size(); ++i)
        spawn(i);
    listener = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (listener < 0)
        throw Error(errno, "HTTP socket failed");
    int on = 1;
    setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(cfg.port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(listener, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) < 0 ||
        listen(listener, 64) < 0)
        throw Error(errno, "cannot listen on localhost port");
    std::cout << "LISTENING http://127.0.0.1:" << cfg.port << " workers=" << workers.size()
              << " ipc=" << cfg.ipc << std::endl;
    while (!stopping) {
        reap();
        if (!fs.stats().needs_remount) {
            dispatch();
            tick();
        }
        std::vector<pollfd> fds{{signals, POLLIN, 0}, {listener, POLLIN, 0}};
        std::vector<pid_t> poll_pids;
        for (const auto &w : workers) {
            fds.push_back({w.fd, short(POLLIN | (w.sent < w.tx.size() ? POLLOUT : 0)), 0});
            poll_pids.push_back(w.pid);
        }
        size_t clients = connections.size();
        for (const auto &c : connections)
            fds.push_back({c.fd, short(c.output.empty() ? POLLIN : POLLOUT), 0});
        uint64_t poll_now = now_ms();
        int wait_ms = pending_results.empty()
                          ? 100
                          : int(commit_deadline > poll_now ? commit_deadline - poll_now : 0);
        int n = poll(fds.data(), fds.size(), wait_ms);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            throw Error(errno, "poll failed");
        }
        if (fds[0].revents & POLLIN) {
            signalfd_siginfo info;
            while (read(signals, &info, sizeof(info)) == sizeof(info)) {
                if (info.ssi_signo == SIGTERM || info.ssi_signo == SIGINT)
                    stopping = true;
            }
            reap();
        }
        if (stopping)
            break;
        if (fds[1].revents & POLLIN) {
            for (;;) {
                int fd = accept4(listener, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
                if (fd < 0) {
                    if (errno == EINTR)
                        continue;
                    break;
                }
                if (connections.size() >= 64) {
                    close(fd);
                    continue;
                }
                Connection c;
                c.fd = fd;
                c.opened = now_ms();
                connections.push_back(std::move(c));
            }
        }
        for (size_t i = 0; i < workers.size(); ++i) {
            if (workers[i].fd == fds[2 + i].fd && workers[i].pid == poll_pids[i])
                worker_io(workers[i], fds[2 + i].revents);
            flush_results();
        }
        flush_results();
        for (size_t i = 0; i < clients; ++i)
            client_io(connections[i], fds[2 + workers.size() + i].revents);
        connections.erase(std::remove_if(connections.begin(), connections.end(),
                                         [](const Connection &c) { return c.fd < 0; }),
                          connections.end());
    }
    if (!fs.stats().needs_remount) {
        flush_results(true);
        if (!fs.stats().needs_remount) {
            for (const auto &entry : jobs)
                if (entry.second.status == "RUNNING")
                    save(entry.second);
            fs.sync();
        }
    }
    return 0;
}
} // namespace
int server_main(const Config &c, const std::string &exe) {
    Server server(c, exe);
    return server.run();
}
} // namespace oslab
