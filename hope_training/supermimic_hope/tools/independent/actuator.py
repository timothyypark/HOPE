import ctypes as c
import json, sys, subprocess
from pathlib import Path
import numpy as np, torch, mujoco, onnx, yaml
sys.path.insert(0,str(Path('../src/hope_training/supermimic_hope').resolve()))
from supermimic_hope import a3
from supermimic_hope.core.task import FourStrokeTask
p=next(Path('../tracker').rglob('pp_qdes_contract.hpp'))
code='''#include "pp_qdes_contract.hpp"
extern "C" void run(double *out, double *a, double *q, double *s,double *lo,double *hi,int n){
for(int i=0;i<n;++i){int j=i%31; out[i]=a3_pingpong::ComputeV11AffineSafeQdes(a[i],q[j],s[j],lo[j],hi[j]);}}'''
subprocess.run(['g++','-O2','-std=c++20','-shared','-fPIC','-I'+str(p.parent),'-x','c++','-','-o','decode.so'],input=code.encode(),check=True)
lib=c.CDLL('./decode.so')
lib.run.argtypes=[np.ctypeslib.ndpointer(dtype='d',flags='C_CONTIGUOUS')]*6+[c.c_int]
lib.run.restype=None
m,_=a3.build_model()
orig=mujoco.MjSpec.from_file(str(a3.GATE3_XML))
limits={a.target:a.ctrlrange.copy() for a in orig.actuators}
np.testing.assert_allclose(m.actuator_forcerange,[limits[n] for n in a3.JOINTS])
assert m.actuator_forcelimited.all() and m.opt.timestep*4==.02
np.testing.assert_allclose(m.actuator_gainprm[:,0],a3.KP)
np.testing.assert_allclose(m.actuator_biasprm[:,1:],np.c_[-a3.KP,-a3.KD,np.zeros((31,7))])
meta={p.key:p.value for p in onnx.load('../aligned-smoke/exported/policy.onnx').metadata_props}
assert meta["joint_names"].split(",")==a3.JOINTS
for name,ref in zip("joint_stiffness joint_damping action_scale default_joint_pos qdes_safe_lower_rad qdes_safe_upper_rad".split(),[a3.KP,a3.KD,a3.ACTION_SCALE,a3.DEFAULT_Q,a3.QDES_LO,a3.QDES_HI]):
    np.testing.assert_allclose(np.fromstring(meta[name],sep=','),ref,atol=1e-6)
d=yaml.safe_load(open('../bundle/params/deploy.yaml'))
ids=d['joint_ids_map']
assert [d['joint_sdk_names'][i] for i in ids]==a3.JOINTS
for key,ref in [('stiffness',a3.KP),('damping',a3.KD)]:
    np.testing.assert_allclose(np.array(d[key])[ids],ref)
task=FourStrokeTask.__new__(FourStrokeTask)
task.scale,task.q0,task.soft_lo,task.soft_hi=[torch.tensor(x,dtype=torch.float32) for x in (a3.ACTION_SCALE,a3.DEFAULT_Q,a3.QDES_LO,a3.QDES_HI)]
task.active=torch.ones(31)
task.active[list(a3.PASSIVE)]=0
x=np.random.default_rng(21).uniform(-12,12,(4096,31))
x[0]=100; x[1]=-100
x[:,a3.PASSIVE]=0
cpp=np.empty_like(x)
lib.run(cpp,x,a3.DEFAULT_Q,a3.ACTION_SCALE,a3.QDES_LO,a3.QDES_HI,x.size)
actual=task.qdes(torch.from_numpy(x).float()).numpy()
np.testing.assert_allclose(cpp,actual,atol=1e-6)
assert np.all(cpp.min(0)[task.active.bool()]<=a3.QDES_LO[task.active.bool()]+1e-5)
assert np.all(cpp.max(0)[task.active.bool()]>=a3.QDES_HI[task.active.bool()]-1e-5)
print(json.dumps(dict(joints=31,actions=len(x),passive=list(a3.PASSIVE),max_error=float(abs(cpp-actual).max()),contract=meta['contract'],max_effort=m.actuator_forcerange[:,1].tolist())))
