#!/usr/bin/env bash
# Run inside an integration checkout at ROOT/src/hope_training/supermimic_hope.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$(realpath ../../..)
test "$(basename "$(realpath ../..)")" = src
export GIT_LFS_SKIP_SMUDGE=1
uv venv --python 3.11 "$root/trainer"
uv venv --python 3.11 "$root/evaluator"
for env in trainer evaluator; do
    uv pip install --python "$root/$env/bin/python" -r "docs/readiness/$env.txt"
done
git -C "$root/src" lfs pull --include='hope_training/whole_body_tracking/assets/wide_stroke_v26_urdf2_plane058_20261110/*,hope_training/supermimic_hope/assets/*,a3_deploy/A3_MuJoCo_Sim/aimrt_mujoco_sim/src/models/bin/cfg/model/a3_pingpong/**'
for spec in bank:7e4e443415f9858e125f8f64d3d7120521889c81 benchmark:a7556988532490648fc843b902ef4287fa0407a5 tracker:979f9aacea8d39fb5964740ec4dfd809fd247655; do
    name=${spec%:*}
    owner=1786089174zth-cell
    if [[ $name = tracker ]]; then owner=timothyypark; fi
    git init "$root/$name"
    git -C "$root/$name" remote add origin "https://github.com/$owner/HOPE.git"
    git -C "$root/$name" fetch --depth=1 origin "${spec#*:}"
    git -C "$root/$name" checkout --detach FETCH_HEAD
done
asset=hope_training/whole_body_tracking/assets/mixed_six_ft48/expanded_planner_coherent_s17.tar.gz
git -C "$root/bank" lfs pull --include="$asset,hope_training/whole_body_tracking/assets/wide_stroke_v26_urdf2_plane058_20261110/physical_tuple_bank.npz"
git -C "$root/benchmark" lfs pull --include='docs/worklog/evidence/supermimic-4090-a050-s17-35866/gate3/policy.onnx'
echo "fb22717a48ab7d86f332bde565d112bb30318d9567ef640073259194e7e39aa9  $root/bank/$asset" | sha256sum -c -
mkdir "$root/data"
tar xzf "$root/bank/$asset" -C "$root/data"
export HOPE_VERIFIED_TEACHER_CACHE="$root/teachers"
py="$root/trainer/bin/python"
"$py" "$root/bank/hope_training/supermimic_hope/tools/train_coherent_fresh.py" "$root/data/bank" "$root/ft48-coherent-s17-data" --check-only
for ms in 40 20 0; do
    "$py" tools/build_planner.py "$root/bank" "$root/aligned$ms.npz" --ms "$ms"
done
PLANNER_BANK="$root/aligned40.npz" SUPERMIMIC_PYTHON="$py" bash train_planner.sh --preflight
