#!/usr/bin/env bash
# Only preflight, config resolution, and frozen inference. No training.
set -euo pipefail
T="$(cd "$(dirname "$0")" && pwd)"
cd "${1:?pass readiness directory}"
export SUPERMIMIC_PYTHON="$PWD/trainer/bin/python" OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
g++ -std=c++20 -O2 -I deps/usr/include/eigen3 \
    -I tracker/a3_deploy/a3_deploy_example/src/a3/a3_deploy_onnx_ref/include \
    "$T/replay_receiver.cpp" -Wl,--wrap=clock_gettime -o receiver-new
"$SUPERMIMIC_PYTHON" "$T/compile_weighted.py" .
for name in {open,weighted,wide,lateweight}{80,120}; do
    "$SUPERMIMIC_PYTHON" "$T/validate_stream.py" . "--$name" >"$name.log" 2>"$name.err"
done
for name in "${@:2}"; do
    export PLANNER_BANK="$PWD/$name.npz"
    bash "$T/../train_planner.sh" --preflight task.target_updates.freeze_before_s=0.0 >"$name-preflight.json"
    bash "$T/../train_planner.sh" --dry-run task.target_updates.freeze_before_s=0.0 >"$name-config.json"
    "$SUPERMIMIC_PYTHON" "$T/check_frozen_stream.py" "$name-config.json" | tee "$name-frozen.log"
done
