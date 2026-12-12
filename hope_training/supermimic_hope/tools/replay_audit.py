"""Produce a labeled, published-only baseline and a field revision audit."""
import csv
from collections import defaultdict, Counter
import json
from pathlib import Path
import sys
import numpy as np


def read(path):
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def main(root):
    evidence = root / "benchmark/docs/worklog/evidence/ft48-angle-action-s17"
    rows = read(evidence / "stream-1200.csv")
    assert len({r["id"] for r in rows}) == len(rows) == 1200
    counts = Counter()
    with (root / "earlier_ab_only.csv").open("w") as f:
        out = csv.writer(f)
        out.writerow(["serve", "contact", "legal", "earlier_ab_outcome"])
        for r in rows:
            hit, legal = int(r["action_touch"]), int(r["action_legal"])
            assert legal <= hit
            outcome = "legal" if legal else "unresolved" if hit else "miss"
            counts[outcome] += 1
            out.writerow([r["id"], hit, legal, outcome])

    field = root / "src/research/return_planner/20261130-spin"
    records = {(r["id"], int(r["revision"])): r for r in read(field / "replay/replay.csv")
               if r["session"] != "usb"}
    grouped = defaultdict(list)
    for step in read(field / "validation/revision_steps.csv"):
        key, rev = step["id"], int(step["revision"])
        now, prev = records[key, rev], records[key, rev-1]
        lead = float(step["publish_lead_ms"])
        delta = lambda k: float(now[k]) - float(prev[k])
        grouped[str(np.searchsorted([40, 100, 200], lead, side="right"))].append([
            1000*delta("source"), 1000*(float(now["clock"])-float(now["source"]))-lead,
            1000*abs(delta("clock")), 100*np.hypot(delta("py"), delta("pz")),
            float(step["installed_delta_mps"]), now["adopted"] == "0"])
    stats = {}
    for k, group in grouped.items():
        x = np.asarray(group)
        stats[k] = dict(n=len(x), median_p90=np.percentile(x[:, :5], [50,90], axis=0).tolist(),
                        not_adopted=x[:, 5].mean(), source_gap_over_40ms=(x[:, 0] > 40.1).mean())

    b = root / "bank/hope_training/whole_body_tracking/assets"
    hold = np.load(b / "mixed_six_ft48/flights/heldout/packets.npz")
    physical = np.load(next(b.glob("wide_stroke_v26_urdf2_plane058_20261110/physical_tuple_bank.npz")))
    parents = np.load(root / "data/bank/parent.npy")
    codes = np.load(root / "data/bank/codes.npy")
    test = hold["rows"][hold["match"] & ~hold["edge_generated"]]
    assert len(test) == 724 and hold["match"].sum() == 852
    held = physical["physics_parent_row"][test]
    assert not np.intersect1d(held, parents).size
    seq = np.load(root / "aligned40.npz")["tables"]
    changed = {ms: int(np.any(seq != np.load(root/f"aligned{ms}.npz")["tables"], axis=(1,2)).sum())
               for ms in (20, 0)}
    print(json.dumps(dict(earlier_ab_only=counts, lead_bins_ms=[40,100,200],
                          columns=["source_interval_ms","inferred_source_to_publish_ms",
                                   "abs_deadline_change_ms","yz_change_cm","command_change_mps"],
                          field=stats, expanded_parents=len(np.unique(parents)), held_parent_overlap=0,
                          shared_names_all_poses=int(np.isin(codes,[0,1,3]).all(1).sum()),
                          different_tables_vs_40ms=changed), indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
