// Replay a single incoming or outgoing ball. Move the robot clear of the table.
// The same 1 ms model, drag, Magnus and table-contact hooks run as in batch.
#include "physics.hpp"
#include <algorithm>
#include <cmath>
#include <memory>
extern "C" int track(const mjModel* m, const double* initial, double* out, int steps) {
    std::unique_ptr<mjData, decltype(&mj_deleteData)> d(mj_makeData(m), mj_deleteData);
    d->qpos[0] = -100;
    d->qpos[2] = 100;
    for (int s=1; s<gate3::kFlightSlots; ++s) {
        int j=gate3::SlotJoint(m,s);
        d->qpos[m->jnt_qposadr[j]]=100+s;
        d->qpos[m->jnt_qposadr[j]+2]=-10;
    }
    const int j=gate3::SlotJoint(m,0), q=m->jnt_qposadr[j], v=m->jnt_dofadr[j];
    std::copy_n(initial,3,d->qpos+q);
    d->qpos[q+3]=1;
    std::copy_n(initial+3,6,d->qvel+v);
    d->userdata[gate3::kShotId]=1;
    d->userdata[gate3::kActive]=1;
    mj_forward(m,d.get());
    BallPhysicsRuntime physics(m,d.get());
    for(int i=0;i<steps;i++,out+=11) {
        std::copy_n(d->qpos+q,3,out);
        std::copy_n(d->qvel+v,3,out+3);
        auto spin=gate3::WorldSpin(d.get(),q,v);
        std::copy_n(spin.begin(),3,out+6);
        out[9]=d->userdata[gate3::kTableContactCount];
        out[10]=d->userdata[gate3::kNetContactCount];
        if (d->userdata[gate3::kActive]<.5) return i+1;
        physics.ApplyGate3BallDrag(0);
        mj_step(m,d.get());
        physics.UpdateGate3BallContacts(0);
    }
    return steps;
}

extern "C" void impulse(const double *ball, const double *racket, double *out) {
    const auto vec=[](const double* p) { return gate3::Vec3{p[0],p[1],p[2]}; };
    auto struck=gate3::PredictPaddleContact(vec(ball+3),vec(racket+3),vec(racket+6),
                                           vec(ball+6),gate3::kBallRadius);
    for(int i=0;i<3;i++) {
        out[i]=racket[i]+(gate3::kBallRadius+.0001)*struck.oriented_normal[i];
        out[i+3]=struck.linear_velocity[i];
        out[i+6]=struck.angular_velocity[i];
    }
}
