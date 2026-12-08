#pragma once
#include "image.h"
#include <deque>
#include <set>
namespace oslab {
enum class TileState { WAITING, RUNNING, COMPLETED };
enum class Policy { PRIORITY, FCFS, AGING, FAIR };
struct Attempt {
    uint32_t id = 0;
    int pid = 0;
    TimePoint start, end;
    std::string outcome = "RUNNING";
};
struct Tile {
    Rect rect;
    TileState state = TileState::WAITING;
    uint32_t id = 0, retries = 0, next_attempt = 0;
    // Multiple active IDs permit speculative execution; first durable commit wins.
    std::set<uint32_t> active;
    std::vector<Attempt> attempts;
};
struct Job {
    uint64_t id = 0;
    TimePoint submitted, completed;
    std::string owner, status = "RUNNING", error;
    bool high = false;
    Operation operation = Operation::GRAY;
    uint32_t width = 0, height = 0, done = 0;
    std::vector<Tile> tiles;
};
struct Ready {
    uint64_t job = 0;
    uint32_t tile = 0;
    bool high = false;
    uint64_t queued = 0, sequence = 0;
    bool aged = false;
};
class Scheduler {
    std::deque<Ready> queue;
    uint64_t sequence = 0;
    unsigned high_streak = 0;

  public:
    Policy policy = Policy::PRIORITY;
    uint64_t aging_ms = 1000;
    uint64_t aging_dispatches = 0;
    void push(uint64_t job, uint32_t tile, bool high, uint64_t now);
    bool pop(Ready &out, uint64_t now);
    void erase(uint64_t job);
    void clear();
    const std::deque<Ready> &entries() const { return queue; }
};
Policy parse_policy(const std::string &name);
const char *policy_name(Policy policy);
std::vector<Tile> partition(uint32_t width, uint32_t height);
} // namespace oslab
