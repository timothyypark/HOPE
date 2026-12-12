import csv, json
from collections import defaultdict
from pathlib import Path
from fresh import np,batch,SEED

def timings():
    root=Path('../src/research/return_planner/20261130-spin')
    rows={(r['id'],int(r['revision'])):r for r in csv.DictReader((root/'replay/replay.csv').open()) if r['session']!='usb'}
    blocks=defaultdict(list)
    for r in csv.DictReader((root/'validation/revision_steps.csv').open()):
        key=r['id'],int(r['revision'])
        now,prev=rows[key],rows[(key[0],key[1]-1)]
        latency=float(now['clock'])-float(now['source'])-float(r['publish_lead_ms'])/1000
        gap=float(now['source'])-float(prev['source'])
        blocks[key[0]].append((gap,latency))
    return [np.array(b) for b in blocks.values()]

def stress(prefix=""):
    rng=np.random.default_rng(SEED+3+(100 if prefix else 0))
    x=np.load(prefix+'fresh_inputs.npz')
    cam=x['camera'].copy()
    # Interrupt or bias a short segment, scheduled relative to launch.
    for i in range(len(cam)):
        k=rng.integers(75,150)
        if i%2:cam[i,k:k+18]=np.nan
        else:cam[i,k:k+18,1]+=rng.choice([-.012,.012])
    p,off=batch(cam,'first-valid-ft48-spin')
    np.savez(prefix+'disturbed.npz',packets=p,offsets=off,**{k:x[k] for k in ('truth','incoming','rows','family')})
if __name__=='__main__':
    blocks=timings()
    print(len(blocks),np.percentile(np.vstack(blocks),[0,50,90,100],axis=0),flush=True)
    stress()
