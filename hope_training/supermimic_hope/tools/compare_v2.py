"""Compare v2 mailbox and four-stroke accepted commands at each tick of paired prefixes.

Use the native conversion probe CSV, not policy performance data. Each pair has
one HOME and physical launch. Replay each pair in a separate receiver session.
"""
import csv
import json
from pathlib import Path
import subprocess
import sys

import numpy as np


def run_stream(root, cfg, lines, shortening=False, lock=0):
    keys = ("home_y", "plane_x", "split_y", "freeze_s", "step_fh_y", "step_bh_y",
            "boundary_width_m", "clear_packets", "lead_upper_s", "radius_m",
            "lock_lead_s", "boundary_lock_lead_s", "position_support", "velocity_support")
    header = " ".join(str(x) for key in keys for x in np.ravel(cfg[key]))
    cmd = [root/"receiver-new", f"--{lock}" if lock else "--shortening" if shortening else "--continuous"]
    if lock == "resolved80":
        cmd = [root/"receiver-resolved","--resolved80",root/"benchmark/hope_ws/src/hope_planner_cpp/config"]
    raw = subprocess.check_output(cmd,
                                  input="\n".join([header, *lines])+"\n", text=True)
    return np.loadtxt(raw.splitlines())


def main(root, continuous=False, shortening=False):
    from build_planner import shortening_timeline
    sys.path.insert(0, str(root / "bank/hope_training/supermimic_hope"))
    from supermimic_hope.core.causal_stream import timeline, DATA

    cfg = json.loads((DATA / "contract.json").read_text())
    rows = list(csv.DictReader((root / "conversion/probe.csv").open()))
    lines, refs = [], []
    for i in range(0, len(rows), 2):
        pair = rows[i:i+2]
        ticks = round((float(pair[-1]["contact_ns"])-1.8e18)/2e7)+1
        assert 10 <= ticks <= 61
        home = [.08, .15, .20][int(pair[0]["mode"])] - .58
        for scenario in ("prefix", "late_first", "loss", "reorder", "side", "stale", "reacquire"):
            events, wire = [], {}
            for j, row in enumerate(pair):
                if row["decoded"] != "1" or (scenario == "loss" and j == 1):
                    continue
                source = (int(row["cutoff_ns"])-1800000000000000000)/1e9
                arrive = round(source/.02)+2
                if j == 0 and scenario == "late_first":
                    arrive += 1
                if scenario == "stale" and j == 1:
                    arrive += 3
                if scenario == "reacquire" and j == 1:
                    arrive += 1
                event = np.zeros(17)
                event[0], event[4] = arrive*.02 - .035, float(row["deadline"]) - 1.8e9
                event[6:8] = float(row["ry"]), float(row["rz"])
                if scenario == "side" and j == 1:
                    event[6] = -.80 if event[6] > -.70 else -.60
                event[14:17] = [float(row[k]) for k in ("rvx","rvy","rvz")]
                events.append(event)
                msg = [int(row["schema"]),1,1 if event[6]>-.7 else -1,float(row["rx"]),
                       event[6],event[7]+.76,*event[14:17],event[4]-source,float(row["deadline"]),
                       0,1800000000,round(source*1e9),j+1,i//2+1,j+1,round(source*300)+1,source,7]
                if continuous:
                    # Re-encode the solve as fixed HOME at this plane for the entire flight.
                    msg[0] = 4
                if msg[0] == 5:
                    msg.extend([home,int(row["mode"])])
                wire[arrive] = msg
                if scenario == "reorder" and j == 0:
                    wire[arrive+1] = wire[arrive+5] = msg
            batch = np.asarray(events).reshape(-1,17)
            seq = shortening_timeline(timeline, batch, cfg)[:ticks] if shortening else timeline(batch, cfg, ticks=ticks)
            for k, packet in enumerate(seq):
                w = wire.get(k, [])
                lines.append(" ".join(map(str, [k,len(w),*([home] if continuous and k == 0 else []),*w])))
                updated = bool(packet[9]) and (k == 0 or not np.array_equal(seq[k-1, :7], packet[:7]))
                refs.append((i//2+1, scenario, k, home, packet, updated))
    if continuous:
        actual = run_stream(root, cfg, lines, shortening)
    else:
        raw = subprocess.check_output([root/"receiver"], input="\n".join(lines)+"\n", text=True, stderr=subprocess.PIPE)
        actual = np.loadtxt(raw.splitlines())
    counts = {}
    with (root/("shortening_ticks.csv" if shortening else "stream_ticks.csv" if continuous else "tick_comparison.csv")).open("w") as f:
        writer = csv.writer(f)
        writer.writerow(["flight","case","tick","receiver_revision","visible","training_visible",
                         "position_m","velocity_mps","time_s","receiver_change","actor_change","match"])
        for (flight, case, k, home, packet, updated), a in zip(refs, actual, strict=True):
            visible = bool(a[0])
            if k == 0:
                last_revision = 0
            accepted = visible and a[2] != last_revision
            last_revision = a[2]
            ok = visible == bool(packet[9]) and updated == accepted
            if continuous:
                ok = ok and a[10] == packet[8]
            errors = []
            if visible and packet[9]:
                errors = [max(abs(a[3:6]-(0 if continuous else [home,cfg["home_y"],0])-packet[:3])),
                          max(abs(a[6:9]-packet[3:6])), abs(a[9]-(packet[6]-k*.02))]
                ok = ok and a[1] == flight and max(errors) < 2e-5
            writer.writerow([flight,case,k,int(a[2]),int(visible),int(packet[9]),*(errors or [""]*3),int(accepted),int(updated),int(ok)])
            n = counts.setdefault(case, [0,0])
            n[0] += 1
            n[1] += int(not ok)
    print(json.dumps(counts))
    if continuous and any(bad for _, bad in counts.values()):
        raise SystemExit("receiver mismatch")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), "--continuous" in sys.argv or "--shortening" in sys.argv, "--shortening" in sys.argv)
