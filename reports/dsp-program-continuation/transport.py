"""Zero-shot, target-calibrated and supervised held-out-group historical reference."""
import numpy as np
import pandas as pd
from common import OUT,DAY,MIN,attempt,months,blocks,pq
from cheap import setup,flat_design,tree,pin,CORE

Q=(.5,.8,.95)

def run():
    p,o,a,d,Y,cl=setup()
    active=p["active"].ravel()
    vol=p["vol"].ravel()
    scale=vol*np.sqrt(61/5)
    y=Y[:,5]/scale
    clock=cl[:,5]
    train_grid=np.repeat(np.arange(len(p["origin"]))%3==0,len(p["coins"]))
    pieces=[]
    for tag,a0,b0,c0 in months():
        for group in (0,1):
            target=a%2==group
            def mature(c):
                return active&(o+61*MIN<c)&(clock>0)&(clock<c)&np.isfinite(y)
            tr0=mature(a0)&train_grid
            source=np.flatnonzero(tr0&~target)
            local=np.flatnonzero(tr0&target)
            assert not np.intersect1d(a[source],a[local]).size
            te=np.flatnonzero((o>=b0)&(o<c0)&target)
            dev=np.flatnonzero(mature(b0)&(o>=a0)&target)
            score=mature(c0)[te]
            def design(rows):
                return flat_design(d,rows,a,vol,CORE,CORE)[:,1:]
            test=design(te)
            inner=design(dev)
            with attempt("RV_TRANSPORT_FIT",fold=tag,held_group=group,source=len(source),local=len(local)):
                x=design(source)
                models=[tree(x,y[source],scale[source],q) for q in Q]
                raw=np.array([model.predict(test) for model in models])
                calibration=np.array([np.quantile(y[dev]-model.predict(inner),q) for model,q in zip(models,Q)])
                control=np.broadcast_to(np.quantile(y[source],Q)[:,None],raw.shape)
                x=design(local)
                oracle=np.asarray([tree(x,y[local],scale[local],q).predict(test) for q in Q])
            high=vol[te]>=np.quantile(vol[source],.75)
            frame=pd.DataFrame(dict(origin=o[te],asset=a[te],held_group=group,fold=tag,eligible=active[te],
                                    known=score,high_vol=high,y=np.where(score,scale[te]*y[te],np.nan)))
            for name,q in [("vol",control),("zero",raw),("adapted",raw+calibration[:,None]),("supervised",oracle)]:
                q=np.sort(np.maximum(q,0),axis=0)*scale[te]
                frame["loss_"+name]=np.where(score,np.mean([pin(frame.y,z,k) for z,k in zip(q,Q)],axis=0),np.nan)
                for j,z in enumerate(q):frame[name+str(j)]=np.where(active[te],z,np.nan)
            pieces.append(frame)
        print("transport",tag,flush=True)
    tape=pd.concat(pieces,ignore_index=True)
    assert len(tape)==862848 and not tape.duplicated(["origin","asset"]).any()
    pq(tape,OUT/"transport-opportunities.parquet")
    tape=tape.loc[tape.known].copy()
    tape["day"]=tape.origin//DAY
    results=[];daily=[];influence=[]
    for ref,arm in [("vol","zero"),("zero","adapted"),("vol","adapted"),("supervised","zero")]:
        d=tape.assign(gain=tape["loss_"+ref]-tape["loss_"+arm])
        for kind,name,x in [("all","all",d), *[(k,v,x) for k in ("fold","asset","held_group","high_vol") for v,x in d.groupby(k)]]:
            g=x.groupby("day").gain.mean()
            results.append(dict(ref=ref,arm=arm,group=kind,value=name,gain=g.mean(),n=len(x),days=len(g),
                                equal_instrument_gain=x.groupby("asset").gain.mean().mean()))
            if kind=="all":
                daily.extend(dict(ref=ref,arm=arm,day=k,gain=z) for k,z in g.items())
        for col in ("asset","fold"):
            for cut in d[col].unique():
                g=d[d[col]!=cut].groupby("day").gain.mean()
                influence.append(dict(ref=ref,arm=arm,exclusion=col,value=cut,gain=g.mean()))
    pd.DataFrame(results).to_csv(OUT/"transport-slices.csv",index=False)
    pd.DataFrame(influence).to_csv(OUT/"transport-influence.csv",index=False)
    d=pd.DataFrame(daily)
    d.to_csv(OUT/"transport-daily.csv",index=False)
    pd.DataFrame([dict(ref=a,arm=b,gain=g.gain.mean(),**s) for (a,b),g in d.groupby(["ref","arm"])
                  for s in blocks(g.sort_values("day").gain.to_numpy())]).to_csv(OUT/"transport-blocks.csv",index=False)
if __name__=="__main__":
    with attempt("RV_HELDOUT_GROUPS"):
        run()
