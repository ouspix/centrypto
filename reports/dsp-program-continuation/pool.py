"""Tiny uniform pooling control, trained on the same fit windows and common observations."""
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from common import OUT,DAY,MIN,attempt,months,blocks,pq
from cheap import setup,flat_design,pin,CORE

def ridge_fit(x,y,scale):
    s=StandardScaler().fit(x)
    w=scale/np.mean(scale)
    mod=Ridge(10.).fit(s.transform(x),y/scale,sample_weight=w)
    off=np.quantile(y/scale-mod.predict(s.transform(x)),.8)
    return lambda x,vol:np.maximum(0,(mod.predict(s.transform(x))+off)*vol)

def run():
    p,o,a,d,y,clocks=setup()
    active=p["active"].ravel()
    vol=p["vol"].ravel()
    selected=np.repeat(np.arange(len(p["origin"]))%3==0,len(p["coins"]))
    y=y[:,1];clocks=clocks[:,1]
    result=[];pieces=[]
    for tag,cut,left,right in months():
        fit=np.flatnonzero(active & selected & (o+5*MIN<cut) & (clocks>0)&(clocks<cut)&np.isfinite(y))
        test=np.flatnonzero((o>=left)&(o<right))
        base=flat_design(d,fit,a,vol,CORE,CORE)
        future=flat_design(d,test,a,vol,CORE,CORE)
        pooled=ridge_fit(base,y[fit],vol[fit])(future,vol[test])
        individual=np.full(len(test),np.nan)
        for i in np.unique(a):
            p1=a[fit]==i;p2=a[test]==i
            if p1.sum()>=100:
                individual[p2]=ridge_fit(base[p1,1:],y[fit][p1],vol[fit][p1])(future[p2,1:],vol[test][p2])
        known=active[test]&(o[test]+5*MIN<right)&(clocks[test]>0)&(clocks[test]<right)&np.isfinite(y[test])
        mask=known&np.isfinite(individual)
        gain=np.where(mask,pin(y[test],individual,.8)-pin(y[test],pooled,.8),np.nan)
        pieces.append(pd.DataFrame(dict(fold=tag,origin=o[test],asset=a[test],eligible=active[test],
            label_known=known,individual=np.where(active[test],individual,np.nan),pooled=np.where(active[test],pooled,np.nan),gain=gain)))
        gd=pd.DataFrame(dict(day=o[test]//DAY,asset=a[test],gain=gain)).dropna()
        result.append(dict(fold=tag,common_rows=len(gd),pooled_gain=gd.groupby("day").gain.mean().mean(),
                          equal_instrument_gain=gd.groupby("asset").gain.mean().mean()))
    x=pd.concat(pieces,ignore_index=True)
    daily=x.groupby(x.origin//DAY).gain.mean()
    pq(x,OUT/"pool-opportunities.parquet")
    pd.DataFrame(result).to_csv(OUT/"pool-folds.csv",index=False)
    pd.DataFrame(blocks(daily.to_numpy())).assign(gain=daily.mean()).to_csv(OUT/"pool-blocks.csv",index=False)

if __name__=="__main__":
    with attempt("POOLING_LINEAR_CONTROL"):
        run()
