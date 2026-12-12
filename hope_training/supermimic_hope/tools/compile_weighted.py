"""Apply the offline weighting rule after four-stroke public acceptance."""
import hashlib
import sys
from pathlib import Path
import numpy as np
from independent.confidence import Confidence


def build(root, kind):
    multiplier = {"open":0,"weighted":2,"wide":4,"lateweight":2}[kind]
    src = root/"bank/research/return_planner/dual_causal/train/packets.npz"
    bank = dict(np.load(root/"aligned0.npz"))
    assert float(bank["cutoff"]) == 0 and hashlib.sha256(src.read_bytes()).hexdigest() == bank["source"]
    data = np.load(src)
    raw = bank["tables"]
    aux = np.zeros((*raw.shape[:2],4))
    ids = np.flatnonzero(data["match"])
    np.testing.assert_array_equal(data["rows"][ids],bank["rows"])
    packets, off = data["packets"], data["offsets"]
    for j,i in enumerate(ids):
        strike = round(bank["contact"][j]/.02)
        for e in packets[off[i]:off[i+1]]:
            k = strike-int(np.ceil((e[0]+.035)/.02-1e-8))
            if e[13] and 0 <= k <= 60:
                aux[j,k] = [e[4]-strike*.02,*e[8:11]]
    for clock in (80,120):
        a = raw.copy()
        filt = Confidence((len(a),),multiplier)
        for k in range(59,-1,-1):
            old, new = a[:,k+1], a[:,k]
            seen = old[:,9]>0
            lead = old[:,6]*1000 + k*20
            update = seen & (raw[:,k,:6]!=raw[:,k+1,:6]).any(-1) & (lead>0)
            assert (aux[update,k,1:]!=0).any(axis=1).all()
            scale = np.clip((lead-clock)/(200-clock),0,1)
            stamp = aux[:,k,0]
            t = old[:,6]+np.clip(stamp-old[:,6],-.060*scale,.019*scale)
            dt = np.clip(t-stamp,-.04,.04)
            target = raw[:,k,:3]+aux[:,k,1:]*dt[:,None]
            target[:,2] -= 4.905*dt**2
            dp,dv = target-old[:,:3],raw[:,k,3:6]-old[:,3:6]
            if multiplier:
                wp,wv = filt.apply(old,dp,dv,update,lead)
                use = (lead <= (80 if kind=="lateweight" else 200))[:,None]
                dp,dv = np.where(use,wp,dp),np.where(use,wv,dv)
            new[seen,:7] = old[seen,:7]
            new[update,:3] += dp[update]
            new[update,3:6] += dv[update]
            new[update,6] = t[update]
        output = dict(bank,tables=a,clock_lock_ms=clock,confidence_multiplier=multiplier,weight_below_ms=80 if kind=="lateweight" else 200,shortening=True)
        np.savez(root/f"{kind}{clock}.npz",**output)


if __name__ == "__main__":
    for kind in ("open","weighted","wide","lateweight"):
        build(Path(sys.argv[1]),kind)
