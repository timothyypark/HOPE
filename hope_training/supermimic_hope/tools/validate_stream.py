"""CPU-only replay to the actual 110-value observation. No optimizer or robot I/O."""
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import torch

from compare_v2 import run_stream

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from supermimic_hope.core.planner_stream import PlannerStream
from supermimic_hope.core.task import FourStrokeTask, NJ


def replay(root, shortening, lock=0):
    name = lock if lock else "shortening" if shortening else "stream_frames"
    torch.set_num_threads(1)
    bank = root / "bank/research/return_planner/dual_causal"
    cfg = json.loads((bank / "contract.json").read_text())
    if lock:
        cfg["freeze_s"] = 0.
    src = bank / "train/packets.npz"
    raw = np.load(src)
    path = root / (f"{name}.npz" if lock else "shortening40.npz" if shortening else "aligned40.npz")
    data = np.load(path)
    assert bool(data.get("shortening", False)) == shortening
    assert hashlib.sha256(src.read_bytes()).hexdigest() == data["source"]
    eligible = np.flatnonzero(raw["match"])
    np.testing.assert_array_equal(raw["rows"][eligible], data["rows"])
    indices = eligible[data["tables"][:, 0, 9] == 1]
    n = len(indices)
    opts = SimpleNamespace(planner_bank=path, target_updates=SimpleNamespace(freeze_before_s=cfg["freeze_s"]))
    assets = PROJECT.parent / "whole_body_tracking/assets/wide_stroke_v26_urdf2_plane058_20261110"
    stream = PlannerStream(opts, assets, data["rows"], data["family"], n, "cpu")
    # Select each sampleable row once, in original packet order.
    stream.trace.copy_(torch.argsort(stream.rows))
    stream.reset(torch.arange(n))
    strikes = np.rint(raw["truth"][indices, 0] / .02).astype(int)
    assert strikes.max() <= 60
    packets, offsets = raw["packets"], raw["offsets"]
    if lock=="resolved80":
        ext=np.load(root/"independent/trainspin.npz")
        np.testing.assert_array_equal(ext["offsets"],offsets)
        np.testing.assert_array_equal(ext["packets"][:,:17],packets)
        spins=ext["packets"][:,17:20]
    lines = []
    for flight, (i, strike) in enumerate(zip(indices, strikes), 1):
        wire = {}
        for j, event in enumerate(packets[offsets[i]:offsets[i+1]], 1):
            if not event[13]:
                continue
            source = event[0]
            tick = int(np.ceil((source + cfg["transport_s"] + cfg["solve_s"]) / .02 - 1e-8))
            sec, ns = divmod(round(source * 1e9), 10**9)
            side = 1 if event[6] - cfg["home_y"] <= cfg["split_y"] else -1
            wire[tick] = [4, 1, side, 0, event[6], event[7]+cfg["table_z"], *event[14:17],
                          event[4]-source, 1800000000+event[4], 0, 1800000000+sec, ns,
                          j, flight, j, int(event[1]), source, 7]
        for tick in range(strike+1):
            msg = wire.get(tick, [])
            extra = packets[offsets[i]+msg[16]-1,8:11] if lock and msg else []
            home = [-cfg["plane_x"]] if tick == 0 else []
            if lock=="resolved80" and msg:
                extra=[*extra,*spins[offsets[i]+msg[16]-1]]
            lines.append(" ".join(map(str, [tick, len(msg), *home, *msg, *extra])))
    rx = run_stream(root, cfg, lines, shortening, lock)
    assert rx.shape == (len(lines), 11)
    # Pose at HOME origin with an identity quaternion isolates the seven target channels.
    task = FourStrokeTask.__new__(FourStrokeTask)
    task.cfg, task.active = opts, torch.ones(NJ)
    task._target_stream = stream
    task._idle_pos = task._idle_vel = task.target_bias = torch.zeros(3)
    state = torch.zeros(n, 13 + 2*NJ)
    state[:, 3] = 1
    prev = torch.zeros(n, NJ)
    tape = dict(idle=torch.zeros(n), in_hold=torch.zeros(n), mocap_hold=torch.zeros(n),
                mocap_pose=state[:, :7], mocap_bias=torch.zeros(n, 3), mocap_rpy=torch.zeros(n, 3),
                q0=prev, tpos=torch.ones(n, 3), tvel=torch.ones(n, 3))
    frames = []
    for k in range(strikes.max()+1):
        task._target_tick = k
        truth = torch.from_numpy(strikes-k).float() * .02
        tape.update(tts=truth.clone(), obs_tts=truth.clone(), obs_tpos=tape["tpos"], obs_tvel=tape["tvel"])
        task._apply_target_updates(tape)
        assert torch.equal(tape["tts"], truth) and tape["tpos"].eq(1).all() and tape["tvel"].eq(1).all()
        frame = task.frame(state, prev, tape, noise=False)
        assert frame.shape == (n, 110) and frame.isfinite().all()
        frames.append(torch.cat([tape["target_available"][:, None], tape["target_updated"][:, None],
                                 frame[:, -7:]], 1).numpy())
    flights, ticks = np.where(np.arange(len(frames))[None, :] <= strikes[:, None])
    actor = np.stack(frames, 1)[flights, ticks]
    shown = rx[:, 0].astype(bool)
    updated = shown & ((ticks == 0) | (rx[:, 2] != np.roll(rx[:, 2], 1)))
    held = shown & ~updated
    delta = rx[:, 9] - np.roll(rx[:, 9], 1)
    revised = updated & (ticks > 0) & np.roll(shown, 1)
    errors = np.abs(rx[:, 3:10] - actor[:, 2:])
    ok = ((shown == actor[:, 0]) & (updated == actor[:, 1])
          & (~shown | ((rx[:, 1] == flights+1) & (errors.max(1) < 2e-5))))
    np.savetxt(root/f"{name}.csv", np.column_stack([flights+1, ticks, rx, actor, ok]),
               delimiter=",", fmt="%.10g", comments="",
               header="flight,tick,visible,id,revision,x,y,z,vx,vy,vz,tts,lock,actor_visible,update,ax,ay,az,avx,avy,avz,actor_tts,match")
    # A dry-run command sink. Keep signed post-deadline observations in the audit
    # trace, but never emit them as future strikes. Preserve original revision IDs.
    live = shown & (rx[:, 9] > 0)
    if shortening:
        tx = np.column_stack([flights+1, ticks, ticks*20, rx[:, 2:10]])[live]
        same = np.diff(tx[:, 0]) == 0
        assert len(np.unique(tx[:, 0])) == n
        assert (np.diff(tx[:, 2])[same] == 20).all()
        assert (np.diff(tx[:, -1])[same] < 0).all()
        np.savetxt(root/(f"{name}_commands.csv" if lock else "dry_run_commands.csv"), tx, delimiter=",", fmt="%.12g", comments="",
                   header="flight,tick,sim_ms,revision,x,y,z,vx,vy,vz,tts")
    summary = dict(positive_tts_ticks=int(live.sum()), flights=n, ticks=len(rx), visible=int(shown.sum()), held=int(held.sum()),
                   updates=int(revised.sum()), revised_flights=len(np.unique(flights[revised])),
                   later_countdown=int((revised & (delta > 1e-6)).sum()),
                   min_drop_ms=float(-delta[revised].max()*1000),
                   earliest_ms=float(rx[shown, 9].min()*1000),
                   early_40ms=int((rx[:, 9] < -.04).sum()),
                   median_abs_at_strike_ms=float(np.median(abs(rx[ticks == strikes[flights], 9]))*1000),
                   held_error_s=float(abs(delta[held]+.02).max()),
                   mismatches=int((~ok).sum()), max_errors=errors[shown].max(0).tolist())
    print(json.dumps(summary, indent=2))
    if shortening:
        assert (delta[held | revised] < 0).all()
        assert (np.diff(actor[:, -1])[(held | revised)[1:]] < 0).all()
    assert ok.all() and revised.any() and held.any()
    np.testing.assert_allclose(delta[held], -.02, rtol=0, atol=1e-9)
    (root/f"{name}.json").write_text(json.dumps(summary, indent=2)+"\n")


if __name__ == "__main__":
    lock = next((f"{kind}{n}" for kind in ("open","weighted","wide","lateweight") for n in (80,120)
                 if f"--{kind}{n}" in sys.argv), None)
    if "--resolved80" in sys.argv: lock="resolved80"
    replay(Path(sys.argv[1]).resolve(), bool(lock) or "--shortening" in sys.argv, lock)
