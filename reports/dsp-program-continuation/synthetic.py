"""Repeat all RV tree/control fits under synchronized synthetic ratio shifts."""
import time
import numpy as np
import pandas as pd
from common import OUT,DAY,MIN,attempt,months,ledger
from cheap import setup,flat_design,tree,pin,CORE

def rotate(origin, ready, ratios, seed):
    rng=np.random.default_rng(seed)
    t=pd.to_datetime(origin,unit="ms",utc=True)
    offsets=np.zeros(len(t),"int64")
    for ts in t.to_period("M").unique():
        # Period start/end are reinterpreted as UTC, no timezone conversion.
        start=ts.start_time.value//10**6
        stop=ts.end_time.value//10**6+1
        length=(stop-start)//DAY
        sel=(origin>=start)&(origin<stop)
        shift=int(rng.integers(1,length))
        offsets[sel]=start+(origin[sel]-start+shift*DAY)%(stop-start)
    idx=np.searchsorted(origin,offsets).clip(0,len(origin)-1)
    good=(origin[idx]==offsets)[:,None]&np.isfinite(ratios)&np.isfinite(ratios[idx])
    return np.where(good,ratios[idx],np.nan),np.where(good,np.maximum(ready,ready[idx]),0)

def run():
    p,o,a,d,y,clocks=setup()
    z=p["origin"];v=p["vol"]
    factor=v*np.sqrt(61/5)
    y=y[:,5].reshape(v.shape)
    clock=clocks[:,5].reshape(v.shape)
    ratios=y/factor
    precondition=(p["values"][:,:,2]*10000)/v
    effect=np.where(p["observed"][:,:,2]&(precondition>=2.),.10,-.10)
    downsample=np.repeat(np.arange(len(z))%3==0,len(p["coins"]))
    f=factor.ravel()
    vol=v.ravel()
    active=p["active"].ravel()
    result=[]
    daily=[]
    for seed in (2401,2402,2403,2404):
        start=time.monotonic()
        rr,rc=rotate(z,clock,ratios,seed)
        for tag,cut,left,right in months():
            fit=np.flatnonzero(active & downsample & (o+61*MIN<cut) & (rc.ravel()>0) & (rc.ravel()<cut))
            test=np.flatnonzero(active & (o>=left)&(o+61*MIN<right)&(rc.ravel()>0)&(rc.ravel()<right))
            tr=flat_design(d,fit,a,vol,CORE,CORE)
            te=flat_design(d,test,a,vol,CORE,CORE)
            for name,target in (("conditional_null",rr),("planted",rr*np.exp(effect))):
                with attempt("RV_PSEUDOMARKET_REFIT",world=seed,kind=name,fold=tag,train=len(fit)):
                    r=target.ravel()
                    q=(.5,.8,.95)
                    candidate=np.sort(np.array([tree(tr,r[fit],f[fit],j).predict(te) for j in q]),axis=0)
                    control=np.column_stack([np.quantile(r[fit][a[fit]==i],q) if (a[fit]==i).any() else np.quantile(r[fit],q)
                                             for i in range(len(p["coins"]))])[:,a[test]]
                    loss_diff=np.mean([pin(r[test],control[i],k)-pin(r[test],candidate[i],k) for i,k in enumerate(q)],axis=0)*f[test]
                    g=pd.Series(loss_diff).groupby(o[test]//DAY).mean()
                    result.append(dict(seed=seed,kind=name,fold=tag,rows=len(test),days=len(g),gain=g.mean()))
                    daily.extend(dict(seed=seed,kind=name,day=da,gain=gg) for da,gg in g.items())
        wall=time.monotonic()-start
        print(seed,"pair",round(wall,2),flush=True)
        pd.DataFrame(result).to_csv(OUT/"synthetic-rv-folds.csv",index=False)
        df=pd.DataFrame(daily)
        df.to_csv(OUT/"synthetic-rv-daily.csv",index=False)
        df.groupby(["seed","kind"]).gain.agg(["count","mean"]).reset_index().to_csv(OUT/"synthetic-rv-summary.csv",index=False)
        if seed==2401 and wall>180:
            ledger("RV_PSEUDOMARKET","compute_stop",seconds=wall)
            break

if __name__=="__main__":
    with attempt("RV_PSEUDOMARKET"):
        run()
