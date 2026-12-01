# Continuous racket-target training: first implementation

This adds an opt-in synthetic target stream to the existing SuperMimic training
task. Each 20 ms control tick can deliver a revised desired racket position,
velocity and strike deadline to the actor. It preserves the deployed observation
layout (110 values per frame, normally 10 frames) and the 31 joint actions.
It can be developed and tested without FT89; actual fine-tuning needs the
original training checkpoint, its referenced assets and a supported CUDA machine.

The starting source is `hitchopen/HOPE` commit
`c38e08d24852e4170a7483888e52a4a54ff6da46`. Development used a partial local source
snapshot; the published implementation lives on
`timothyypark/HOPE:codex/continuous-target-training`, based on that revision's full
repository tree. Use a full checkout of this branch for simulator setup. The
branch does not update either repository's `main`. There are no new checkpoint
or motion assets in this implementation.

## Implemented data path

1. The existing question bank, motion reference and true strike clock still
   define the task. Existing robot domain randomization and rewards remain in
   use. The training robot model does not contain a live ball/table contact plant.
2. `core/target_stream.py` builds actor-visible position, velocity and absolute
   deadline revisions around that task. It supports correlated prediction errors
   that shrink toward the strike, a noise floor, white noise, optional correlation
   between position and velocity errors, update cadence, bounded delay, jitter,
   independent packet loss, source expiry and monotonic revision admission.
3. `FourStrokeTask.tape()` supplies the delivered `obs_tpos`, `obs_tvel` and
   `obs_tts`. A held deadline keeps counting down. Delayed first delivery supplies
   the established idle goal rather than revealing the current true target.
   The physical task's `tpos`, `tvel`, `tts` and `ref` are unchanged by prediction
   or delivery noise. The existing `target_bias` can still supply shot-level bias.
4. The production `frame()` places target position relative to measured base in
   columns 103:106, desired velocity in 106:109 and remaining time in 109.
   `Actor` and `qdes()` produce a new robot command each policy tick. No network
   input, joint order, action scaling or history-size migration is introduced.
5. The existing replay and imagined rollout preserve each step's delivered goal.
   Seven new tape fields record shot, revision, source tick, delivery tick,
   source age, update flag and availability. They are diagnostics, not additional
   actor inputs. New-shot reset clears delivery state and increments shot identity;
   it does not reset robot state, previous actions or actor history. Episode reset
   retains the trainer's existing history-seeding behavior.

Generation is cached once per tick, so repeated task reads do not draw new target
noise. Synthetic source ticks use the simulation control clock; they do not claim
camera acquisition timestamps or clock synchronization with the robot.

The queue accepts only packets delivered by the current tick, within source TTL,
from the current shot and newer than the applied revision. A later-delivered old
revision cannot roll the command backward. Replay now refuses windows crossing
episode boundaries even if too few random candidates are valid, and falls back
to legal windows when random sampling misses them.

### Commitment and timing semantics

`freeze_before_s` defaults to 0.04 seconds, using the last accepted deadline to
decide the commitment window. Test 0.04, 0.02 and 0.0 separately. Zero permits
every otherwise eligible control tick before the accepted deadline, subject to
delivery latency. It cannot make an observation arriving after impact affect it.
The cutoff uses a predicted deadline, not an actual contact detector.

TTL qualifies a **pending** revision. A command already applied is retained
through the committed swing and follow-through, matching the current runner's
approach. Its original source age continues increasing and its signed remaining
time can become negative. This implementation does not abort an active swing
when its accepted packet ages out. Runtime stale-command/revocation behavior
still needs explicit parity tests before deployment.

Prediction timing errors only change the observed deadline. The existing optional
`retime_probability` remains a separate physical task-clock experiment. It is not
enabled by these presets; if enabled in a parent configuration, it is inherited.
Independent normal commands, moving planes, switching stroke sides within a shot
and repeated physical-flight retiming are outside this increment.

## CPU checks available now

From `hope_training/supermimic_hope`, using an environment with PyTorch and NumPy:

```bash
python -m unittest discover -s tests -p 'test_continuous_targets.py' -v
python tools/continuous_targets_smoke.py --out artifacts/continuous_smoke_40ms
python tools/continuous_targets_smoke.py --freeze-before-s 0.02 --out artifacts/continuous_smoke_20ms
python tools/continuous_targets_smoke.py --freeze-before-s 0.0 --out artifacts/continuous_smoke_0ms
python train.py --dry-run preset=configs/continuous_targets/position.json additional_iterations=10 num_envs=8
python train.py --preflight preset=configs/continuous_targets/position.json additional_iterations=10 num_envs=8
```

The smoke tool exercises the real frame builder, Actor, Tape and PolicyLearner,
including a gradient update to actor and critic. Its joint plant and reward are
synthetic fixtures. `trace.jsonl` contains two shots with continuous history and
the observed goal/action/metadata at each tick; `summary.json` records finite
learning metrics and parameter change. These results establish interface and
gradient behavior, not humanoid skill, physical contact quality or GPU throughput.

`--dry-run` resolves configuration and provenance without loading assets or a
simulator. `--preflight` lists missing named files/dependencies and LFS pointer
payloads; exit code 2 means the machine is not ready. CUDA is required for real
training. Preflight is a file/dependency check; the simulator still validates
asset contents, compatible schemas and referenced MJCF resources during startup.
The extra tape metadata costs 38 bytes per environment per logged tick, about
148 MiB for 4096 environments and a 1000-tick buffer, in addition to existing
replay allocations. Preflight reports this allocation separately.

## Presets and first FT89 pilot

| Preset | Purpose |
| --- | --- |
| `baseline.json` | Continue the selected checkpoint's task settings with the new stream disabled. |
| `position.json` | 20 mm lateral/height error scale, 80 ms correlation, fixed desired velocity and no observed deadline noise. |
| `velocity_timing.json` | Add 0.08 m/s velocity error scales and 15 ms deadline error, with 200 world-model refit iterations. |
| `delivery_noise.json` | Add 20 ms delay, 0–20 ms jitter, 2% independent packet loss and a 60 ms pending-source TTL. |

These are starting experiment values, not calibrated tracker uncertainty.
Convergence scaling means the listed scales are not constant per-tick standard
deviations. Correlation is a simple synthetic covariance, not a qualified racket
planner solve. The streaming presets disable the old `target_error` and refinement
path, and the extra per-frame `target_noise`, so target corruption is sampled and
logged in one place. They also set `midstroke_probability=0`: initial collection
starts before the strike, since an initial already-expired command is not admitted.
Other saved settings, including hold behavior and robot randomization, are inherited.

When the original FT89 `.pt` and full assets are installed, inspect a short pilot:

```bash
python train.py --dry-run resume=/absolute/path/model_159000.pt preset=configs/continuous_targets/position.json additional_iterations=500 num_envs=128 learn.batch=128 learn.wm_batch=128 run_name=ft89_continuous_position_pilot
python train.py --preflight resume=/absolute/path/model_159000.pt preset=configs/continuous_targets/position.json additional_iterations=500 num_envs=128 learn.batch=128 learn.wm_batch=128 run_name=ft89_continuous_position_pilot
python train.py resume=/absolute/path/model_159000.pt preset=configs/continuous_targets/position.json additional_iterations=500 num_envs=128 learn.batch=128 learn.wm_batch=128 run_name=ft89_continuous_position_pilot
```

Replace the placeholder path; it is not included locally. An ONNX export cannot
replace a full training checkpoint. `additional_iterations=500` means 500 further
iterations, including any configured world-model-only refit; it resolves an
iteration-159000 parent to endpoint 159500. Baseline and subsequent presets should
use the same parent for attributable comparisons. Inspect inherited retiming and
refit settings in the dry run. Later cutoff experiments use
`task.target_updates.freeze_before_s=0.02` or `=0.0`.

Configuration precedence is embedded checkpoint config, then optional `config=JSON`,
then `preset=JSON`, then dotted CLI overrides. Unknown fields and incompatible
history/network widths fail before simulator construction. Checkpoint config
reconstruction starts with current defaults only for genuinely new fields.
The old output directory and old resume path are not reused. Explicit `out=...`
must point to a new directory. Runs record resolved `config.json`, source-file
hashes, named asset hashes, the parent checkpoint hash and launch provenance.

Continuation restores raw actor, retained averaged actor, critic, world model,
normalizers and optimizers. Actor averaging follows the existing training loop.
It starts **fresh simulator, random generators, history and replay**, rebuilding
the initial observation after restoring encoder offsets. It is model/optimizer
continuation, not exact trajectory resume. The parent's collected step count is
recorded in provenance; the new collection counter starts from zero. Changing
the environment count follows the existing per-environment offset redraw rule.

## Remaining integration and acceptance work

- Recover FT89 and all files named by its saved configuration, then run actual
  MuJoCo-Warp collection, world-model fit, policy updates, save/reload and paired
  baseline/stream evaluations. Measure GPU collection overhead and captured-update
  behavior; CPU tests cannot establish these.
- Add a recorded tracker/planner trace source and the full external command
  contract: producer epoch, coordinate/calibration identity, plane/HOME checks,
  qualification, revocation and completion. The synthetic provider currently has
  local shot/revision ordering and independent loss, not burst/reacquisition models
  or arbitrary external duplicate packets.
- Calibrate correlated position/velocity/deadline errors and bounce corrections
  from held-out flights. Independently sampled synthetic errors can produce
  unrealistic commands, especially at larger scales. Use the actual racket solve
  before treating noisy tuples as physical training coverage.
- Compare the Python stream with the actual packetizer and C++ receiver on common
  causal traces, including clock conversion, frame transforms, accepted deadlines,
  late updates and the 40/20/0 ms cutoff sweep. The separate V2 shadow backend's
  command-authority boundary has not been changed.
- Run independent physical ball/contact/return evaluation, recovery and next-shot
  scoring, and monitor torque, joint limits, information age and missed deadlines.
  Do not select a cutoff or claim robot readiness from the synthetic smoke reward.

The first code increment covers synthetic training input and launch/replay
plumbing. Full runtime parity, physical evaluation and hardware qualification
remain later milestones. At deployment the policy weights remain fixed:
continuous inference updates observations and robot commands every control step;
the training learner changes weights only during the separate training run.
