"""Pair the observed contacts with isolated ball replays of planned and measured strikes."""
import argparse
from collections import Counter
import csv
import ctypes as c
import json
from pathlib import Path
import sys

import numpy as np
import mujoco

def model():
    root=Path("../benchmark").resolve()
    sys.path.insert(0,str(root/"a3_deploy/a3_deploy_example/scripts"))
    from runner_sim_profile import apply_hope_contact_profile
    from validate_spin001_serve_mujoco import _compile_model
    m,_=_compile_model(root/"a3_deploy/A3_MuJoCo_Sim/aimrt_mujoco_sim/src/models/bin/cfg/model/a3_pingpong/a3_pingpong.xml")
    apply_hope_contact_profile(m)
    assert abs(m.opt.timestep-.001)<1e-10
    return m

def incoming(launch):
    x=np.array(launch["launch"]+launch["initial_spin"],float)
    x[2]+=.76
    return track(x,2000)

def track(x,n):
    out=np.empty((n,11))
    size=lib.track(m._address,np.ascontiguousarray(x,dtype=float),out,n)
    assert 0<size<=n and np.isfinite(out[:size]).all()
    return out[:size]

def vec(r,prefix):
    return np.array([float(r[prefix+"_"+k]) for k in "xyz"])

def replay(ball,p,v,n):
    x=np.empty(9)
    lib.impulse(np.ascontiguousarray(ball[:9]), np.concatenate([p,v,n]), x)
    flight=track(x,1500)
    for i in range(1,len(flight)):
        a,b=flight[i-1],flight[i]
        if b[10]>0:
            return "net"
        if b[9]>0:
            return "legal" if b[0]>1.37 and b[0]<2.74 and -1.525<b[1]<0 else "unresolved"
        if a[2]>=.78>b[2]:
            if b[0]>2.74:
                return "long"
            if b[0]>1.37 and not -1.525<b[1]<0:
                return "wide"
            if b[0]<1.37:
                return "unresolved"
    return "unresolved"

def rows(p):
    with p.open() as f:
        return list(csv.DictReader(f))

def analyze(folder,launches):
    run=json.loads((folder/"run.json").read_text())
    assert run["return_code"]==0
    size=run["per_shard"]
    def shard_results(shard):
        results=[]
        prefix=folder/f"env-{shard}"
        shots=rows(Path(str(prefix)+"-results.csv"))
        assert len(shots)==size
        kin={(int(r["shot"]),r["event"]):r for r in rows(Path(str(prefix)+"-kinematics.csv"))}
        start_ms=20000
        for i,r in enumerate(shots,1):
            assert int(r["shot"])==i and r["started"]=="1"
            launch=launches[shard*200+i-1]
            touch=int(r["contacts"])>0
            legal=int(r["legal"])
            assert not legal or touch
            contact=kin.get((i,"contact"))
            target=contact or kin.get((i,"planned"))
            cmd=actual=""
            gap=speed=angle=timing=None
            flight=incoming(launch)
            valid_incoming=bool(np.any((flight[:,0]<=0)&(flight[:,9]==1)&(flight[:,10]==0)&(flight[:,2]>.78)))
            if target:
                k=round(float(target["deadline"])*1000)-start_ms
                if 0<=k<len(flight):
                    p=vec(target,"target_p")
                    gap=float(np.linalg.norm(flight[k,:3]-p))
                    cmd=replay(flight[k],p,vec(target,"target_v"),vec(target,"target_n"))
            if contact:
                k=round(float(contact["t"])*1000)-start_ms
                speed=float(np.linalg.norm(vec(contact,"surface_v")-vec(contact,"target_v")))
                angle=float(contact["n_error_deg"])
                timing=float(contact["dt_ms"])
                if 0<=k<len(flight):
                    actual=replay(flight[k],vec(contact,"surface_p"),vec(contact,"surface_v"),vec(contact,"racket_n"))
            reason="legal" if legal else "miss" if not touch else "net" if int(r["nets"]) else (
                actual if actual in ("long","wide") else "unresolved")
            results.append(dict(shard=shard,serve=i,contact=int(touch),legal=legal,outcome=reason,
                valid_incoming=int(valid_incoming),planned_return_if_contact=cmd,measured_replay=actual,
                ball_target_gap_m=gap,surface_velocity_error_mps=speed,face_error_deg=angle,
                impact_minus_plan_ms=timing,plans=r["valid_plans"],min_z=r["min_z"],max_tilt_rad=r["max_tilt"],
                peak_torque_ratio=r["max_torque_ratio"],complete=r["complete"]))
            start_ms+=round(1000*launch["flight_duration_s"])+round(1000*launch["pause_s"])
        print("scored",shard,flush=True)
        return results
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=6) as executor:
        results=[row for group in executor.map(shard_results,range(6)) for row in group]
    with (folder/"serves.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=results[0]);w.writeheader();w.writerows(results)
    summary=dict(total=len(results),contacts=sum(r["contact"] for r in results),
                 valid_incoming=sum(r["valid_incoming"] for r in results),
                 outcomes=Counter(r["outcome"] for r in results),
                 series_with_revisions=sum(int(r["plans"])>1 for r in results),
                 incomplete=sum(r["complete"]!="1" for r in results),
                 min_height=min(float(r["min_z"]) for r in results),
                 max_tilt_rad=max(float(r["max_tilt_rad"]) for r in results),
                 measured_agree=sum(bool(r["measured_replay"]) and (r["measured_replay"]=="legal")==bool(r["legal"]) for r in results),
                 measured_total=sum(bool(r["measured_replay"]) for r in results))
    for label,subset in (("legal", [r for r in results if r["legal"]]),
                         ("contact_failure",[r for r in results if r["contact"] and not r["legal"]])):
        med={}
        for key in ("surface_velocity_error_mps","face_error_deg","impact_minus_plan_ms","ball_target_gap_m"):
            vals=[abs(r[key]) for r in subset if r[key] is not None]
            med[key]=float(np.median(vals)) if vals else None
        summary[label]=dict(median_absolute=med,planned_if_contact=Counter(r["planned_return_if_contact"] for r in subset))
    print(json.dumps(summary,indent=2))
    (folder/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder",type=Path)
    ap.add_argument("--suite",type=Path,default=Path("independent1200.json"))
    args=ap.parse_args()
    m=model()
    lib=c.CDLL(str(Path("flight.so").resolve()))
    array=np.ctypeslib.ndpointer(dtype=np.float64,flags="C_CONTIGUOUS")
    lib.track.argtypes=[c.c_void_p,array,array,c.c_int]
    lib.impulse.argtypes=[array,array,array]
    lib.impulse.restype=None
    analyze(args.folder,json.loads(args.suite.read_text()))
