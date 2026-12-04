"""April development-only competence check for a new RV representation."""
from pathlib import Path
import sys
import joblib
import numpy as np
import pandas as pd
import torch
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-program-continuation"))
from common import RT,MIN,DAY,months,pq
from cheap import setup,flat_design,CORE,pin
from representation import normalize,fit,predict,NUM,N

def run():
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    p,o,ids,d,yy,clock=setup()
    cut,dev_end=list(months())[0][1:3]
    x=p["values"][:,:,NUM]
    mask=p["observed"][:,:,NUM]
    x,_,_=normalize(x,mask,np.searchsorted(p["origin"],cut))
    shape=p["active"].shape
    y=yy[:,5].reshape(shape).copy()
    clock=clock[:,5].reshape(shape)
    v=p["vol"].astype("float32")
    known=p["active"]&(np.arange(len(v))[:,None]>=N-1)&np.isfinite(y)&(clock>0)
    end=p["origin"][:,None]+61*MIN
    train=known&(clock<cut)&(end<cut)
    dev=np.flatnonzero((p["origin"]>=cut)&(p["origin"]<dev_end))
    use=known[dev]&(clock[dev]<dev_end)&(end[dev]<dev_end)
    outer=np.flatnonzero((o>=cut)&(o<dev_end))
    tree=joblib.load(RT/"program-20261203/ladder/2026-05-rv60.joblib")[3]
    feats=flat_design(d,outer,ids,v.ravel(),CORE,CORE)
    rp=np.sort(np.array([m.predict(feats) for m in tree]),axis=0)[1].reshape(use.shape)*v[dev]*np.sqrt(61/5)
    results=[];curves=[]
    for seed in (17,71):
        model,curve=fit("raw",32,seed,x,mask,p["active"],v,y,train,"April_ssl_gate")
        pred=predict(model,x,mask,dev,p["active"],v)
        loss=pin(y[dev],rp,.8)-pin(y[dev],pred,.8)
        timestamp=np.broadcast_to(p["origin"][dev,None],use.shape)
        g=pd.Series(loss[use]).groupby(timestamp[use]//DAY).mean()
        results.append(dict(seed=seed,n=int(use.sum()),days=len(g),gain_vs_frozen_tree=g.mean(),
                            passed=g.mean()>.05))
        curves.extend(curve)
    target=RT/"program-closeout"
    pd.DataFrame(results).to_csv(target/"ssl-gate.csv",index=False)
    pd.DataFrame(curves).to_csv(target/"ssl-gate-learning.csv",index=False)
if __name__=="__main__":
    run()
