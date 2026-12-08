#include "scheduler.h"
#include <algorithm>
namespace oslab {
void Scheduler::push(uint64_t job, uint32_t tile, bool high, uint64_t now) {
    queue.push_back({job, tile, high, now, ++sequence});
}
bool Scheduler::pop(Ready &out, uint64_t now) {
    if (queue.empty())
        return false;
    auto first_high =
        std::find_if(queue.begin(), queue.end(), [](const Ready &r) { return r.high; });
    auto first_normal =
        std::find_if(queue.begin(), queue.end(), [](const Ready &r) { return !r.high; });
    auto it = queue.begin();
    if (policy == Policy::PRIORITY)
        it = first_high == queue.end() ? queue.begin() : first_high;
    else if (policy == Policy::AGING) {
        auto aged = std::find_if(queue.begin(), queue.end(), [&](const Ready &r) {
            return !r.high && now - r.queued >= aging_ms;
        });
        it = aged != queue.end() ? aged : (first_high == queue.end() ? queue.begin() : first_high);
    } else if (policy == Policy::FAIR) {
        if (high_streak >= 3 && first_normal != queue.end())
            it = first_normal;
        else
            it = first_high == queue.end() ? queue.begin() : first_high;
    }
    out = *it;
    out.aged = policy == Policy::AGING && !out.high && now - out.queued >= aging_ms &&
               first_high != queue.end();
    if (out.aged)
        ++aging_dispatches;
    queue.erase(it);
    high_streak = out.high ? high_streak + 1 : 0;
    return true;
}
void Scheduler::erase(uint64_t job) {
    queue.erase(
        std::remove_if(queue.begin(), queue.end(), [&](const Ready &r) { return r.job == job; }),
        queue.end());
}
void Scheduler::clear() {
    queue.clear();
    high_streak = 0;
    aging_dispatches = 0;
}
Policy parse_policy(const std::string &n) {
    if (n == "priority")
        return Policy::PRIORITY;
    if (n == "fcfs")
        return Policy::FCFS;
    if (n == "aging")
        return Policy::AGING;
    if (n == "fair")
        return Policy::FAIR;
    throw Error(22, "unknown scheduling policy");
}
const char *policy_name(Policy p) {
    switch (p) {
    case Policy::PRIORITY:
        return "priority";
    case Policy::FCFS:
        return "fcfs";
    case Policy::AGING:
        return "aging";
    case Policy::FAIR:
        return "fair";
    }
    return "invalid";
}
std::vector<Tile> partition(uint32_t w, uint32_t h) {
    std::vector<Tile> out;
    for (uint32_t y = 0; y < h; y += 128)
        for (uint32_t x = 0; x < w; x += 128) {
            Tile t;
            t.id = out.size();
            t.rect = {x, y, std::min(128u, w - x), std::min(128u, h - y)};
            out.push_back(std::move(t));
        }
    return out;
}
} // namespace oslab
