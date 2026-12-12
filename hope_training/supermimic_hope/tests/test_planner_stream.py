import hashlib
import numpy as np
import pytest
import torch

from supermimic_hope.core.planner_stream import PlannerStream
from supermimic_hope.core.task import TaskCfg


def fixture(tmp_path, cutoff=.04):
    (tmp_path / "physical_tuple_bank.npz").write_bytes(b"test")
    cfg = TaskCfg(planner_bank=str(tmp_path / "table.npz"))
    tables = np.zeros((4, 61, 10), np.float32)
    tables[:, :4, 9] = 1
    tables[:, :4, 6] = .005
    tables[:, :4, 0] = .58
    tables[:, :2, 3] = 2
    rows = np.arange(4)
    np.savez(cfg.planner_bank, cutoff=cutoff, physical=hashlib.sha256(b"test").hexdigest(),
             rows=rows, family=rows, tables=tables, contact=np.full(4, .403),
             incoming=np.zeros((4,6)), intercept=np.ones((4,3)))
    return PlannerStream(cfg, tmp_path, rows, rows, 4, "cpu")


def test_recompile_required(tmp_path):
    with pytest.raises(ValueError, match="regenerate"):
        fixture(tmp_path, .02)


def test_delayed_first_revision_countdown_and_reset(tmp_path):
    stream = fixture(tmp_path)
    ids = torch.arange(4)
    assert torch.equal(stream.draw(ids, ids, torch.zeros(4)), ids)
    stream.reset(ids)
    truth = torch.ones(4,3)
    for i in range(6):
        r = stream.observe(i, truth, truth, torch.full((4,), .08-.02*i), ids >= 0)
        assert r["available"].all().item() == (i > 0)
        assert r["updated"].all().item() == (i in (1,3))
        if i:
            torch.testing.assert_close(r["tts"], torch.full((4,), .085-.02*i))
    assert r["velocity"][0,0] == 2
    assert torch.all(truth == 1)
    stream.reset(ids[:1])
    assert stream.shot.tolist() == [2,1,1,1]
    assert stream.revision.tolist() == [0,2,2,2]
