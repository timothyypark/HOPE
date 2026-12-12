"""Matched per-serve comparison. Run in the local independent evidence directory."""
import csv
import json
from pathlib import Path

import numpy as np


def review(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    result = {}
    for ms in (80,120):
        for suffix in ("","_spike"):
            groups = [{int(r["row"]):r for r in rows if r["mode"]==kind+str(ms)+suffix}
                      for kind in ("open","weighted")]
            assert len(groups[0]) == 852 and groups[0].keys()==groups[1].keys()
            def column(group,key):
                return np.array([float(group[i][key]) for i in sorted(group)])
            np.testing.assert_array_equal(*(column(g,"perturbed") for g in groups))
            diff = column(groups[1],"legal_return")-column(groups[0],"legal_return")
            stats = dict(gains=int((diff>0).sum()),losses=int((diff<0).sum()),
                         injected=int(column(groups[0],"perturbed").sum()))
            for kind,g in zip(("open","weighted"),groups):
                stats[kind] = dict(contacts=int(column(g,"mesh_contact").sum()),
                                   legal=int(column(g,"legal_return").sum()),
                                   **{k:round(float(np.percentile(column(g,k),95)),5)
                                      for k in ("step","cmd_jerk","jerk","acc")})
            result[str(ms)+suffix] = stats
    return result


if __name__ == "__main__":
    out = {name:review(Path(name+".csv")) for name in ("confidence","wide","last80")}
    Path("confidence_report.json").write_text(json.dumps(out,indent=2)+"\n")
    for name,results in out.items():
        for k,v in results.items():
            print(name,k,v["injected"],v["gains"],v["losses"],
                  [(v[x]["legal"],v[x]["cmd_jerk"]) for x in ("open","weighted")])
