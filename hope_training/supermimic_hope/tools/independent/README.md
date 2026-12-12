# Independent frozen-policy evaluation · 2026-12-11

This suite runs the 100k EMA in six continuous MuJoCo environments. The separate 852-flight diagnostic uses paired starting states and regenerated planner deliveries. Neither score is a reproduction of the published 924/1,200.

## Results

| Suite | Serves | Contacts | Legal |
| --- | ---: | ---: | ---: |
| Native continuous, 40 ms | 1,200 | 1,135 (94.58%) | 913 (76.08%) |
| Paired, first command only | 852 | 600 | 427 |
| Paired, 40 ms | 852 | 822 | 737 |
| Paired, 20 ms | 852 | 823 | 738 |
| Paired, 0 ms | 852 | 824 | 739 |

**Keep 40 ms for now.** Relative to first-only, continuous delivery at 40 ms gained 323 returns and lost 13. Moving to 20 ms gained two and lost one versus 40 ms. Moving to 0 ms gained two and lost none. A second seeded run scored 427/738/738/739 in the same order. One or two individual outcomes varied even with explicit seeds. Earlier unseeded diagnostic results differed by several serves. There is no robust winner among the three cutoffs here. The six-stroke receiver has a two-packet clock recovery exception to the freeze rule.

**Native outcomes.** The 1,200 include 65 misses and 222 contacted failures. Independent incoming replay flagged four serves that did not reach the plane above the table after one bounce without net contact. One was a miss and three were contacted failures. All four stay in the primary denominator. The remaining 1,196 contain 913 legal, 64 misses, 32 net events, 56 short landings, 64 wide, 26 long and 41 unresolved. Long and wide are replay estimates where the ball missed the table. Net counts use native contact telemetry for failed returns. A net event after a legal landing does not overturn it. All launches completed. Minimum pelvis height was 0.991 m and maximum tilt 0.263 rad. Requested torque exceeded a control limit on 43 serves before clipping.

| Median absolute error at contact | Legal | Contacted failure |
| --- | ---: | ---: |
| Surface velocity vector error | 0.288 m/s | 0.635 m/s |
| Face angle | 7.65° | 20.14° |
| Timing | 6.39 ms | 7.99 ms |

The native trace records the latest valid planner solve at impact. Receiver filters can leave the actor on an earlier revision. The diagnostic compares against that logged solve, so the residual includes delivery and execution. Replaying measured surface motion matched 1,124 of 1,135 legal/illegal labels. Assuming ideal contact at the planned position, normal, speed and deadline, 90 of the 222 failures would land legally and 132 would go long. The same idealization predicts 189 long on actual successes. These are hypotheses for investigation, not causal assignments. Inspect the ball-to-target gap before interpreting an ideal contact. The robot is moved away for this isolated replay. The original score always comes from the full simulation.

## Provenance and limits

- The saved checkpoint digest is b55827d0b7447c3e12083aa55cb3aa9c10c346fceeb095b840aca169bb2bac89. Use the EMA deployment bundle from Zhao's a7556988532490648fc843b902ef4287fa0407a5 checkout. No weights are updated.
- MuJoCo 4.0.1 with mjbatch and ONNX Runtime 1.19.2. The generated ready state matches the historical scoring receipt byte for byte (cd09137aedf0432f33312214f790ee13212a12420ade83df90e0a89944d569f7). The A3 XML and three YAML files reproduce the receipt hashes after LF to CRLF conversion. model21800_hardware.yaml still differs. This is the earlier A/B receipt. A separate complete 100k receipt was unavailable.
- The scored suite is independent1200.json, SHA-256 6897e9cbc7cca6d9d4f548fe0fe9a295f7dc4d1db77d7de3a0178e26e3fb8c8f. It uses the general physical launch generator, plane x=0, seed 20261211, stratifying by lateral position, height, speed and rising/falling. Rerun unchanged for comparisons. The original main ledger and original native library remain missing.
- prepare.py extracts only the model400 v5 status backend source from the hash-checked archive. It adapts the offline clock, support bounds, predicted spin, racket solve and streaming sequence numbers. Native evaluation uses Zhao's schema 4 shared HOME receiver, HOME (-0.58,-0.7625), left-hand mass 0.847 kg at x=0.1128 m, 20 s WAIT, 1 kHz physics, 250 Hz position sampling without direct spin, 8 ms delivery, 50 Hz actor and six independent shards of 200. All serves had multiple valid plans. This does not establish parity with the v2 schema 5 path. Nothing here should be loaded into the robot Runner.
- The 852-flight tool uses the frozen six-stroke task and recorded packets, mesh contact scoring around impact, reset starts, 30 ms transport plus 5 ms solve, and its own ball model. It does not measure continuous rally recovery. Never combine the scores. Neither suite validates the scratch policy.

## Running locally

The prepared directory is /home/tpark/workspace/hope-readiness/independent. Use fresh output names.

```bash
cd /home/tpark/workspace/hope-readiness/independent
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
../batch401/bin/python run.py another-run
../batch401/bin/python diagnose.py another-run
OUTPUT=another-pair.csv ../trainer/bin/python cutoffs.py
```

The first run took 252 seconds before diagnostics. The full results are in continuous/run.json, continuous/review.csv, continuous/env-*-kinematics.csv and continuous/summary.json. The local audit.json adds detail on the flagged serves. paired_by_serve.csv joins the four modes by row ID. Two runs of the first two serves per shard produced identical result rows to the full run, including a rebuild under the persistent path.

## Fresh reproduction

Start with the sibling trainer and benchmark checkout layout in ../../docs/readiness/README.md. Copy this directory to ROOT/independent. Use the pinned benchmark checkout with its LFS payloads. ROOT needs the verified model_100000.pt and a fresh bundle directory. From ROOT, build the EMA bundle and run the native scorer on Linux x86-64 with uv, curl, dpkg-deb and a C++20 compiler.

```bash
echo "b55827d0b7447c3e12083aa55cb3aa9c10c346fceeb095b840aca169bb2bac89  model_100000.pt" | sha256sum -c -
trainer/bin/python benchmark/hope_training/supermimic_hope/tools/build_bundle.py model_100000.pt bundle
cd independent
bash setup.sh
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
../batch401/bin/python run.py pilot --per-shard 2
../batch401/bin/python run.py continuous
../batch401/bin/python diagnose.py continuous
bash build.sh
../batch401/bin/python run.py verification --per-shard 2
../batch401/bin/python audit.py
export HOPE_EXPERIMENT_TWO_PACKET=1 HOPE_VERIFIED_TEACHER_CACHE="$PWD/../teachers"
../trainer/bin/python ../benchmark/hope_training/supermimic_hope/tools/real/paired_stream.py ../model_100000.pt --worlds 128 --out paired.csv
for name in cutoffs seeded repeat; do OUTPUT="$name.csv" ../trainer/bin/python cutoffs.py; done
../trainer/bin/python paired_summary.py
```

The archived cutoffs.csv was the initial exploratory run before explicit torch seeding. The supplied script fixes both torch and NumPy seeds to 37. Use seeded.csv and repeat.csv for comparison. Keep the bootstrap separate from an existing environment. The original setup steps and subsequent rebuild were exercised separately.
