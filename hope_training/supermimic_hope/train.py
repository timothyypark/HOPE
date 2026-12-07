"""Train the HOPE four-stroke policy with SuperMimic (standalone: MuJoCo-Warp + PyTorch, no Isaac).

    python train.py device=cuda:1 run_name=four_stroke max_iterations=40000

Any ``TrainCfg`` field can be set as ``key=value``; nested ones as ``learn.batch=2048``,
``task.plane_probability=0.35``, ``sim.friction=[0.3,1.2]``.
"""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
deps = Path(os.environ.get("HOPE_SUPERMIMIC_DEPS", Path.home() / ".local/share/hope-supermimic/deps"))
if deps.is_dir():
    sys.path.insert(0, str(deps))


from supermimic_hope.core.run_config import apply_overrides, file_sha256, preflight, resolve_launch


def main(argv=None):
    from supermimic_hope.core.trainer import TrainCfg, Trainer

    args = list(sys.argv[1:] if argv is None else argv)
    dry_run, check = "--dry-run" in args, "--preflight" in args
    from_scratch = "--from-scratch" in args
    args = [a for a in args if a not in {"--dry-run", "--preflight", "--from-scratch"}]
    cfg, receipt = resolve_launch(TrainCfg(), args, from_scratch=from_scratch)
    receipt["source_files_sha256"] = {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted([ROOT / "train.py", *ROOT.glob("train*.sh"), *ROOT.glob("supermimic_hope/**/*.py")])}
    receipt["upstream_training_source"] = json.loads((ROOT / "configs/continuous_targets/source.json").read_text())
    snapshot = ROOT.parents[1] / "SOURCE_SNAPSHOT.json"
    if snapshot.is_file():
        receipt["source_snapshot"] = json.loads(snapshot.read_text())
    if dry_run:
        print(json.dumps({"config": asdict(cfg), "provenance": receipt}, indent=2))
        return 0
    report = preflight(cfg, ROOT)
    if check:
        print(json.dumps(report, indent=2))
        return 0 if report["ready"] else 2
    if not report["ready"]:
        raise SystemExit("Training inputs are not ready:\n" + json.dumps(report, indent=2))
    if cfg.out and Path(cfg.out).exists():
        raise SystemExit("Use a new output directory; existing training runs are never overwritten")
    receipt["asset_files_sha256"] = {p: file_sha256(p) for p in report["required_files"]}
    receipt["preflight"] = report
    trainer = Trainer(cfg)
    trainer.run_provenance = receipt
    if cfg.resume:
        trainer.load(cfg.resume)
    out = trainer.train()
    print(f"[supermimic] finished: {out}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
