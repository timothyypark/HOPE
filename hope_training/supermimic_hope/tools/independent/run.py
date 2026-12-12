"""Score a fixed EMA bundle on six continuous, independently initialized shards."""
import argparse
import ctypes as c
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import mujoco
import numpy as np

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output",type=Path)
    ap.add_argument("--repo",type=Path,default=Path("../benchmark"))
    ap.add_argument("--bundle",type=Path,default=Path("../bundle"))
    ap.add_argument("--suite",type=Path,default=Path("independent1200.json"))
    ap.add_argument("--per-shard",type=int,default=200)
    args=ap.parse_args()
    sys.path.insert(0,str(args.repo.resolve()/"a3_deploy/a3_deploy_example/scripts"))
    from runner_sim_profile import apply_hope_contact_profile
    from validate_spin001_serve_mujoco import _compile_model
    xml=args.repo/"a3_deploy/A3_MuJoCo_Sim/aimrt_mujoco_sim/src/models/bin/cfg/model/a3_pingpong/a3_pingpong.xml"
    m, bindings=_compile_model(xml.resolve())
    apply_hope_contact_profile(m)
    hand=m.body("left_wrist_yaw_Link").id
    m.body_inertia[hand] *= (.847/m.body_mass[hand])*(.1128/m.body_ipos[hand,0])**2
    m.body_mass[hand],m.body_ipos[hand,0]=.847,.1128
    mujoco.mj_setConst(m,mujoco.MjData(m))
    ready=Path("ready401.npz")
    assert mujoco.__version__ == "4.0.1"
    assert sha(ready)=="cd09137aedf0432f33312214f790ee13212a12420ade83df90e0a89944d569f7"
    z=np.load(ready)
    q,v,cmd=[z[k][-1].copy() for k in ("qpos","qvel","command")]
    q[:2]=[-.58,-.7625]
    bindings=np.array(bindings,dtype=np.int32)
    assert bindings.shape==(31,3) and np.array_equal(bindings[:,0],z["qa"])
    assert (len(q),len(v),cmd.size)==(m.nq,m.nv,155) and abs(m.opt.timestep-.001)<1e-10
    records=json.loads(args.suite.read_text())
    assert len(records)==1200 and 1<=args.per_shard<=200
    cases=np.array([[*r["launch"],*r["initial_spin"],r["flight_duration_s"],r["pause_s"]] for r in records],np.float64)
    cases=np.ascontiguousarray(cases.reshape(6,200,11)[:,:args.per_shard])
    assert np.isfinite(cases).all()
    config=args.repo/"hope_ws/src/hope_planner_cpp/config"
    configs=[config/(k+".yaml") for k in ("return_physics","ball_physics_ppq004_20261020","model21800_flight_packetizer","model21800_hardware")]
    library=Path("native_batch.so").resolve()
    lib=c.CDLL(str(library))
    a=np.ctypeslib.ndpointer(dtype=np.float64,flags="C_CONTIGUOUS")
    b=np.ctypeslib.ndpointer(dtype=np.int32,flags="C_CONTIGUOUS")
    lib.batch_run.argtypes=[c.c_void_p,a,a,a,b,a,c.c_int,c.c_int,c.c_int]+[c.c_char_p]*7
    lib.batch_run.restype=c.c_int
    os.environ["HOPE_EXPERIMENT_TWO_PACKET"]="1"
    args.output.mkdir(exist_ok=False)
    paths=[xml,ready,args.suite,args.bundle/"exported/policy.onnx",args.bundle/"params/deploy.yaml",library,*configs]
    info=dict(mujoco=mujoco.__version__,sha256={str(p):sha(p) for p in paths},per_shard=args.per_shard)
    start=time.monotonic()
    result=lib.batch_run(m._address,q,v,cmd,bindings,cases,args.per_shard,6,6,
                         *(os.fsencode(p.resolve()) for p in [args.bundle,args.bundle,args.output,*configs]))
    info.update(return_code=result,seconds=time.monotonic()-start)
    (args.output/"run.json").write_text(json.dumps(info,indent=2))
    if result:
        raise RuntimeError(result)

if __name__=="__main__":
    main()
