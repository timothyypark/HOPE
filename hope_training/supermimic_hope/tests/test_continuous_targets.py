"""CPU PyTorch tests; no FT89 checkpoint, motion assets, MuJoCo or CUDA required."""
from dataclasses import asdict
import copy
import json
import os
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

import torch

from supermimic_hope.core.target_stream import TargetStream, TargetStreamCfg
from supermimic_hope.core.run_config import merge_config, resolve_launch, preflight
from supermimic_hope.core.trainer import TrainCfg
from supermimic_hope.core.task import FourStrokeTask, TaskCfg
from supermimic_hope.core.replay import Tape
from supermimic_hope.core.nets import Actor, Critic
from supermimic_hope.core.learners import LearnCfg, PolicyLearner
from tools.continuous_targets_smoke import collect_fixture, policy_batch, run_smoke


torch.set_num_threads(1)


def stream(**kwargs):
    defaults = dict(enabled=True, position_std=(0., 0., 0.), velocity_std=(0., 0., 0.), white_fraction=0.)
    defaults.update(kwargs)
    return TargetStream(2, "cpu", .02, TargetStreamCfg(**defaults), seed=7)


def observe(s, tick, lead=1., position=None):
    p = torch.full((2, 3), float(tick)) if position is None else position
    return s.observe(tick, p, torch.ones(2, 3), torch.full((2,), lead - tick * .02), torch.ones(2, dtype=torch.bool))


class StreamTests(unittest.TestCase):
    def test_delay_is_causal_and_deadline_counts_down(self):
        s = stream(delay_steps=2)
        self.assertFalse(observe(s, 0)["available"].any())
        self.assertFalse(observe(s, 1)["available"].any())
        r = observe(s, 2)
        self.assertTrue(r["available"].all())
        torch.testing.assert_close(r["position"], torch.zeros(2, 3))
        torch.testing.assert_close(r["tts"], torch.full((2,), .96))
        self.assertEqual(r["source_tick"].tolist(), [0, 0])
        self.assertEqual(r["delivery_tick"].tolist(), [2, 2])

    def test_reads_are_cached_and_do_not_consume_randomness(self):
        a, b = stream(position_std=(0., .02, .02)), stream(position_std=(0., .02, .02))
        first = observe(a, 0)
        for _ in range(4):
            for key, value in observe(a, 0).items():
                torch.testing.assert_close(value, first[key])
        observe(b, 0)
        for key, value in observe(a, 1).items():
            torch.testing.assert_close(value, observe(b, 1)[key])

    def test_source_expiry_rejects_delayed_revision(self):
        s = stream(delay_steps=3, max_source_age_s=.03)
        for tick in range(10):
            self.assertFalse(observe(s, tick)["available"].any())
        self.assertGreater(s.metrics()["target_stream/expired"], 0)

    def test_reordering_cannot_roll_back_source(self):
        s = stream(jitter_steps=4, max_source_age_s=.2)
        previous = torch.full((2,), -1)
        for tick in range(100):
            r = observe(s, tick, lead=10.)
            self.assertTrue((r["source_tick"] >= previous).all())
            self.assertTrue((r["source_tick"] <= tick).all())
            previous = r["source_tick"]

    def test_new_shot_discards_pending_and_applied_targets(self):
        s = stream(delay_steps=2)
        observe(s, 0)
        old_shot = s.shot.clone()
        s.reset(torch.arange(2))
        self.assertTrue((s.shot > old_shot).all())
        self.assertFalse(observe(s, 1)["available"].any())
        self.assertFalse(observe(s, 2)["available"].any())
        r = observe(s, 3)
        self.assertEqual(r["source_tick"].tolist(), [1, 1])

    def test_final_window_holds_target_but_not_countdown(self):
        s = stream(freeze_before_s=.04)
        revisions = []
        for tick in range(8):
            r = observe(s, tick, lead=.1)
            revisions.append(r["revision"].clone())
        torch.testing.assert_close(revisions[2], revisions[-1])
        torch.testing.assert_close(r["position"], torch.full((2, 3), 2.))
        torch.testing.assert_close(r["tts"], torch.full((2,), -.04))

    def test_zero_extra_cutoff_accepts_last_precontact_tick(self):
        s = stream(freeze_before_s=0.)
        for tick in range(5):
            r = observe(s, tick, lead=.1)
        self.assertEqual(r["source_tick"].tolist(), [4, 4])
        self.assertFalse(observe(s, 5, lead=.1)["updated"].any())

    def test_dropout_holds_original_deadline_and_source_age(self):
        s = stream()
        r = observe(s, 0)
        s.cfg.dropout_probability = 1.
        r = observe(s, 1)
        self.assertEqual(r["source_tick"].tolist(), [0, 0])
        torch.testing.assert_close(r["tts"], torch.full((2,), .98))
        torch.testing.assert_close(r["source_age_s"], torch.full((2,), .02))

    def test_correlated_velocity_and_time_noise_leave_truth_untouched(self):
        s = stream(velocity_std=(.1, .1, .1), time_std_s=.02, correlation_s=.1)
        p, v, t = torch.ones(2, 3), torch.ones(2, 3), torch.ones(2)
        before = [x.clone() for x in (p, v, t)]
        r = s.observe(0, p, v, t, torch.ones(2, dtype=torch.bool))
        self.assertFalse(torch.equal(r["velocity"], v))
        self.assertFalse(torch.equal(r["tts"], t))
        for original, saved in zip((p, v, t), before):
            torch.testing.assert_close(original, saved)

    def test_invalid_and_backward_inputs_rejected(self):
        with self.assertRaises(ValueError):
            stream(correlation_s=float("nan"))
        s = stream()
        bad = torch.full((2, 3), float("nan"))
        self.assertFalse(observe(s, 1, position=bad)["available"].any())
        with self.assertRaises(ValueError):
            observe(s, 0)

    def test_invalid_new_source_does_not_block_an_earlier_queued_packet(self):
        s = stream(delay_steps=1)
        observe(s, 0)
        r = observe(s, 1, position=torch.full((2, 3), float("nan")))
        self.assertTrue(r["available"].all())
        self.assertEqual(r["source_tick"].tolist(), [0, 0])


class LaunchTests(unittest.TestCase):
    def recipe(self, name):
        root = Path(__file__).resolve().parents[1]
        r = subprocess.run(["bash", str(root / name)], capture_output=True, text=True, check=True,
                           env={**os.environ, "SUPERMIMIC_PYTHON": "echo"})
        script, *args = r.stdout.split()
        self.assertEqual(script, "train.py")
        return root, args

    def test_scratch_wrapper_reuses_main_recipe_and_starts_without_weights(self):
        root, args = self.recipe("train_continuous.sh")
        self.assertIn("--from-scratch", args)
        with patch("torch.load") as load:
            cfg, receipt = resolve_launch(TrainCfg(), [a for a in args if a != "--from-scratch"], from_scratch=True)
            load.assert_not_called()
        self.assertIsNone(cfg.resume)
        self.assertIsNone(receipt["parent_checkpoint"])
        self.assertIn("random actor", receipt["initialization"])
        self.assertTrue(cfg.task.target_updates.enabled)
        self.assertEqual(cfg.ema_decay, .999)
        self.assertEqual(cfg.task.side_bounds, (-.68, -.34, .44))
        self.assertFalse(cfg.task.direct_rate_zero_at_limit)
        self.assertEqual(cfg.task.extra_probability, .6)

    def test_from_scratch_rejects_checkpoint_before_loading_it(self):
        with patch("torch.load") as load:
            with self.assertRaisesRegex(ValueError, "from-scratch"):
                resolve_launch(TrainCfg(), ["resume=/does/not/exist/model.pt"], from_scratch=True)
            load.assert_not_called()

    def test_latest_release_recipe_matches_saved_settings(self):
        root, args = self.recipe("train_ft48.sh")
        cfg, receipt = resolve_launch(TrainCfg(), args, from_scratch=True)
        saved = json.loads((root / "configs/ft48_137000.json").read_text())
        def compare(want, got, path=""):
            for key, value in want.items():
                if not path and key in {"resume", "max_iterations", "run_name"}:
                    continue
                if isinstance(value, dict):
                    compare(value, got[key], path + key + ".")
                else:
                    observed = list(got[key]) if isinstance(got[key], tuple) else got[key]
                    self.assertEqual(observed, value, path + key)
        compare(saved, asdict(cfg))

    def checkpoint(self, directory):
        cfg = asdict(TrainCfg())
        cfg.update(frames=5, actor_hidden=[64, 32], out="parent-output", resume="old-parent.pt")
        cfg["task"].pop("target_updates")  # original FT89-era schema has no stream field
        path = Path(directory) / "model.pt"
        torch.save(dict(format="supermimic_hope_core_v1", iteration=159000, config=cfg), path)
        return path

    def test_saved_architecture_restored_before_overrides(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.checkpoint(d)
            cfg, receipt = resolve_launch(TrainCfg(), [f"resume={path}", "additional_iterations=200", "task.target_updates.enabled=true"])
            self.assertEqual(cfg.frames, 5)
            self.assertEqual(cfg.actor_hidden, (64, 32))
            self.assertEqual(cfg.max_iterations, 159200)
            self.assertIsNone(cfg.out)
            self.assertTrue(cfg.task.target_updates.enabled)
            self.assertEqual(len(receipt["parent_checkpoint"]["sha256"]), 64)
            self.assertIn("fresh simulator", receipt["collection_resume"])

    def test_noop_resume_and_incompatible_architecture_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.checkpoint(d)
            for overrides in ([], ["additional_iterations=10", "frames=10"]):
                with self.assertRaises(ValueError):
                    resolve_launch(TrainCfg(), [f"resume={path}", *overrides])

    def test_unknown_fields_and_wrong_scalar_types_rejected(self):
        for patch in ({"typo": 1}, {"frames": True}, {"task": {"target_updates": {"enabled": "true"}}}):
            with self.assertRaises(ValueError):
                merge_config(TrainCfg(), patch)

    def test_presets_merge_without_replacing_saved_task(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.checkpoint(d)
            preset = Path(__file__).resolve().parents[1] / "configs/continuous_targets/velocity_timing.json"
            cfg, _ = resolve_launch(TrainCfg(), [f"resume={path}", f"preset={preset}", "additional_iterations=300"])
            self.assertEqual(cfg.frames, 5)
            self.assertEqual(cfg.task.target_updates.velocity_std, (.08, .08, .08))
            self.assertEqual(cfg.wm_refit_iterations, 200)

    def test_missing_assets_preflight_without_simulator_import(self):
        with tempfile.TemporaryDirectory() as d:
            report = preflight(TrainCfg(), Path(d) / "hope_training/supermimic_hope")
            self.assertFalse(report["ready"])
            self.assertGreaterEqual(len(report["missing_files"]), 8)


class IntegrationTests(unittest.TestCase):
    def test_task_adapter_changes_only_actor_view(self):
        task = FourStrokeTask.__new__(FourStrokeTask)
        task._target_stream = stream(velocity_std=(.1, .1, .1), time_std_s=.02)
        task._target_tick = 0
        task.target_bias = torch.zeros(2, 3)
        task._idle_pos, task._idle_vel = torch.zeros(3), torch.zeros(3)
        truth = dict(tpos=torch.ones(2, 3), tvel=torch.ones(2, 3), tts=torch.ones(2),
                     ref=torch.ones(2, 75), idle=torch.zeros(2), in_hold=torch.zeros(2))
        tape = dict(truth, obs_tpos=truth["tpos"].clone(), obs_tvel=truth["tvel"].clone(), obs_tts=truth["tts"].clone())
        task._apply_target_updates(tape)
        for key, value in truth.items():
            torch.testing.assert_close(tape[key], value)
        self.assertFalse(torch.equal(tape["obs_tvel"], truth["tvel"]))
        self.assertIn("target_source_tick", tape)
        saved = {k: v.clone() for k, v in tape.items()}
        replay = Tape(16, 2, "cpu")
        for tick in range(8):
            task._target_tick = tick
            task._apply_target_updates(tape)
            replay.add({"tape/" + k: v for k, v in tape.items()}, torch.zeros(2, dtype=torch.bool))
        b = replay.sample(8, 3)
        self.assertTrue((b["tape/target_source_tick"][:, 1:] >= b["tape/target_source_tick"][:, :-1]).all())
        torch.testing.assert_close(b["tape/tvel"], torch.ones(8, 3, 3))
        torch.testing.assert_close(saved["target_source_tick"], torch.zeros(2, dtype=torch.long))

    def test_pending_first_target_does_not_leak_truth(self):
        task = FourStrokeTask.__new__(FourStrokeTask)
        task._target_stream, task._target_tick = stream(delay_steps=2), 0
        task.target_bias, task._idle_pos, task._idle_vel = torch.zeros(2, 3), torch.zeros(3), torch.zeros(3)
        tape = dict(tpos=torch.full((2, 3), 9.), tvel=torch.ones(2, 3), tts=torch.ones(2),
                    obs_tpos=torch.full((2, 3), 9.), obs_tvel=torch.ones(2, 3), obs_tts=torch.ones(2),
                    idle=torch.zeros(2), in_hold=torch.zeros(2))
        task._apply_target_updates(tape)
        torch.testing.assert_close(tape["obs_tpos"], torch.zeros(2, 3))
        torch.testing.assert_close(tape["tpos"], torch.full((2, 3), 9.))

    def test_replay_refuses_windows_crossing_episode_boundaries(self):
        replay = Tape(8, 2, "cpu")
        for tick in range(8):
            replay.add({"frame": torch.full((2, 110), float(tick))}, torch.ones(2, dtype=torch.bool))
        with self.assertRaises(ValueError):
            replay.sample(8, 3, history=9)

    def test_replay_falls_back_to_legal_windows_after_unlucky_candidates(self):
        replay = Tape(8, 1, "cpu")
        for tick in range(8):
            replay.add({"frame": torch.full((1, 110), float(tick))}, torch.tensor([tick == 0]))
        original = torch.randint
        calls = 0

        def unlucky(low, high=None, size=None, **kwargs):
            nonlocal calls
            calls += 1
            if calls <= 2:
                return torch.zeros(size, dtype=torch.long, device=kwargs.get("device"))
            return original(low, high, size, **kwargs) if size is not None else original(low, high, **kwargs)

        with patch("torch.randint", side_effect=unlucky):
            b = replay.sample(8, 3)
        self.assertTrue((b["episode"] == 1).all())

    def test_real_frame_and_action_layout_with_streamed_targets(self):
        task, actor, plant, replay, _ = collect_fixture()
        b = policy_batch(task, replay)
        tape = {k: v[:, 0] for k, v in b["tape"].items()}
        s = b["s"][:, 0]
        frame = task.frame(s, b["a_prev"][:, 0], tape, noise=False)
        self.assertEqual(frame.shape, (8, 110))
        torch.testing.assert_close(frame[:, 103:106], tape["obs_tpos"] - s[:, :3])
        torch.testing.assert_close(frame[:, 106:109], tape["obs_tvel"])
        torch.testing.assert_close(frame[:, 109], tape["obs_tts"])
        self.assertEqual(actor(torch.cat((b["history"], frame[:, None]), 1)).shape, (8, 31))

    def test_imagination_does_not_use_a_future_target_for_current_action(self):
        task, actor, plant, replay, _ = collect_fixture()
        learner = PolicyLearner(actor, Critic(75, (16,)), plant, task,
                                LearnCfg(horizon=4, batch=8), capture=False)
        b = policy_batch(task, replay)
        captured = []
        hook = actor.register_forward_hook(lambda module, inputs, out: captured.append(out.detach().clone()))
        try:
            learner.imagine(b)
            original = captured[:]
            captured.clear()
            changed = copy.deepcopy(b)
            changed["tape"]["obs_tpos"][:, 1] += 5.
            learner.imagine(changed)
            torch.testing.assert_close(original[0], captured[0], atol=0, rtol=0)
            self.assertGreater(float((original[1] - captured[1]).abs().max()), 0.)
        finally:
            hook.remove()

    def test_synthetic_replay_runs_real_policy_and_critic_update(self):
        summary, trace = run_smoke()
        self.assertGreater(summary["actor_parameter_delta_l2"], 0.)
        self.assertGreater(summary["stream_metrics"]["target_stream/applied"], 0.)
        for value in summary["metrics"].values():
            self.assertTrue(torch.isfinite(torch.tensor(value)))
        self.assertTrue(any(row["observed_tts_s"] < 0 for row in trace))


if __name__ == "__main__":
    unittest.main()
