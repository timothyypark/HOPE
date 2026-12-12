"""Replay field estimates and inferred publication times. No scoring truth enters commands."""
import csv, json, sys
from pathlib import Path
from collections import defaultdict
from fresh import np,solve
from committed import commit,public
sys.path.insert(0,str(Path('../bank/hope_training/supermimic_hope').resolve()))
from supermimic_hope.core import causal_stream as cs
root=Path('../src/research/return_planner/20261130-spin')
def read(path):
    return list(csv.DictReader((root/path).open()))
leads={(r['id'],r['revision']):float(r['publish_lead_ms'])/1000 for r in read('validation/revision_steps.csv')}
groups=defaultdict(list)
for r in read('replay/replay.csv'):
    if r['split']=='1130':
        groups[r['id']].append(r)
groups={k:sorted(v,key=lambda x:int(x['revision'])) for k,v in groups.items() if len(v)>1}
assert len(groups)==56
flight,offsets,origins=[],[0],[]
stale=reordered=0
for key,rows in groups.items():
    origin=float(rows[0]['source'])
    origins.append(origin)
    previous=-1
    for r in rows:
        src=float(r['source'])
        deadline=float(r['clock'])
        # Initial publication time is unavailable. Use a modeled 10 ms + 25 ms network.
        receipt=(deadline-leads[key,r['revision']] if r['revision']!='1' else src+.010)+.025
        if receipt-src>.060:
            stale+=1
            continue
        if receipt<previous:
            reordered+=1
            continue
        previous=receipt
        x=np.zeros(20)
        x[0]=receipt-origin-.035
        x[4]=deadline-origin
        x[5:11]=[float(r[k+a]) for k in ('p','v') for a in 'xyz']
        x[17:]=[float(r['native'+a]) for a in 'xyz']
        flight.append(x)
    offsets.append(len(flight))
p=np.array(flight)
p[:,13:17]=solve(p[:,[5,6,7,8,9,10,17,18,19]])
z=dict(packets=p,offsets=np.array(offsets),truth=np.full((56,1),1.2))
cfg=json.loads((cs.DATA/'contract.json').read_text())
raw,aux=public(z,np.arange(56),cfg,cs)
out=commit(raw,aux,resolve='locked')[0, :, ::-1]
visible=out[:,:,9]>0
dds=np.diff(out[:,:,6],axis=1)
changes=(np.diff(out[:,:,:6],axis=1)!=0).any(-1)&visible[:,:-1]
lead=out[:,:-1,6]+1.2-np.arange(1,61)*.02
assert (dds[visible[:,:-1]]<.020).all()
assert (dds[visible[:,:-1]&(lead<=.08-1e-6)]==0).all()
stats=dict(flights=len(groups),visible=int(visible.any(1).sum()),stale=stale,reordered=reordered,
           revised=int(changes.any(1).sum()),updates=int(changes.sum()),after_lock=int((changes&(lead<=.08)).sum()))
np.savez("field_replay.npz",id=list(groups),obs=out,origins=origins)
Path("field.json").write_text(json.dumps(stats,indent=2)+"\n")
print(stats)
