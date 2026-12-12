import json
from pathlib import Path
from fresh import np,sys,solve
from committed import public,commit
sys.path.insert(0,str(Path('../bank/hope_training/supermimic_hope').resolve()))
from supermimic_hope.core import causal_stream as cs
cfg=json.loads((cs.DATA/'contract.json').read_text())
z=np.load('trainspin.npz')
data=dict(np.load('../aligned0.npz'))
orig=np.load(cs.DATA/'train/packets.npz')
ix=np.flatnonzero(orig['match'])
np.testing.assert_array_equal(z['rows'][ix],data['rows'])
raw,aux=public(z,ix,cfg,cs)
# Rebuild original acceptance before any committed-time corrections.
np.testing.assert_allclose(raw[0],data["tables"],atol=1e-6)
a=commit(raw,aux,resolve="locked")
data.update(tables=a[0],shortening=True,clock_lock_ms=80,confidence_multiplier=2,weight_below_ms=80,native_resolve=True)
np.savez('../resolved80.npz',**data)
for condition in (False,True):
    f=np.load('four.npz')
    raw,aux=public(f,np.arange(852),cfg,cs,field=condition)
    a=commit(raw,aux,resolve="locked")[0]
    visible=a[:,0,9]>0
    err=(a[:,0,6]-(f["truth"][:,0]-np.rint(f["truth"][:,0]/.02)*.02))*1000
    print('fresh four',condition,visible.sum(),np.percentile(abs(err[visible]),[50,95,99,100]))
    np.savez('four_eval_'+str(condition)+'.npz',tables=a,rows=f['rows'],visible=visible,error_ms=err)
