set -eu
P=../benchmark/hope_ws/src/hope_planner_cpp
L=$(realpath ../deps/usr/lib/x86_64-linux-gnu)
# Extend the camera replay with the effective spin actually used for each solve.
sed -e 's/auto cmd = racket.plan(strike/auto effective = strike; auto cmd = racket.plan(strike/' \
-e 's/if (adjusted.valid) cmd = adjusted;/if (adjusted.valid) { cmd = adjusted; effective = hp::return_spin::effective_target(strike,input); }/' \
-e 's/cmd.velocity.z() : nan});/cmd.velocity.z() : nan, effective.ball_spin_rad_s.x(), effective.ball_spin_rad_s.y(), effective.ball_spin_rad_s.z()});/' \
-e 's/out.size() \/ 17/out.size() \/ 20/' ../benchmark/hope_training/supermimic_hope/tools/real/commit_replay.cpp > replay_spin.cpp
g++ -O2 -std=c++20 -fopenmp -I"$P/include" -I../deps/usr/include/eigen3 -I../deps/usr/include replay_spin.cpp batch_physics_estimator.o spin_estimator.o trajectory_predictor.o racket_target_planner.o incoming_trajectory.o adaptive_flight_commit.o post_net_one_shot.o -L"$L" -Wl,-rpath,"$L" -lyaml-cpp -o replay_spin
