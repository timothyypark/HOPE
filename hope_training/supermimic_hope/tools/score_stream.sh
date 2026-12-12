#!/usr/bin/env bash
# Historical continuous SuperGate. Use a new output directory.
set -euo pipefail
run=${1:?supply a fresh output directory}
: "${SG_BENCH:?set path to historical supergate directory}" "${SG_LIBRARY:?set native_batch.so}" \
  "${SG_ENGINE:?set MuJoCo 4.0.1 engine directory}" "${SG_PYTHON:?set evaluator Python}" \
  "${SG_ORT:?set ONNX Runtime 1.19.2 directory}" "${SG_XML:?set historical XML}" \
  "${SG_READY:?set ready401.npz}" "${SG_BUNDLE:?set exported student bundle}"
dataset=${SG_DATASET:-$SG_BENCH/data/main}
for f in "$SG_BENCH/run.py" "$SG_LIBRARY" "$SG_XML" "$SG_READY" "$SG_BUNDLE/exported/policy.onnx" "$SG_BUNDLE/params/deploy.yaml" "$dataset/manifest.json"; do
    test -s "$f" || { echo "Missing $f" >&2; exit 2; }
done
export LD_LIBRARY_PATH="${SG_DEPS:-$SG_ENGINE}:$SG_ORT/lib:$SG_ENGINE/mujoco"
export PYTHONPATH="$SG_ENGINE" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export HOPE_EXPERIMENT_TWO_PACKET=1 SUPERGATE_HOME_X=-0.58 SUPERGATE_LEFT_HAND=0.847,0.1128
export SUPERGATE_FH_BAND=-0.92,-0.275 SUPERGATE_BH_BAND=-0.275,0.661
mkdir "$run"
sha256sum "$SG_LIBRARY" "$SG_XML" "$SG_READY" "$dataset/manifest.json" "$SG_BUNDLE/exported/policy.onnx" "$SG_BUNDLE/params/deploy.yaml" >"$run/inputs.sha256"
"$SG_PYTHON" -u "$SG_BENCH/run.py" --library "$SG_LIBRARY" --model-xml "$SG_XML" \
  --ready-state "$SG_READY" --policy "student=$SG_BUNDLE" --dataset "$dataset" \
  --output "$run/stream" --threads 6 >"$run/stream.log" 2>&1
