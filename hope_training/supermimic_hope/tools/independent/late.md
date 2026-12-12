# Late racket corrections with frozen weights

Use the local layout in README.md, benchmark a7556988532490648fc843b902ef4287fa0407a5 and its verified 100k EMA. From ROOT/independent run the following on CUDA.

```bash
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
../trainer/bin/python late.py
FOLLOWUP=1 OUTPUT=follow.csv ../trainer/bin/python late.py
../trainer/bin/python late_noise.py
../trainer/bin/python late_report.py late.csv follow.csv
```

Each run uses seed 37, identical standing starts within row and 852 held-out six-stroke rows, including one without a visible command. The scorer uses MuJoCo-Warp, simulated 35 ms delivery, a mesh impact window and a separate ball landing model. The adapter verifies the source digest before instrumenting the pinned paired scorer in memory. No optimizer, production receiver or hardware interface runs. These scores apply to the frozen six-stroke reset test only.

## Rules

The delayed baseline preserves the original 40 ms freeze and two-packet exception. Zero regenerates the same receiver with no freeze. The new rules consume those regenerated, accepted public solves. They preserve the original stroke routing. Clock corrections are bounded to −60/+19 ms per tick above 200 ms and shrink linearly to zero by the lock threshold. Each decision uses the previous accepted deadline. Held commands continue counting down. No change is applied merely because time elapsed.

For a new spatial solve, project the predicted ball center to the committed instant using predicted velocity and gravity, limiting extrapolation to ±40 ms. Use the recorded planner velocity, with no fresh inverse contact solve. This approximation can couple a shifted contact point to a velocity solved at the original time. Plane120 omits projection. The taper bounds vector changes by linear interpolation through 0, 5, 10, 20 and 40 mm at 0, 60, 80, 120 and 200 ms. Velocity limits are ten times the meter values in m/s. Above 200 ms spatial changes are unrestricted. These values are experimental, with no hardware qualification.

| Mode | Clock lock ms | Position stop ms | Velocity stop ms | Taper |
|---|---:|---:|---:|---|
| B | 80 | 40 | 40 | off |
| C | 120 | 40 | 60 | off |
| D | 120 | 40 | 60 | on |
| E | 160 | 40 | 80 | on |
| open40, open80, open120 | 40, 80, 120 | 0 | 0 | off |
| taper80, taper120, plane120 | 80, 120, 120 | 0 | 0 | on |
| pos120 | 120 | 0 | 60 | on |
| holdvel | 120 | 0 | 60 | off |
| closed120 | 120 | 40 | 40 | off |

## Reading the files

Local late.csv and follow.csv have one row per serve and mode. The paired CSVs put contacts and legal returns side by side. The JSON summaries give medians and 95th percentiles across per-serve peaks in the last eight pre-strike ticks. Step is the largest single joint command change in radians. Acceleration and jerk use differences of simulated joint velocities at 50 Hz. Command jerk uses third differences of desired joint angles. Saturation samples the last substep of each tick against actuator force limits and can miss shorter peaks. Late position and velocity counts include the nominal strike tick. The follow-up also measures just the −40 to −20 ms transition. These ticks are relative to the rounded physical strike, which can differ from the predicted deadline.

Noise columns give crossing position error (mm), racket velocity error against the archive's truth-based solver (m/s), deadline error (ms), then consecutive-tick position (mm) and velocity (m/s) changes. These packet-weighted statistics include valid forecasts before receiver filtering. Absolute errors and packet-to-packet stability measure different things. Ground truth is used for scoring and table alignment only. Paired p-values are exploratory two-sided exact binomial tests on discordant rows, without multiple comparison adjustment. Repeated runs reuse the same flights.

## Findings

In the first run, delayed/B/C/D/E scored 739/744/743/738/735 legal. Open120 scored 745 with 813 contacts. In the second, delayed scored 737 with 822 contacts, open120 scored 743 with 813, and holdvel scored 745 with 813. Open120 had 16 gains and 10 regressions against delayed. With identical clock control, open120 gained three returns and lost two versus closed120. At −20 ms, 627 rows changed position and 611 changed velocity versus −40 ms. The 95th percentile peak commanded joint step was 0.262 rad versus 0.260 for delayed. The correction taper showed no clear jerk advantage. There were no sampled actuator force saturations. This does not establish physical safety.

Position forecast error fell from a median 13.81 mm at 200–300 ms to 1.70 mm at 0–20 ms. Median velocity changes fell from 0.00639 to 0.00252 m/s, while velocity error stayed near 0.16 m/s throughout the final 120 ms. Late corrections are feasible in this simulation. The data do not establish a reliable gain from opening velocity updates all the way to impact.
