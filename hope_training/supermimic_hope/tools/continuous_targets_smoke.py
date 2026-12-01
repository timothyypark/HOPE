"""Asset-free CPU smoke test of target delivery -> replay -> policy learning.

Uses the production 110-D frame, 31-action actor, replay and PolicyLearner.
The differentiable joint plant and reward below are synthetic test fixtures;
their return is not a humanoid performance or safety measurement.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import torch
from torch import nn

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from supermimic_hope.core.learners import LearnCfg, PolicyLearner
from supermimic_hope.core.nets import Actor, Critic
from supermimic_hope.core.replay import Tape
from supermimic_hope.core.task import FourStrokeTask, TaskCfg, IDLE_POS, IDLE_VEL
from supermimic_hope.core.target_stream import TargetStream, TargetStreamCfg


class SyntheticTask:
    """Real frame/action interfaces, with a deliberately simple test reward."""
    frame = FourStrokeTask.frame
    qdes = FourStrokeTask.qdes
    _apply_target_updates = FourStrokeTask._apply_target_updates
    dt, max_step_reward = .02, 1.

    def __init__(self, n, stream_cfg, seed=7):
        self.cfg = TaskCfg(noise_gyro=0., noise_joint_pos=0., noise_joint_vel=0., target_noise=0.,
                           entry_handoff_s=0., landing_timing_weight=0.)
        self.active, self.scale = torch.ones(31), torch.ones(31)
        self.soft_lo, self.soft_hi = torch.full((31,), -3.), torch.full((31,), 3.)
        self.q0, self.target_bias = torch.zeros(n, 31), torch.zeros(n, 3)
        self._mocap_noise, self._mocap_rpy_noise = torch.zeros(3), torch.zeros(3)
        self._idle_pos, self._idle_vel = torch.tensor(IDLE_POS), torch.tensor(IDLE_VEL)
        self._target_tick = 0
        self._target_stream = TargetStream(n, "cpu", self.dt, stream_cfg, seed)

    def reference_bodies(self, ref):
        return (torch.zeros(*ref.shape[:-1], 1, 3),)

    def critic_obs(self, s, a_prev, tape, ctx):
        return s

    def reward(self, s, a, a_prev, tape, **kwargs):
        # Joint coordinates stand in for a reachable endpoint ONLY in this fixture.
        return -self.dt * ((s[:, 13:16] - tape["tpos"]).square().mean(-1) + .01 * a.square().mean(-1))

    def term_prob(self, s, tape):
        return torch.zeros(s.shape[0])


class SyntheticPlant(nn.Module):
    def forward(self, s, qdes, ctx):
        rate = 5 * (qdes - s[:, 13:44])
        return torch.cat((s[:, :13], s[:, 13:44] + .02 * rate, rate), -1)


def collect_fixture(stream_cfg=None, steps=80, n=4, seed=7):
    """Log two shots; a shot change preserves the actor's frame history."""
    torch.manual_seed(seed)
    stream_cfg = stream_cfg or TargetStreamCfg(
        enabled=True, velocity_std=(.08, .08, .08), time_std_s=.015,
        delay_steps=1, jitter_steps=1, dropout_probability=.02)
    task = SyntheticTask(n, stream_cfg, seed)
    actor, plant = Actor(frames=10, hidden=(32, 16)), SyntheticPlant()
    s, a_prev, q_prev = torch.zeros(n, 75), torch.zeros(n, 31), torch.zeros(n, 31)
    s[:, 3] = 1.
    s[:, 2] = 1.
    history, trace = None, []
    replay = Tape(steps, n, "cpu")
    with torch.no_grad():
        for tick in range(steps):
            if tick and tick % 40 == 0:
                task._target_stream.reset(torch.arange(n))
            task._target_tick = tick
            pos = torch.tensor([.555, -.35 + .04 * (tick // 40), 1.1]).repeat(n, 1)
            vel = torch.tensor([2., 0., 0.]).repeat(n, 1)
            tts = torch.full((n,), (25 - tick % 40) * task.dt)
            tape = dict(tpos=pos, tvel=vel, tts=tts, obs_tpos=pos, obs_tvel=vel, obs_tts=tts,
                        ref=s.clone(), idle=torch.zeros(n), in_hold=torch.zeros(n), q0=task.q0,
                        mocap_hold=torch.zeros(n), mocap_pose=s[:, :7].clone(),
                        mocap_bias=torch.zeros(n, 3), mocap_rpy=torch.zeros(n, 3))
            task._apply_target_updates(tape)
            frame = task.frame(s, a_prev, tape, noise=False)
            if history is None:
                history = frame[:, None].repeat(1, actor.frames, 1)
            else:
                history = torch.cat((history[:, 1:], frame[:, None]), 1)
            a = actor(history)
            qcmd = task.qdes(a)
            replay.add(dict(s=s, a_prev=a_prev, qcmd_prev=q_prev, frame=frame,
                            delay=torch.zeros(n), **{"tape/" + k: v for k, v in tape.items() if k != "q0"}),
                       torch.zeros(n, dtype=torch.bool))
            trace.append(dict(tick=tick, now_s=tick * task.dt, true_tts_s=float(tts[0]),
                              observed_position=tape["obs_tpos"][0].tolist(),
                              observed_velocity=tape["obs_tvel"][0].tolist(),
                              observed_tts_s=float(tape["obs_tts"][0]), action=a[0].tolist(),
                              **{k: v[0].item() for k, v in tape.items() if k.startswith("target_")}))
            s, a_prev, q_prev = plant(s, qcmd, torch.zeros(n, 1)), a, qcmd
    return task, actor, plant, replay, trace


def policy_batch(task, replay, batch=8, horizon=4, frames=10):
    b = replay.sample(batch, horizon + 1, history=frames - 1)
    env = b.pop("env")
    tape = {k[5:]: b.pop(k) for k in list(b) if k.startswith("tape/")}
    tape["q0"] = task.q0[env, None].expand(-1, horizon + 1, -1).contiguous()
    return dict(b, tape=tape, ctx=torch.zeros(batch, 1))


def run_smoke(stream_cfg=None):
    task, actor, plant, replay, trace = collect_fixture(stream_cfg)
    cfg = LearnCfg(horizon=4, batch=8, critic_epochs=1, critic_minibatches=1)
    learner = PolicyLearner(actor, Critic(75, hidden=(16,)), plant, task, cfg, capture=False)
    before = torch.cat([p.detach().flatten() for p in actor.net.parameters()]).clone()
    metrics = learner.update(policy_batch(task, replay))
    after = torch.cat([p.detach().flatten() for p in actor.net.parameters()])
    metrics = {k: float(v) for k, v in metrics.items()}
    delta = float((after - before).norm())
    if not all(torch.isfinite(torch.tensor(v)) for v in metrics.values()) or not delta > 0:
        raise RuntimeError("synthetic policy update failed")
    summary = dict(validation_scope="synthetic CPU interfaces and gradients; no humanoid simulator or FT89 weights",
                   observations_per_frame=110, history_frames=actor.frames, actions=31,
                   policy_hz=1 / task.dt, logged_vector_steps=len(trace),
                   actor_parameter_delta_l2=delta, metrics=metrics,
                   stream_metrics=task._target_stream.metrics())
    return summary, trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="new directory for summary.json and trace.jsonl")
    parser.add_argument("--freeze-before-s", type=float, default=.04)
    args = parser.parse_args()
    torch.set_num_threads(1)
    cfg = TargetStreamCfg(enabled=True, velocity_std=(.08, .08, .08), time_std_s=.015,
                          delay_steps=1, jitter_steps=1, dropout_probability=.02,
                          freeze_before_s=args.freeze_before_s)
    summary, trace = run_smoke(cfg)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        (args.out / "trace.jsonl").write_text("".join(json.dumps(row) + "\n" for row in trace))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
