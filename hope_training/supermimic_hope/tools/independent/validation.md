# Pre-training validation · local A3 simulation

The four-stroke scratch configuration passed offline preflight. The new receiver convention is an experimental option. The frozen comparison did not establish a performance advantage. No training step or hardware command was executed in this validation.

## Selected inputs

The local bank is ROOT/resolved80.npz with ROOT=/home/tpark/workspace/hope-readiness. The trainer samples 1,182 visible, matched four-stroke flights from 1,909 matched traces, with 280/322/306/274 rows in the four families. Unseen flights are excluded from training and retained in scoring. The six-stroke 100k EMA is used only for inference. The interfaces have different teacher routing and passive action channels. These scores cannot predict the scratch policy's success rate.

Clock corrections shrink from 200 ms until the 80 ms lock. A held deadline counts down by 20 ms per tick. Position and velocity stay eligible until the deadline. Confidence weighting starts at 80 ms. Above 80 ms the previous receiver projects position using the recorded velocity and gravity and retains the planner velocity. After lock, the new receiver advances or backtracks the predicted ball using eight RK4 steps with PPQ004 drag, Magnus force and gravity. It uses predicted spin and re-solves the return velocity at that instant. A displacement in time beyond 40 ms, crossing the table height, or a failed solve holds the last command. The receiver then weights position and velocity independently. The 40 ms extrapolation bound is separate from the spatial freeze setting, which is zero.

Re-solving during all phases caused large corrections to be dropped too early. On the development set it scored 810 clean legal returns versus 821 for the previous projection. Restricting the solve to the locked interval reduced rejected corrections on the training bank from 676/4,595 to 36/3,818. It scored 819 versus 820 on the development rerun. The second set was generated separately after the rule change.

## Independent confirmation

Both sets have 852 distinct physical parents, 213 launches per source stroke family. They exclude the expanded training parents and the historical four-stroke train, boundary and held-out archive parents. Both use the fixed-plane physical bank, a single home bounce, net clearance, a 3 cm reconstruction tolerance and 1 mm simulated camera noise at 300 Hz. Seeds were 261212 and 261312. They are balanced evaluation sets with reset starts. Scores are separate from continuous SuperGate and the earlier 852-flight six-stroke test. Source row IDs, camera tracks, launches and clean truth are in fresh_inputs.npz and confirm_fresh_inputs.npz. The frozen scorer uses the original task's row slots and public selector with new observations, contact states and mesh scoring. Existing teacher eligibility labels are omitted.

| Confirmation condition | 40 ms baseline contacts / legal | Old projection, 80 ms | New solve, unweighted | New solve, weighted |
|---|---:|---:|---:|---:|
| Normal | 844 / 819 | 844 / 817 | 844 / 818 | 844 / 818 |
| Publication timing and gaps | 831 / 799 | 831 / 800 | 831 / 801 | 831 / 801 |
| Timing plus camera faults | 830 / 793 | 829 / 791 | 830 / 796 | 829 / 793 |

The 40 ms baseline retains the original two-packet exception. Thirteen rows had no public target in each timing-stressed confirmation scenario. They remain in the denominator. Per-serve outcomes are in confirm_scores_paired.csv and full diagnostics in confirm_scores.csv. The reported gains and losses in results/validated.json are relative to the prior projection. Small differences may reflect GPU variation.

Timing stress samples blocks of publication delays and gaps from 803 recorded revisions across 56 flights. The model adds 25 ms transport, discards packets older than 60 ms and rejects reordering. It approximates gaps by skipping publications and encodes receipt time through the fixed-delay timeline, which also shifts the pair confirmation time test. True receiver timestamps are unavailable. Camera stress adds 60 ms of occlusion or 12 mm lateral bias for 60 ms. Separately, replaying the actual 56 field sequences with native predicted spin, fixed HOME conversion, modeled first delay and four-stroke acceptance gave 55 revised flights, 572 revisions and 128 changes after lock. This checks command behavior, without physical return scoring.

## Checks and limits

- The regenerated archive produced extra forecasts, including flights previously empty. Only original flight/sample pairs were used. All 37,171 original packet rows matched within 1e-5 absolute and relative tolerance. Velocity re-solves at the original time matched exactly for 1,878 sampled commands.
- The offline C++ decoder and noise-free Python frame agreed on visibility, changes and seven command channels across 49,408 ticks. There were 31,189 in-shot revisions and no countdown reversals. The C++ test receives extra synchronized velocity and spin as offline metadata. Neither schema 5 nor the live robot publisher was changed.
- 60 Python tests and 25 native tests passed. The original shortening regression had zero differences on 9,366 probe ticks. The resolved bank passed CUDA preflight and a frozen random-policy run of 12,288 frames on 128 worlds, with 2,682 visible in-shot velocity changes, no clock reversals and unchanged actor, EMA, critic and dynamics states.
- Affine command scaling, passive heads, nominal stiffness and damping, SDK mapping, and 31 model force limits were checked. The tracker V11 scalar decoder agreed within 3.37e-7 rad on 4,096 action vectors. Random-policy inference saw no joint-target clipping and 222 samples at or within 0.01% of actuator saturation out of 380,928 joint samples, taken at the final substep. Faster peaks can be missed. The model includes PD randomization. Hardware slew, tracking and torque protection modes require separate deployment validation.
- The training bank uses the nominal 35 ms solve-plus-delivery convention. Stress conditions are evaluation-only. The production integration still needs a synchronized estimator-to-planner state, live inter-flight and timing tests, and verification of the controller configuration before hardware activation.

## Reproduction and separate launch decision

Use the local checkouts and dependency layout from README.md plus the original aligned0.npz, expanded parent array, and prior scratch ONNX export. Copy this tools/independent directory into ROOT/independent. Rebuild in a separate prepared directory to preserve prior outputs. From ROOT/independent run `bash reproduce_validation.sh`. It rebuilds the offline probes and runs only validation. From ROOT, `bash independent/preflight.sh` resolves the launch settings, checks CUDA and inputs, and collects frozen scratch frames. These flags were tested. The actual run below remains unlaunched.

```bash
cd /home/tpark/workspace/hope-readiness
export SUPERMIMIC_PYTHON="$PWD/trainer/bin/python" PLANNER_BANK="$PWD/resolved80.npz"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
bash src/hope_training/supermimic_hope/train_planner.sh task.target_updates.freeze_before_s=0.0 seed=0 max_iterations=40000 save_interval=5000 out="$PWD/resolved80-scratch"
```

At 128 environments and batch size 128, the earlier optimizer smoke implies roughly 6.6 hours for 40,000 iterations. Current validation measured no training throughput. Check disk space before launch. Eight 179 MiB checkpoints require about 1.4 GiB plus logs and temporary writes.
