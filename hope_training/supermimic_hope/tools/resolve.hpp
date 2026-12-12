#pragma once
#include "hope_planner_cpp/racket_target_planner.hpp"
#include "hope_planner_cpp/return_physics_yaml.hpp"
#include <Eigen/Geometry>

// Offline only. The spin and velocity must belong to the accepted observation.
struct NativeSolve {
    using V = hope_planner_cpp::Vec3;
    hope_planner_cpp::BallPhysics ball;
    hope_planner_cpp::PlannerConfig config;
    std::array<double,3> spin{};
    NativeSolve(const std::string& path) {
        hope_planner_cpp::load_return_physics_yaml(path+"/return_physics.yaml",ball,config);
        hope_planner_cpp::load_ball_profile_yaml(path+"/ball_physics_ppq004_20261020.yaml",ball);
        config.max_predict_time_s=2.6;
        hope_planner_cpp::load_return_timing_yaml(path+"/model21800_hardware.yaml",config);
    }
    bool operator()(std::array<double,6>& goal,const std::array<double,3>& velocity,double dt, bool locked) {
        if (!locked) {
            const double h=std::clamp(dt,-.04,.04);
            for(int j=0;j<3;++j) goal[j]+=h*velocity[j];
            goal[2]-=4.905*h*h;
            return true;
        }
        if (std::abs(dt)<=1e-6) return true;
        if (std::abs(dt)>.040001) return false;
        const V home(.58,.4225,.76);
        V p=Eigen::Map<V>(goal.data())-home;
        V v=Eigen::Map<const V>(velocity.data());
        V w=Eigen::Map<const V>(spin.data());
        const auto acc=[&](const V& x)->V {
            return ball.gravity-ball.drag_k*x.norm()*x+ball.magnus_k*w.cross(x);
        };
        if (p.z()<=.020) return false;
        const double h=dt/8;
        for (int i=0;i<8;++i) {
            V a=acc(v), b=v+.5*h*a, c=v+.5*h*acc(b), d=v+h*acc(c);
            p+=h*(v+2*b+2*c+d)/6;
            v+=h*(a+2*acc(b)+2*acc(c)+acc(d))/6;
            if (p.z()<=.020) return false;
        }
        hope_planner_cpp::StrikeTarget strike;
        strike.valid=true;
        strike.ball_position=p;
        strike.ball_velocity=v;
        strike.ball_spin_rad_s=w;
        hope_planner_cpp::RacketTargetPlanner planner(ball,config,{});
        const auto cmd=planner.plan(strike,config.target_land,config.delta_t_flight);
        if (!cmd.valid || !cmd.velocity.allFinite()) return false;
        Eigen::Map<V>(goal.data())=p+home;
        Eigen::Map<V>(goal.data()+3)=cmd.velocity;
        return true;
    }
};
