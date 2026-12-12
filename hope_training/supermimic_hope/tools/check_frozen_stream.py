"""Verify scratch runtime with frozen random weights and learn=False. Never train."""
import json
import sys
from pathlib import Path
import torch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluate import from_dict
from supermimic_hope.core.trainer import TrainCfg, Trainer


@torch.no_grad()
def check(path):
    cfg = from_dict(TrainCfg, json.loads(path.read_text())["config"])
    assert cfg.resume is None and cfg.frames == 10
    # Avoid capturing any learner graphs during construction.
    cfg.capture = False
    model = Trainer(cfg)
    modules = [model.actor,model.actor_ema,model.f,model.critic]
    before = [[v.clone() for v in m.state_dict().values()] for m in modules]
    model.collect(96, noise=0, learn=False)
    assert not model.iteration
    for m, old in zip(modules,before):
        assert all(torch.equal(x,y) for x,y in zip(m.state_dict().values(),old,strict=True))
    data = model.tape.data
    def get(key):
        return data[key][:96]
    frame = get("frame")
    assert frame.shape == (96,128,110) and get("qdes").shape == (96,128,31)
    for key in ("frame","qdes","s","a"):
        assert torch.isfinite(get(key)).all()
    torch.testing.assert_close(frame[..., -4:-1],get("tape/obs_tvel"))
    torch.testing.assert_close(frame[..., -1],get("tape/obs_tts"))
    shown = get("tape/target_available").bool()
    shot = get("tape/target_shot")
    active = shown[1:] & shown[:-1] & (shot[1:]==shot[:-1])
    change = (frame[1:,:,-4:-1]!=frame[:-1,:,-4:-1]).any(-1)
    delta = torch.diff(frame[...,-1],dim=0)
    assert (active & change).any() and (delta[active]<0).all()
    print(json.dumps(dict(frames=frame.shape[0]*frame.shape[1],changes=int((active&change).sum()),
                          increasing=int((delta[active]>=0).sum()),iterations=model.iteration)))


if __name__ == "__main__":
    check(Path(sys.argv[1]))
