// Drive the v2 production decoder with one packet or a gap per 20 ms tick.
#include "a3_pingpong/pp_planner_input.hpp"
#include "weighted.hpp"
#ifdef NATIVE_SOLVE
#include "resolve.hpp"
#endif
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
    int lock = 0, multiplier = 0, below = 200;
    for (int ms : {80,120}) {
        for (std::string kind : {"open","weighted","wide","lateweight"}) {
            if (argc == 2 && "--"+kind+std::to_string(ms) == argv[1]) {
                lock = ms;
                multiplier = kind == "wide" ? 4 : kind == "open" ? 0 : 2;
                if (kind == "lateweight") below = 80;
            }
        }
    }
    Weighted filter;
    const bool shortening = argc == 2 && std::string(argv[1]) == "--shortening";
    bool continuous = lock || shortening || (argc == 2 && std::string(argv[1]) == "--continuous");
#ifdef NATIVE_SOLVE
    if (argc!=3 || std::string(argv[1])!="--resolved80") return 2;
    NativeSolve solve(argv[2]);
    lock=80; multiplier=2; below=80; continuous=true;
#else
    if (argc != 1 && !continuous) return 2;
    auto solve=[](auto& goal, const auto& velocity, double offset, bool) {
        const double dt=std::clamp(offset,-.04,.04);
        for (int j=0;j<3;++j) goal[j]+=velocity[j]*dt;
        goal[2]-=4.905*dt*dt;
        return true;
    };
#endif
    StreamContract contract{};
    ContinuousReceiver raw;
    if (continuous) contract.read(std::cin);
    std::unique_ptr<a3_pingpong::PpRacketTargetInput> receiver;
    int size;
    std::cout << std::setprecision(17);
    while (std::cin >> tick >> size) {
        if (tick == 0) {
            receiver = std::make_unique<a3_pingpong::PpRacketTargetInput>(4, true);
            receiver->SetExpectedHomeEpoch(7);
            raw = {};
            filter = {};
            if (continuous && !(std::cin >> raw.home_x)) return 2;
        }
        std::vector<double> wire(size);
        for (auto& v : wire) if (!(std::cin >> v)) return 2;
        if (size) receiver->SetFromFlat(wire);
        auto s = receiver->Latest();
        if (continuous) {
            const double now = tick * .02;
            raw.step(s, now, contract, shortening);
            if (lock) {
                std::array<double,3> velocity{};
                if (size) for (auto& v : velocity) if (!(std::cin >> v)) return 2;
#ifdef NATIVE_SOLVE
                if (size) for (auto& w : solve.spin) if (!(std::cin >> w)) return 2;
#endif
                filter.step(raw, now, lock, multiplier, below, velocity, now+s.control_time_to_strike_s, solve);
            }
            const auto& stream = lock ? filter.output : raw;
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
