// Drive the v2 production decoder with one packet or a gap per 20 ms tick.
#include "a3_pingpong/pp_planner_input.hpp"
#include <iomanip>
#include <iostream>
#include <memory>

static int tick;
extern "C" int __real_clock_gettime(clockid_t, timespec*);
extern "C" int __wrap_clock_gettime(clockid_t id, timespec* ts) {
    if (id != CLOCK_REALTIME && id != CLOCK_MONOTONIC)
        return __real_clock_gettime(id, ts);
    ts->tv_sec = (id == CLOCK_REALTIME ? 1800000000 : 1000) + tick / 50;
    ts->tv_nsec = (tick % 50) * 20000000;
    return 0;
}

int main() {
    std::unique_ptr<a3_pingpong::PpRacketTargetInput> receiver;
    int size;
    std::cout << std::setprecision(17);
    while (std::cin >> tick >> size) {
        if (tick == 0) {
            receiver = std::make_unique<a3_pingpong::PpRacketTargetInput>(4, true);
            receiver->SetExpectedHomeEpoch(7);
        }
        std::vector<double> wire(size);
        for (auto& v : wire) if (!(std::cin >> v)) return 2;
        if (size) receiver->SetFromFlat(wire);
        auto s = receiver->Latest();
        std::cout << s.has_valid << ' ' << s.cmd.flight_id << ' ' << s.cmd.revision_id;
        for (int i=0; i<3; ++i) std::cout << ' ' << s.cmd.pos_w[i];
        for (int i=0; i<3; ++i) std::cout << ' ' << s.cmd.vel_w[i];
        std::cout << ' ' << s.control_time_to_strike_s << '\n';
    }
}
