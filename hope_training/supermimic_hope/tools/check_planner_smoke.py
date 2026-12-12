"""Check scratch checkpoints and compare raw ONNX with live, frozen rollout histories."""
import json
from pathlib import Path
import sys

import numpy as np
import onnxruntime as ort
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluate import from_dict
from supermimic_hope.core.trainer import TrainCfg, Trainer


@torch.no_grad()
def main(folder):
    path = folder / "model_20.pt"
    cfg = from_dict(TrainCfg, json.loads((folder / "config.json").read_text()))
    relocated = folder.parent / Path(cfg.task.planner_bank).name
    if relocated.is_file():
        import hashlib
        hashes = json.loads((folder / "run_provenance.json").read_text())["asset_files_sha256"]
        assert hashlib.sha256(relocated.read_bytes()).hexdigest() == hashes[cfg.task.planner_bank]
        cfg.task.planner_bank = str(relocated)
    assert cfg.resume is None and cfg.frames == 10
    model = Trainer(cfg)
    model.load(path)
    assert model.iteration == 20
    prev, final = [torch.load(folder / f"model_{i}.pt", map_location="cpu", weights_only=True)
                   for i in (10, 20)]
    for name, module in (("actor", model.actor), ("actor_ema", model.actor_ema),
                         ("critic", model.critic), ("dynamics", model.f)):
        for k, v in module.state_dict().items():
            assert torch.isfinite(v).all() and torch.equal(v.cpu(), final[name][k])
        assert any(not torch.equal(prev[name][k], final[name][k]) for k in final[name] if "weight" in k)
    for key in ("opt_pi", "opt_v", "opt_wm"):
        assert final[key]["state"]
        for state in final[key]["state"].values():
            assert all(torch.isfinite(x).all() for x in state.values() if torch.is_tensor(x))
    session = ort.InferenceSession(str(folder / "exported/policy.onnx"), providers=["CPUExecutionProvider"])
    model.collect(50, noise=0, learn=False)
    tape = model.tape.data
    frames = tape["frame"][:50]
    assert frames.shape[-1] == 110
    torch.testing.assert_close(frames[..., -4:-1], tape["tape/obs_tvel"][:50])
    torch.testing.assert_close(frames[..., -1], tape["tape/obs_tts"][:50])
    shot = tape["tape/target_shot"][:50]
    visible = tape["tape/target_available"][:50].bool()
    changed = (frames[1:, :, -4:-1] != frames[:-1, :, -4:-1]).any(-1)
    count = int(((shot[1:] == shot[:-1]) & visible[1:] & visible[:-1] & changed).sum())
    assert count > 0
    history = model.history
    tf32 = model.actor(history).cpu().numpy()
    torch.backends.cuda.matmul.allow_tf32 = False
    expected = model.actor(history).cpu().numpy()
    actual = np.vstack([session.run(None, {"obs": x.reshape(1, -1), "time_step": np.zeros((1, 1), "f")})[0]
                        for x in history.cpu().numpy()])
    np.testing.assert_allclose(actual, expected, atol=2e-5, rtol=1e-5)
    assert actual.shape == (cfg.num_envs, 31)
    print(json.dumps(dict(histories=len(history), velocity_changes=count,
                          max_tf32_difference=float(abs(actual-tf32).max()), max_abs_error=float(abs(actual-expected).max()), iteration=model.iteration)))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
