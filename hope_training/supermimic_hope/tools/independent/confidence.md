# Confidence weighting before scratch training

Local GPU, fixed weights, zero training iterations. The recommended experimental input is lateweight80. At 50 Hz the receiver tapers clock revisions from 200 ms and locks the predicted deadline at 80 ms. Position and velocity can continue updating on fresh accepted solves until that deadline. The clock keeps counting down on every tick. See late.md for the projection, physical evaluator and scoring conventions.

## Experiment

Estimate typical correction size independently for position and velocity using a per-flight moving mean (80% previous value and 20% current innovation clipped at the threshold). Floors are 3 mm and 0.010 m/s. From 80 ms remaining, a revision larger than twice this scale receives weight (threshold / magnitude) squared. Consecutive proposals within the floor confirm a large change. Gaps clear confirmation. This is a heuristic for anomalous changes, without calibrated tracker covariance or a joint feasibility model.

The six-stroke 100k EMA comparison uses 852 simulated rows. One has no valid command. The stress case adds ±50 mm laterally and ±0.25 m/s in vertical racket speed to one post-acceptance revision with 40–80 ms remaining. Direction alternates by row index. The stress case tests the filter in isolation. It does not estimate field error frequency. Each comparison uses the same initial state and injection mask. See results/confidence_report.json for all paired counts and 95th percentiles of per-serve peaks.

| Clock lock | Test | Perturbed | Open legal | Weighted legal | Gained / lost | Open / weighted command jerk, rad/s³ |
|---|---|---:|---:|---:|---:|---:|
| 80 ms | Clean | 0 | 744 | 744 | 0 / 0 | 10,332 / 10,006 |
| 80 ms | Spike | 762 | 739 | 744 | 9 / 4 | 17,651 / 9,823 |
| 120 ms | Clean | 0 | 744 | 745 | 1 / 0 | 10,065 / 9,873 |
| 120 ms | Spike | 758 | 741 | 744 | 5 / 2 | 17,575 / 9,613 |

At 80 ms the final filter had 813 contacts in both cases. The original 40 ms receiver scored 822 contacts and 739 legal in the same clean run. The earlier filter starting at 200 ms lost 5–7 clean legal returns at the standard threshold and 3–7 with a wider threshold. Under injected errors at 80 ms, peak command step p95 fell from 0.278 to 0.261 rad. Simulated joint jerk p95 increased from 22,855 to 24,014 rad/s³ approximately (see JSON for exact values). No physical smoothness benefit has been established. Repeated design selection on the same 852 rows makes this a development comparison. Reserve fresh flights for confirmation.

## Four-stroke scratch interface

Eight variants matched on each of 49,408 ticks from 1,182 sampleable flights in the independent offline C++ and Python comparison. Preflight and 96 frozen random-actor environment steps across 128 worlds passed for open80, open120, wide120 and lateweight80. No actor, EMA, world model or critic state changed. Final deadline errors exceeding 40 ms versus rounded contact occurred in 13 flights at 80 ms and 20 at 120 ms, versus four with the earlier 40 ms shortening rule. These counts are separate from the six-stroke scores.

The simulator supplies incoming ball velocity alongside schema 4 for local projection. That metadata is absent from the normal receiver command. The live planner would need to re-solve position and racket velocity at the locked time or supply a synchronized estimate. Projection is approximate and limited to ±40 ms. Production schema 5 is unchanged. Validate on fresh four-stroke flights with measured delays, dropouts and coherent multi-packet errors before a full run. Before deployment, validate live timing, joint constraints and the actual command path with actuation disabled.

## Reproduce without learning

Use the prepared local layout in README.md and the aligned0.npz compiled with build_planner.py --ms 0. Run from ROOT.

```bash
T=src/hope_training/supermimic_hope/tools
bash "$T/validate_confidence.sh" "$PWD" open80 open120 wide120 lateweight80
cd independent
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
../trainer/bin/python test_confidence.py
CONFIDENCE=2 OUTPUT=confidence.csv ../trainer/bin/python late.py
CONFIDENCE=4 OUTPUT=wide.csv ../trainer/bin/python late.py
CONFIDENCE=2 WEIGHT_BELOW_MS=80 OUTPUT=last80.csv ../trainer/bin/python late.py
../trainer/bin/python report_confidence.py
```
