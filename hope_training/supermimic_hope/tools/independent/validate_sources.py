"""Check the native inverse solve independently of the launch and actor inputs."""
import json
from pathlib import Path
import numpy as np
from fresh import solve
from committed import propagate
summary={}
for name in ['trainspin','fresh','disturbed','confirm_fresh','confirm_disturbed']:
    packet=np.load(name+'.npz')['packets']
    valid=packet[packet[:,13]==1]
    p=valid[::70]
    state=p[:,[5,6,7,8,9,10,17,18,19]]
    cmd=solve(state)
    diff=float(np.max(abs(cmd[:,1:]-p[:,14:17])))
    assert (cmd[:,0]==1).all() and diff<1e-5
    step=np.full(len(p),.015)
    moved,ok=propagate(state,step)
    back,also=propagate(moved,-step)
    err=float(np.abs(back[ok&also]-state[ok&also]).max())
    assert err<1e-6 and not propagate(state,step*3)[1].any()
    summary[name]=dict(samples=len(p),max_error_mps=diff,roundtrip=err)
print(summary)
Path('inverse_checks.json').write_text(json.dumps(summary,indent=2)+'\n')
