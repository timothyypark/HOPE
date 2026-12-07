#!/usr/bin/env bash
# Fresh SuperMimic training using main's released recipe and continuous goals.
# Start with position refinements; choose later noise levels with preset=... .
# Checkpoint continuation is intentionally rejected by --from-scratch.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
exec bash train_ft48.sh \
  --from-scratch \
  preset=configs/continuous_targets/position.json \
  run_name=continuous_scratch_position \
  "$@"
