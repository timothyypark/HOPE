#!/usr/bin/env bash
# Run from the readiness root, no optimization.
set -euo pipefail
export PLANNER_BANK="$PWD/resolved80.npz" SUPERMIMIC_PYTHON="$PWD/trainer/bin/python" OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
T=src/hope_training/supermimic_hope
opts=(task.target_updates.freeze_before_s=0.0 seed=0 max_iterations=40000 save_interval=5000 out="$PWD/resolved80-scratch")
bash "$T/train_planner.sh" --preflight "${opts[@]}" >resolved80-preflight.json
bash "$T/train_planner.sh" --dry-run "${opts[@]}" >resolved80-config.json
"$SUPERMIMIC_PYTHON" "$T/tools/check_frozen_stream.py" resolved80-config.json | tee resolved80-frozen.log
