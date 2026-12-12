"""Per-row paired outcomes and motion diagnostics."""
import csv
from collections import defaultdict
import json
from pathlib import Path
import sys
import numpy as np

def report(path):
    modes = defaultdict(dict)
    for row in csv.DictReader(path.open()):
        key = int(row["row"])
        group = modes[row["mode"]]
        assert key not in group
        group[key] = row
    base = modes["delayed"]
    assert len(base) == 852
    summary = {}
    for mode, rows in modes.items():
        assert rows.keys() == base.keys()
        def col(name):
            return np.array([float(rows[k][name]) for k in base])
        diff = col("legal_return") - [int(v["legal_return"]) for v in base.values()]
        out = dict(contact=int(col("mesh_contact").sum()), legal=int(col("legal_return").sum()),
                   gains=int((diff>0).sum()), losses=int((diff<0).sum()),
                   pos_rows=int((col("late_pos")>0).sum()), vel_rows=int((col("late_vel")>0).sum()),
                   saturated=int(col("saturated").sum()))
        for key in ("step","acc","jerk"):
            out[key] = np.percentile(col(key), [50,95]).round(4).tolist()
        summary[mode] = out
        print(mode, *out.values())
    path.with_suffix(".json").write_text(json.dumps(summary,indent=2)+"\n")
    with path.with_suffix(".paired.csv").open("w") as f:
        w = csv.writer(f)
        w.writerow(["row"]+[mode+"_"+key for mode in modes for key in ("contact","legal")])
        for i in sorted(base):
            w.writerow([i]+[rows[i][key] for rows in modes.values() for key in ("mesh_contact","legal_return")])

if __name__ == "__main__":
    for name in sys.argv[1:]:
        report(Path(name))
    a = np.loadtxt("forecast.csv",delimiter=",",skiprows=1)
    stats = {}
    for low,high in [(0,20),(20,40),(40,80),(80,120),(120,200),(200,300)]:
        b = a[(a[:,1]>=low/1000)&(a[:,1]<high/1000)]
        stats[f"{low}-{high}"] = dict(rows=len(set(b[:,0])), packets=len(b),
                                     median=np.median(b[:,2:],axis=0).tolist(),
                                     p90=np.percentile(b[:,2:],90,axis=0).tolist())
    Path("forecast.json").write_text(json.dumps(stats,indent=2)+"\n")
    if Path("follow.csv").exists():
        from scipy.stats import binomtest
        modes = defaultdict(dict)
        for row in csv.DictReader(Path("follow.csv").open()):
            modes[row["mode"]][int(row["row"])] = row
        pairs = {}
        for variant, ref in [("open120","delayed"), ("open120","closed120"),
                             ("open120","holdvel"), ("open120","C"), ("taper120","D"),
                             ("open80","delayed"), ("open40","delayed")]:
            def get(mode, key):
                return np.array([float(modes[mode][i][key]) for i in sorted(modes[ref])])
            d = get(variant,"legal_return")-get(ref,"legal_return")
            gains, losses = int((d>0).sum()), int((d<0).sum())
            p = binomtest(gains,gains+losses).pvalue if gains+losses else 1.
            info = dict(gains=gains,losses=losses,paired_p=p)
            for name in (variant,ref):
                info[name] = dict(position_changes_20ms=int((get(name,"before_pos")>0).sum()),
                                  velocity_changes_20ms=int((get(name,"before_vel")>0).sum()),
                                  command_jerk=np.percentile(get(name,"cmd_jerk"),[50,95]).tolist())
            pairs[variant+"_vs_"+ref]=info
        Path("pairs.json").write_text(json.dumps(pairs,indent=2)+"\n")
