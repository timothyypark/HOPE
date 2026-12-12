#!/usr/bin/env bash
set -euo pipefail
python prepare.py
here=$PWD
root=$(realpath ..)
repo=$root/benchmark
runner=$repo/a3_deploy/a3_deploy_example/src/a3/a3_deploy_onnx_ref
planner=$repo/hope_ws/src/hope_planner_cpp
mj=$root/batch401/lib/python3.11/site-packages/mujoco
ort=$here/onnxruntime-linux-x64-1.19.2
lib=$root/deps/usr/lib/x86_64-linux-gnu
flags=(-std=c++20 -O2 -fPIC -pthread -I"$here/include" -I"$runner/include" -I"$planner/include" -I"$repo/a3_deploy/A3_MuJoCo_Sim/aimrt_mujoco_sim/src/module" -I"$mj/include" -I"$ort/include" -I"$root/deps/usr/include/eigen3" -I"$root/deps/usr/include")
objects=()
pids=()
for f in native_batch.cpp "$runner"/src/a3_deploy/{pp_humanlike_policy,pp_hybrid_lower_policy}.cpp "$planner"/src/{batch_physics_estimator,spin_estimator,trajectory_predictor,racket_target_planner,incoming_trajectory,adaptive_flight_commit,post_net_one_shot,schema2_packer}.cpp; do
  obj=$(basename "$f" .cpp).o
  objects+=("$obj")
  g++ "${flags[@]}" -c "$f" -o "$obj" &
  pids+=("$!")
  if (( ${#pids[@]} == 3 )); then
    for pid in "${pids[@]}"; do wait "$pid"; done
    pids=()
  fi
done
for pid in "${pids[@]}"; do wait "$pid"; done
g++ "${flags[@]}" -shared flight.cpp "$mj/libmujoco.so.4.0.1" -Wl,-rpath,"$mj" -o flight.so
g++ -shared -pthread "${objects[@]}" "$ort/lib/libonnxruntime.so" "$mj/libmujoco.so.4.0.1" -L"$lib" -lyaml-cpp -Wl,-rpath,"$lib:$ort/lib:$mj" -Wl,-z,defs -o native_batch.so
