// Drive the v2 production decoder with one packet or a gap per 20 ms tick.
#include "a3_pingpong/pp_planner_input.hpp"
#include "continuous_receiver.hpp"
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

int main(int argc, char** argv) {
    const bool shortening = argc == 2 && std::string(argv[1]) == "--shortening";
    const bool continuous = shortening || (argc == 2 && std::string(argv[1]) == "--continuous");
    if (argc != 1 && !continuous) return 2;
    StreamContract contract{};
    ContinuousReceiver stream;
    if (continuous) contract.read(std::cin);
    std::unique_ptr<a3_pingpong::PpRacketTargetInput> receiver;
    int size;
    std::cout << std::setprecision(17);
    while (std::cin >> tick >> size) {
        if (tick == 0) {
            receiver = std::make_unique<a3_pingpong::PpRacketTargetInput>(4, true);
            receiver->SetExpectedHomeEpoch(7);
            stream = {};
            if (continuous && !(std::cin >> stream.home_x)) return 2;
        }
        std::vector<double> wire(size);
        for (auto& v : wire) if (!(std::cin >> v)) return 2;
        if (size) receiver->SetFromFlat(wire);
        auto s = receiver->Latest();
        if (continuous) {
            const double now = tick * .02;
            stream.step(s, now, contract, shortening);
            std::cout << bool(stream.revision) << ' ' << stream.flight << ' ' << stream.revision;
            for (double v : stream.target) std::cout << ' ' << v;
            std::cout << ' ' << (stream.revision ? stream.deadline - now : 0.) << ' ' << stream.side << '\n';
            continue;
        }
        std::cout << s.has_valid << ' ' << s.cmd.flight_id << ' ' << s.cmd.revision_id;
        for (int i=0; i<3; ++i) std::cout << ' ' << s.cmd.pos_w[i];
        for (int i=0; i<3; ++i) std::cout << ' ' << s.cmd.vel_w[i];
        std::cout << ' ' << s.control_time_to_strike_s << '\n';
    }
}
