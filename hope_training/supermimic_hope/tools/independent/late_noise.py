"""Quantify absolute error and consecutive-revision changes on matched holdout packets."""
import sys
import json
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path("../benchmark/hope_training/supermimic_hope").resolve()))
from supermimic_hope.core.mixed_six import flight_archive

with flight_archive("heldout") as z:
    p, offsets, match, truth, goal = (z[k] for k in ("packets","offsets","match","truth","target_velocity"))
index = np.repeat(np.arange(len(match)),np.diff(offsets))
valid = (p[:,13]==1) & match[index]
p, index = p[valid], index[valid]
tick = np.ceil((p[:,0]+.035)/.02 - 1e-8).astype(int)
lead = truth[index,0] - tick*.02
def norm(x):
    return np.linalg.norm(x,axis=1)
def change(x):
    return norm(np.diff(x,axis=0,prepend=x[:1]))
same = np.r_[False,(np.diff(index)==0) & (np.diff(tick)==1)]
values = np.column_stack([1000*norm(p[:,5:8]-truth[index,1:]),norm(p[:,14:]-goal[index]),
                          1000*abs(p[:,4]-truth[index,0]),1000*change(p[:,5:8]),change(p[:,14:])])
stats={}
for lo,hi in [(0,20),(20,40),(40,80),(80,120),(120,200),(200,300)]:
    keep = (lead>=lo/1000)&(lead<hi/1000)
    m = np.column_stack([np.percentile(values[keep,:3],[50,90],axis=0),
                         np.percentile(values[keep & same,3:],[50,90],axis=0)])
    stats[f"{lo}-{hi}"] = dict(packets=int(keep.sum()), consecutive=int((keep&same).sum()),
                              median=m[0].tolist(), p90=m[1].tolist())
    print(lo,m.round(5))
Path("noise.json").write_text(json.dumps(stats,indent=2)+"\n")
