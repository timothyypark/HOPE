"""Offline receiver with a native inverse return solve at the committed time."""
import copy, json, os
from pathlib import Path
import numpy as np
from confidence import Confidence
from conditions import timings
from fresh import solve, SEED

def propagate(state,dt):
    # Same PPQ004 free-flight terms as the camera generator. Never extrapolate through table contact.
    p,v,w=np.split(state,3,axis=1)
    p=p.copy(); v=v.copy()
    def accel(x):
        return -.12453915600992894*np.linalg.norm(x,axis=1)[:,None]*x+.00399279130564425*np.cross(w,x)-[0.,0.,9.81]
    ok=(abs(dt)<=.040001)&(p[:,2]>.020)
    h=np.clip(dt,-.04,.04)[:,None]/8
    for _ in range(8):
        a=accel(v)
        b=v+h*a/2
        c=v+h*accel(b)/2
        d=v+h*accel(c)
        p+=h*(v+2*b+2*c+d)/6
        v+=h*(a+2*accel(b)+2*accel(c)+accel(d))/6
        ok &= p[:,2]>.020
    return np.c_[p,v,w],ok

def public(z,ids,cfg,stream,selector=None,field=False,freeze=0.):
    packets,off,truth=z["packets"],z["offsets"],z["truth"]
    cfg=dict(cfg,freeze_s=freeze)
    routes=selector.packet_routes(packets,cfg) if selector is not None else None
    poses=len(cfg.get("pose_lock_lead_s",[None]))
    aux=np.full((len(ids),61,10),np.nan)
    seqs=[]
    blocks=timings()
    rng=np.random.default_rng(SEED+4)
    stats=dict(expired=0,reordered=0,gap_skipped=0)
    for j,i in enumerate(ids):
        ix=np.arange(off[i],off[i+1])
        flight=packets[ix].copy()
        if field and len(ix):
            # Replay full consecutive blocks of observed publication delays and approximate
            # gaps. Receiver network latency was unlogged. Add 25ms for transport.
            b=blocks[rng.integers(len(blocks))]
            cursor=0; keep=[]; last=-1
            for n in range(len(ix)):
                if n<cursor:
                    stats["gap_skipped"]+=1
                    continue
                gap,lat=b[(n+j)%len(b)]
                cursor=n+max(1,round(gap/.02))
                age=lat+.025
                receipt=flight[n,0]+age
                if age>.060:
                    stats["expired"]+=1
                    continue
                if receipt<last:
                    stats["reordered"]+=1
                    continue
                last=receipt
                # Preserve native event order. Encode observed arrival for the fixed delay API.
                flight[n,0]=receipt-.035
                keep.append(n)
            ix,flight=ix[keep],flight[keep]
        good=flight[:,13]==1
        ev=flight[good]
        kw={}
        if routes is not None:
            kw=dict(routes=routes[ix][good],early_prepare=True,**stream.replay_revision_info(flight,cfg))
        strike=round(truth[i,0]/.02)
        index=strike-np.arange(61)
        group=[]
        for pose in range(poses):
            seq=stream.timeline(ev,cfg,pose=pose,**kw)
            a=seq[index.clip(0,len(seq)-1)].copy()
            a[:,6]-=strike*.02
            a[index<0]=0
            group.append(a)
        seqs.append(group)
        for e in ev:
            k=strike-int(np.ceil((e[0]+.035)/.02-1e-8))
            if 0<=k<=60:
                aux[j,k]=np.r_[e[4]-strike*.02,e[5:11],e[17:20]]
    print('transport',field,stats,flush=True)
    return np.stack(seqs,axis=1),aux

def commit(raw,aux,clock=80,weighted=True,resolve=True):
    a=raw.copy()
    filt=Confidence(a.shape[:2])
    stats=dict(requests=0,rejected=0,accepted=0)
    for k in range(59,-1,-1):
        old,new=a[:,:,k+1],a[:,:,k]
        seen=old[...,9]>0
        lead=old[...,6]*1000+k*20
        change=(raw[:,:,k,:6]!=raw[:,:,k+1,:6]).any(-1)
        active=seen & change & (lead>0)
        new[seen,:7]=old[seen,:7]
        if not active.any():
            filt.valid.fill(False)
            continue
        src=aux[:,k]
        stamp=src[None,:,0]
        scale=np.clip((lead-clock)/(200-clock),0,1)
        when=old[...,6]+np.clip(stamp-old[...,6],-.060*scale,.019*scale)
        dt=when-stamp
        pos=raw[:,:,k,:3].astype(float)
        vel=raw[:,:,k,3:6].astype(float)
        project=(lead>clock) if resolve=="locked" else np.full_like(active,not resolve)
        h=np.clip(dt,-.04,.04)
        shift=src[None,:,4:7]*h[...,None]
        shift[...,2]-=4.905*h*h
        pos+=np.where(project[...,None],shift,0.)
        if resolve:
            # A mismatched or unobservable spin cannot become a truth-side shortcut.
            need=active & ~project & (abs(dt)>1e-6)
            stats["requests"]+=int(need.sum())
            r,c=np.where(need)
            states=src[c,1:]
            valid=np.isfinite(states).all(1)
            moved,ok=propagate(np.nan_to_num(states),dt[r,c])
            ok &= valid
            if ok.any():
                unique,inv=np.unique(moved[ok],axis=0,return_inverse=True)
                answer=solve(unique)[inv]
                pos[r[ok],c[ok]]=moved[ok,:3]+[.58,.4225,.76]
                vel[r[ok],c[ok]]=answer[:,1:]
                ok[ok]=answer[:,0].astype(bool)&np.isfinite(answer).all(1)
            active[r[~ok],c[~ok]]=False
            stats["rejected"]+=int((~ok).sum())
        dp,dv=pos-old[...,:3],vel-old[...,3:6]
        if weighted:
            wp,wv=filt.apply(old,dp,dv,active,lead)
            dp,dv=np.where((lead<=80)[...,None],wp,dp),np.where((lead<=80)[...,None],wv,dv)
        new[active,:3]+=dp[active]
        new[active,3:6]+=dv[active]
        new[active,6]=when[active]
        stats["accepted"]+=int(active.sum())
        assert (new[seen,6]-old[seen,6]<.020).all()
        locked=seen & (lead<=clock)
        assert (new[locked,6]==old[locked,6]).all()
    assert np.isfinite(a).all()
    print("commit",clock,weighted,resolve,stats,flush=True)
    return a

def modes_for(task,base,stream,mixed):
    import torch
    cfg=json.loads((mixed.ASSETS/'contract_v2.json').read_text())
    result={}
    for scenario in ('fresh','timed','disturbed'):
        prefix='confirm_' if os.environ.get('CONFIRM') else ''
        z=np.load(prefix+('fresh' if scenario=='timed' else scenario)+'.npz')
        raw,aux=public(z,np.arange(852),cfg,stream,task.selector,scenario!='fresh')
        assert raw.shape==tuple(base.pose_tables.shape)
        def add(label,tables):
            mode=copy.copy(base)
            tensor=lambda x:torch.as_tensor(x,device=base.tables.device,dtype=torch.float32)
            mode.pose_tables=tensor(tables)
            mode.tables=mode.pose_tables[0]
            mode.raw_rows=z['rows']
            mode.intercept=tensor(z['truth'][:,1:]+[.58,.4225,.76])
            mode.incoming=tensor(z['incoming'])
            mode.contact_offset=tensor(z['truth'][:,0]-np.rint(z['truth'][:,0]/.02)*.02)
            result[scenario+'_'+label]=mode
        if prefix:
            legacy,_=public(z,np.arange(852),cfg,stream,task.selector,scenario!='fresh',freeze=.04)
            add('legacy40',legacy)
        add('prior',commit(raw,aux,resolve=False))
        rule=os.environ.get('SOLVE','locked')
        add('open',commit(raw,aux,weighted=False,resolve=rule))
        add('weighted',commit(raw,aux,resolve=rule))
    return result
