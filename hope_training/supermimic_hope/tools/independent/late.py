"""Frozen EMA only. Run from ROOT/independent with ROOT/trainer/bin/python."""
from pathlib import Path
import copy
import hashlib
import json
import os
import sys
import numpy as np
import torch

root = Path("../benchmark/hope_training/supermimic_hope").resolve()
source = root / "tools/real/paired_stream.py"
assert hashlib.sha256(source.read_bytes()).hexdigest() == "124ba468db371bfb967944c8493524e53086a3000ad921771b82b16d05b133bb"
assert hashlib.file_digest(open("../model_100000.pt","rb"),"sha256").hexdigest() == "b55827d0b7447c3e12083aa55cb3aa9c10c346fceeb095b840aca169bb2bac89"
os.environ["HOPE_EXPERIMENT_TWO_PACKET"] = "1"
os.environ["HOPE_VERIFIED_TEACHER_CACHE"] = str(Path("../teachers").resolve())
sys.path.insert(0,str(root))
from supermimic_hope.core import causal_stream as stream, mixed_six
torch.manual_seed(37)
np.random.seed(37)
# deadline lock, position freeze, velocity freeze in ms, taper, time projection
plans = dict(B=(80,40,40,False,True), C=(120,40,60,False,True),
             D=(120,40,60,True,True), E=(160,40,80,True,True),
             open120=(120,0,0,False,True), taper120=(120,0,0,True,True),
             pos120=(120,0,60,True,True), taper80=(80,0,0,True,True),
             plane120=(120,0,0,True,False))
if os.environ.get("FOLLOWUP"):
    plans = dict(open120=plans["open120"], C=plans["C"], D=plans["D"], taper120=plans["taper120"],
                 closed120=(120,40,40,False,True), open80=(80,0,0,False,True),
                 open40=(40,0,0,False,True), holdvel=(120,0,60,False,True),
                 plane120=plans["plane120"])
confidence_run = bool(os.environ.get("CONFIDENCE"))
if confidence_run:
    from confidence import Confidence
    plans = {f"{kind}{clock}{suffix}": (clock,0,0,False,True,kind=="weighted",bool(suffix))
             for clock in (80,120) for suffix in ("","_spike") for kind in ("open","weighted")}
original = stream.timeline
def zero(events,cfg,*args,**kwargs):
    return original(events,dict(cfg,freeze_s=0.),*args,**kwargs)


def forecasts(bank):
    with mixed_six.flight_archive("heldout") as z:
        p, off, truth, match, vel = (z[k] for k in ("packets","offsets","truth","match","target_velocity"))
    ids = np.flatnonzero(match)
    assert len(ids) == len(bank.raw_rows) == 852
    np.testing.assert_allclose(truth[ids, 0] - np.rint(truth[ids,0]/.02)*.02, bank.contact_offset.cpu(), atol=1e-6)
    # Align for scoring only, as in CausalBank. The filter never sees truth.
    aux = np.zeros((*bank.tables.shape[:2], 4))
    errors = []
    for j,i in enumerate(ids):
        flight = p[off[i]:off[i+1]]
        t = round(truth[i,0]/.02)
        for e in flight[flight[:,13] == 1]:
            k = int(np.ceil((e[0]+.035)/.02-1e-8))
            if 0 <= t-k < aux.shape[1]:
                aux[j,t-k] = [e[4]-t*.02,*e[8:11]]
            errors.append([j,truth[i,0]-k*.02,np.linalg.norm(e[5:8]-truth[i,1:])*1000,
                           np.linalg.norm(e[14:17]-vel[i]),abs(e[4]-truth[i,0])*1000])
    np.savetxt("forecast.csv",errors,delimiter=",",header="index,lead,position_mm,velocity_mps,clock_ms",comments="")
    return aux


def limit(v, cap):
    return v*np.minimum(1.,cap[...,None]/np.maximum(1e-10,np.linalg.norm(v,axis=-1,keepdims=True)))


def filtered(bank, aux, clock, pos, vel, taper, project, weighted=False, spike=False):
    out = copy.copy(bank)
    raw = bank.pose_tables.cpu().numpy()
    a = raw.copy()
    if weighted:
        filt = Confidence(a.shape[:2], int(os.environ.get("CONFIDENCE", "2")))
    hit = np.zeros(a.shape[:2], dtype=bool)
    # Tables count backwards. Only the previous accepted command and this tick's new solve are used.
    for k in range(a.shape[2]-2,-1,-1):
        old, new = a[:,:,k+1], a[:,:,k]
        seen = old[...,9] > 0
        arrival = (raw[:,:,k,:6] != raw[:,:,k+1,:6]).any(-1)
        update = seen & arrival
        lead = old[...,6]*1000 + k*20
        new[...,:7] = np.where(seen[...,None],old[...,:7],new[...,:7])
        if not update.any():
            if weighted:
                filt.valid.fill(False)
            continue
        assert (aux[:,k,1:][update.any(0)] != 0).any(axis=1).all()
        stamp = aux[None,:,k,0]
        # At most 19 ms later per tick. Tighten symmetrically on approach to lock.
        scale = np.clip((lead-clock)/(200-clock),0,1)
        correction = np.clip(stamp-old[...,6],-.060*scale,.019*scale)
        new[...,6] += np.where(update,correction,0)
        goal = raw[:,:,k,:3].astype(float)
        if project:
            # Local ballistic approximation at the committed instant. Avoid long extrapolations.
            dt = np.clip(new[...,6]-stamp,-.04,.04)
            goal += aux[None,:,k,1:]*dt[...,None]
            goal[...,2] -= 4.905*dt**2
        dp = goal-old[...,:3]
        dv = raw[:,:,k,3:6]-old[...,3:6]
        if confidence_run:
            inject = update & ~hit & (lead>40) & (lead<=80)
            hit |= inject
            if spike:
                direction = np.where(np.arange(a.shape[1])%2,1.,-1.)
                dp[...,1] += inject*direction*.050
                dv[...,2] += inject*direction*.25
        if weighted:
            wp,wv = filt.apply(old,dp,dv,update,lead)
            use = (lead <= int(os.environ.get("WEIGHT_BELOW_MS","200")))[...,None]
            dp,dv = np.where(use,wp,dp),np.where(use,wv,dv)
        if taper:
            cap = np.interp(lead,[0,60,80,120,200],[0,.005,.010,.020,.040])
            cap[lead>200] = np.inf
            dp, dv = limit(dp,cap), limit(dv,10*cap)
        new[...,:3] += np.where((update & (lead>pos))[...,None],dp,0)
        new[...,3:6] += np.where((update & (lead>vel))[...,None],dv,0)
        assert np.all(new[...,6][seen] - old[...,6][seen] < .020)
        assert np.all(new[...,6][seen & (lead<=clock)] == old[...,6][seen & (lead<=clock)])
    out.pose_tables = torch.as_tensor(a,device=bank.tables.device)
    out.tables = out.pose_tables[0]
    out.perturbed = hit & spike
    return out


def metrics(commands, speeds, forces, packets):
    q, v, f = [torch.stack(x,1).cpu().numpy() for x in (commands,speeds,forces)]
    assert all(np.isfinite(x).all() for x in (q,v,f))
    def peak(x):
        return np.abs(x).max((1,2))
    late = packets[:,:3,:6]
    return dict(before_pos=peak(late[:,1:2,:3]-late[:,2:3,:3]),
                before_vel=peak(late[:,1:2,3:]-late[:,2:3,3:]),
                cmd_jerk=peak(np.diff(q,n=3,axis=1)/.02**3),
                step=peak(np.diff(q,axis=1)),acc=peak(np.diff(v,axis=1)/.02),
                jerk=peak(np.diff(v,n=2,axis=1)/.02**2),
                saturated=(f>=.9999).any((1,2)).astype(int),
                late_pos=peak(np.diff(late[:,:,:3],axis=1)),
                late_vel=peak(np.diff(late[:,:,3:],axis=1)))


text = source.read_text()
a = text.index("    for mode, variant, first")
b = text.index("        modes[mode] = CausalBank(",a)
text = text[:a]+'''    for mode, variant, first in (("zero","delayed",False),):
        stream.timeline = zero
'''+text[b:]
idx = text.index("    rng =")
text = text[:idx]+'''    aux = forecasts(base)
    for key, spec in plans.items():
        modes[key] = filtered(modes["zero"],aux,*spec)
    import warp as wp
    force = wp.to_torch(sim.d.actuator_force)
    limits = torch.as_tensor(sim.model.actuator_forcerange[:,1],device=cfg.device)
    assert (limits>0).all()
'''+text[idx:]
text = text.replace("states, racket_positions = [], []","states, racket_positions = [], []\n            commands, speeds, forces = [], [], []")
text = text.replace("                previous_command = cmd",'''                if STRIKE_FRAME-8 <= tick < STRIKE_FRAME:
                    commands.append(cmd.clone())
                    speeds.append(state[:,44:].clone())
                    forces.append(force.abs()/limits)
                previous_command = cmd''')
text = text.replace("            first_sides =", "            measure = metrics(commands,speeds,forces,packets)\n            first_sides =")
text = text.replace("                        mode=mode,", "                        mode=mode, **{k:v[j] for k,v in measure.items()},")
if confidence_run:
    text = text.replace("            first_sides =", """            measure["perturbed"] = (bank.perturbed[task.causal_pose.clamp_min(0).cpu().numpy(),idx.cpu().numpy()].astype(int)
                if hasattr(bank,"perturbed") else np.zeros(n,dtype=int))
            first_sides =""")
sys.argv=[str(source),"../model_100000.pt","--worlds","128","--out",os.environ.get("OUTPUT","late.csv")]
__file__=str(source)
exec(compile(text,str(source),"exec"))
