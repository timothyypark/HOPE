"""Predeclare 213 per family, no selection by forecast success or policy score."""
import sys, subprocess, json, hashlib
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path('../benchmark/hope_training/supermimic_hope/tools/real').resolve()))
import causal_bank as cb
SEED=261212
assets=cb.ASSETS
old=Path('../benchmark/research/return_planner/dual_causal')
def batch(points,mode):
    inp=np.empty((*points.shape[:2],4))
    inp[:,:,0]=np.arange(points.shape[1])/300
    inp[:,:,1:]=points
    out=subprocess.check_output(cb.replay_command('./replay_spin',mode)+['--batch'],
          input=np.array(inp.shape[:2],np.uint32).tobytes()+inp.tobytes())
    offset=0
    packets=[]
    for i in range(len(points)):
        n=int.from_bytes(out[offset:offset+4],'little')
        offset+=4
        packets.append(np.frombuffer(out,dtype='d',count=n*20,offset=offset).reshape(n,20))
        offset+=160*n
    assert offset==len(out)
    return np.vstack(packets),np.cumsum([0]+list(map(len,packets)))

def solve(state):
    return np.frombuffer(subprocess.check_output(cb.replay_command('./replay_spin','score-truth'),
                        input=np.ascontiguousarray(state,dtype='d').tobytes()),'d').reshape(-1,4)

def generate(confirm=False):
    seed=SEED+100 if confirm else SEED
    prefix="confirm_" if confirm else ""
    parent=np.load(assets/'physical_tuple_bank.npz')['physics_parent_row']
    prior=np.concatenate([np.load(old/k/'packets.npz')['rows'] for k in ['train','heldout','train_boundary']])
    banned=set(parent[prior])|set(np.load('../data/bank/parent.npy'))
    if confirm: banned.update(np.load('fresh_inputs.npz')['parent'])
    rows,f,target,p,v,w,*_=cb.launches(1152 if confirm else 768,seed,'heldout')
    xyz,t,inc,net,bounces=cb.camera_tracks(p,v,w,1.,seed+1,True)
    ok=(bounces==1)&(net>.1725)&(t[:,3]>.02)&(t[:,0]<=1.2)&(np.linalg.norm(t[:,2:]-[cb.HOME_Y,-cb.TOP]-target[:,1:],axis=1)<.03)
    chosen=[]
    for family in range(4):
        count=0
        for i in np.flatnonzero((f==family)&ok):
            key=parent[rows[i]]
            if key in banned: continue
            chosen.append(i)
            banned.add(key)
            count+=1
            if count==213: break
        print(family,count,flush=True)
        assert count==213
    j=np.array(chosen)
    np.random.default_rng(seed+2).shuffle(j)
    z=dict(rows=rows[j],family=f[j],parent=parent[rows[j]],truth=t[j],incoming=inc[j],launch=np.c_[p[j],v[j],w[j]],camera=xyz[j])
    np.savez(prefix+'fresh_inputs.npz',**z)
    print('sealed',hashlib.sha256(Path(prefix+'fresh_inputs.npz').read_bytes()).hexdigest(),flush=True)
    for name,mode in [('fresh','first-valid-ft48-spin'),('four','first-valid')]:
        packets,off=batch(xyz[j],mode)
        np.savez(prefix+name+'.npz',packets=packets,offsets=off,**{k:z[k] for k in ('truth','incoming','rows','family')})
        print(name,len(packets),flush=True)
    if not confirm: reconstruct()

def reconstruct():
    train=np.load(old/'train/packets.npz')
    ids,_,_,p,v,w,*_=cb.launches(512,17,'train')
    np.testing.assert_array_equal(ids,train['rows'])
    pts,_,_=cb.camera_tracks(p,v,w,1.,18)
    ix=np.flatnonzero(np.diff(train["offsets"]))
    pack,off=batch(pts[ix],"first-valid")
    np.savez("reconstructed.npz",packets=pack,offsets=off,ix=ix)
    align()

def align():
    train=np.load(old/'train/packets.npz')
    rec=np.load("reconstructed.npz")
    pp,off,ix=rec["packets"],rec["offsets"],rec["ix"]
    lookup={(i,round(p[0]*300)):p for i,p in zip(np.repeat(ix,np.diff(off)),pp)}
    pack=np.array([lookup.get((i,round(p[0]*300)),np.full(20,np.nan)) for i,p in
                   zip(np.repeat(np.arange(len(train['rows'])),np.diff(train['offsets'])),train["packets"])])
    same=np.isclose(pack[:,:17],train["packets"],rtol=1e-5,atol=1e-5,equal_nan=True).all(1)
    print("matches",same.sum(),len(pack))
    if not same.all(): raise ValueError("Native replay diverged from archived commands")
    pack[~same,17:]=np.nan
    pack[:,:17]=train["packets"]
    np.savez("trainspin.npz",packets=pack,offsets=train["offsets"],rows=train["rows"],truth=train["truth"],incoming=train["incoming"])
if __name__=="__main__": generate()
