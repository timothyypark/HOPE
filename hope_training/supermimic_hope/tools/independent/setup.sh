#!/usr/bin/env bash
# Run from ROOT/independent with a pinned benchmark checkout at ROOT/benchmark.
set -euo pipefail
uv venv --python 3.11.18 ../batch401
uv pip install --python ../batch401/bin/python -r requirements.txt
fetch_deb() {
  local rel=$1 digest=$2 name=${1##*/}
  curl -fsSL "https://archive.ubuntu.com/ubuntu/$rel" -o "$name"
  echo "$digest  $name" | sha256sum -c -
  dpkg-deb -x "$name" ../deps
}
fetch_deb pool/universe/e/eigen3/libeigen3-dev_3.4.0-5_all.deb 22060e67427b1acf85465fd5784caf7eecc8c967c662fb2ec774b84ba6174ad9
fetch_deb pool/main/y/yaml-cpp/libyaml-cpp-dev_0.8.0+dfsg-9_amd64.deb 0b8285616cd45c17754b5e8659123da6ad96a8b6cb0bbfd9d196c40eefe4eff0
fetch_deb pool/main/y/yaml-cpp/libyaml-cpp0.8_0.8.0+dfsg-9_amd64.deb 506549e70bbdf7a3f74747d95231c2bdd0d35b6ca44732dbcb1817e7a266b308
curl -fsSL https://github.com/microsoft/onnxruntime/releases/download/v1.19.2/onnxruntime-linux-x64-1.19.2.tgz -o ort.tgz
echo "eb00c64e0041f719913c4080e0fed7d9963dc3aa9b54664df6036d8308dbcd33  ort.tgz" | sha256sum -c -
tar xzf ort.tgz
export PATH="$PWD/../batch401/bin:$PATH"
tools=../benchmark/hope_training/supermimic_hope/tools/supergate
python "$tools/make_ready_state.py" --tree ../benchmark --out ready401.npz
echo "cd09137aedf0432f33312214f790ee13212a12420ade83df90e0a89944d569f7  ready401.npz" | sha256sum -c -
python "$tools/make_launches.py" --tree ../benchmark --general --seed 20261211 --count 1200 --plane 0 --out independent1200.json
echo "6897e9cbc7cca6d9d4f548fe0fe9a295f7dc4d1db77d7de3a0178e26e3fb8c8f  independent1200.json" | sha256sum -c -
bash build.sh
