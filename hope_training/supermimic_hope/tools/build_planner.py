"""Compile Zhao four-stroke train packets independently for each cutoff."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--ms", type=int, choices=(0, 20, 40), default=40)
    args = parser.parse_args()
    sys.path.insert(0, str(args.checkout.resolve() / "hope_training/supermimic_hope"))
    from supermimic_hope.core.causal_stream import DATA, timeline

    cfg = json.loads((DATA / "contract.json").read_text())
    cfg["freeze_s"] = args.ms / 1000
    source = DATA / "train/packets.npz"
    data = np.load(source)
    rows = np.flatnonzero(data["match"])
    ids = data["rows"][rows]
    holdout = np.load(DATA / "heldout/packets.npz")["rows"]
    if np.intersect1d(ids, holdout).size:
        raise ValueError("four-stroke split overlap")
    packets, offsets = data["packets"], data["offsets"]
    tables = []
    for i in rows:
        flight = packets[offsets[i]:offsets[i+1]]
        events = flight[flight[:, 13] == 1]
        if np.any(np.diff(events[:, 0]) < 0):
            raise ValueError("unordered source")
        seq = timeline(events, cfg)
        strike = round(data["truth"][i, 0] / .02)
        ticks = strike - np.arange(61)
        table = seq[ticks.clip(0, len(seq)-1)].copy()
        table[:, 6] -= strike * .02
        table[ticks < 0] = 0
        tables.append(table)
    truth = data["truth"][rows]
    intercept = np.column_stack((np.full(len(ids), cfg["plane_x"]), truth[:, 2] - cfg["home_y"],
                                 truth[:, 3] + cfg["table_z"]))
    np.savez(args.output, intercept=intercept, contact=truth[:, 0], incoming=data["incoming"][rows],
             rows=ids, family=data["family"][rows], tables=tables,
             cutoff=cfg["freeze_s"], source=hashlib.sha256(source.read_bytes()).hexdigest(),
             physical=json.loads((DATA / "train/summary.json").read_text())["bank_sha256"])
    print(args.output, len(ids), np.bincount(data["family"][rows].astype(int)))


if __name__ == "__main__":
    main()
