set -eu
T=../src/hope_training/supermimic_hope/tools
P=../benchmark/hope_ws/src/hope_planner_cpp
L=$(realpath ../deps/usr/lib/x86_64-linux-gnu)
g++ -std=c++20 -O2 -DNATIVE_SOLVE -I"$P/include" -I../deps/usr/include/eigen3 -I../deps/usr/include -I../tracker/a3_deploy/a3_deploy_example/src/a3/a3_deploy_onnx_ref/include "$T/replay_receiver.cpp" racket_target_planner.o -L"$L" -Wl,-rpath,"$L" -lyaml-cpp -Wl,--wrap=clock_gettime -o ../receiver-resolved
python "$T/validate_stream.py" .. --resolved80 2>parity.err
