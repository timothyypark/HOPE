#!/usr/bin/env bash
# ROOT/independent, after setup.sh and build.sh in README.md. No training.
set -euo pipefail
export PATH="$PWD/../trainer/bin:$PATH" OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
unset CONFIRM CONFIDENCE FOLLOWUP SOLVE
bash build_commit.sh
python fresh.py
python conditions.py
python build_resolved.py
python field.py
python actuator.py >actuator.json
bash parity.sh
(cd .. && bash independent/preflight.sh)
export OMP_NUM_THREADS=2
SOLVE=all python score_fresh.py
mv new_scores.csv allsolve.csv
python score_fresh.py
OMP_NUM_THREADS=4 python -c 'from fresh import generate; from conditions import stress; generate(True);stress("confirm_")'
python validate_sources.py
CONFIRM=1 python score_fresh.py
python summarize_validation.py
