#pragma once
#include "continuous_receiver.hpp"

// Offline filter after schema 4 acceptance. Ball velocity is extra replay metadata.
struct Weighted {
    ContinuousReceiver output{};
    std::array<double,2> scale{.003,.010};
    std::array<double,6> last{};
    bool valid = false;
    uint64_t seen = 0;

    template<class Solver>
    void step(const ContinuousReceiver& raw, double now, double clock, double multiplier, double below,
              const std::array<double,3>& velocity, double stamp, Solver&& solve) {
        bool fresh = raw.revision != seen;
        seen = raw.revision;
        if (!output.revision) { output = raw; return; }
        output.side = raw.side;
        const double lead = (output.deadline-now)*1000;
        if (!fresh || lead <= 0) { valid = false; return; }
        const double rate = std::clamp((lead-clock)/(200-clock),0.,1.);
        const double deadline=output.deadline+std::clamp(stamp-output.deadline,-.060*rate,.019*rate);
        auto goal = raw.target;
        if (!solve(goal,velocity,deadline-stamp,lead<=clock)) { valid=false; return; }
        output.deadline=deadline;
        output.revision=raw.revision;
        for (int i=0;i<2;++i) {
            double size=0, change=0;
            const double floor = i ? .010 : .003;
            for (int j=i*3;j<i*3+3;++j) {
                size += std::pow(goal[j]-output.target[j],2);
                change += std::pow(goal[j]-last[j],2);
            }
            size = std::sqrt(size);
            double w = std::min(1.,std::pow(multiplier*scale[i]/std::max(size,1e-10),2));
            if (!multiplier || lead>below || (valid && std::sqrt(change)<=floor)) w=1;
            scale[i] = std::max(floor,.8*scale[i]+.2*std::min(size,multiplier*scale[i]));
            for (int j=i*3;j<i*3+3;++j) output.target[j] += w*(goal[j]-output.target[j]);
        }
        last = goal;
        valid = true;
    }
};
