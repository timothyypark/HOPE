#!/usr/bin/env bash
# Offline only. Run with the prepared readiness directory as argument.
set -euo pipefail
T="$(cd "$(dirname "$0")" && pwd)"
cd "${1:?pass local readiness root}"
PY="$PWD/trainer/bin/python"
g++ -std=c++20 -O2 -I deps/usr/include/eigen3 \
    -I tracker/a3_deploy/a3_deploy_example/src/a3/a3_deploy_onnx_ref/include \
    "$T/replay_receiver.cpp" -Wl,--wrap=clock_gettime -o receiver-new
"$PY" "$T/build_planner.py" bank shortening40.npz --ms 40 --shortening
for opt in continuous shortening; do
    "$PY" "$T/compare_v2.py" . "--$opt" 2>"$opt-probe.log" | tee "$opt-probe.json"
done
"$PY" "$T/validate_stream.py" . 2>stream_frames.log
"$PY" "$T/validate_stream.py" . --shortening 2>shortening.log
