#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec bash train_continuous.sh run_name=planner_scratch seed=0 \
  task.planner_bank="${PLANNER_BANK:?set absolute path to compiled replay}" \
  task.extra_probability=0 task.plane_shift=0 task.low_probability=0 task.edge_probability=0 \
  task.side_consistent=false 'task.side_bounds=[-0.58,-0.275,0.1]' \
  task.target_jitter_pos=0 task.target_jitter_vel=0 task.target_bias=0 \
  'task.target_updates.position_std=[0,0,0]' 'task.short_notice_probability=[0,0,0,0]' \
  num_envs=128 learn.batch=128 learn.wm_batch=128 buffer_steps=100 "$@"
