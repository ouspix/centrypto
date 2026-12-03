"""Causal multi-horizon realized-variance baseline for the frozen RV60 target."""
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from common import OUT,DAY,MIN,attempt,months,blocks,pq
from cheap import setup,pin

Q=(.5,.8,.95)

def history(v,mask):
    z=np.where(mask,v*1e4,0.)
    rv=np.vstack([np.zeros((1,z.shape[1])),np.cumsum(z*z,axis=0,dtype=np.float64)])
    counts=np.vstack([np.zeros((1,z.shape[1])),np.cumsum(mask,axis=0)])
    positions=np.arange(1,len(z)+1)
    cols=[]
    for n in (12,72,288):
        left=np.maximum(0,positions-n)
        count=counts[positions]-counts[left]
        sq=np.maximum(rv[positions]-rv[left],0.)
        obs=count>=n/2
        cols+=(np.where(obs,np.log1p(np.sqrt(sq*12/np.maximum(count,1))),0.),obs,count/n)
    return np.stack(cols,axis=2).reshape(-1,len(cols))

def run():
    p,o,a,d,Y,cl=setup()
    X=history(p["values"][:,:,0],p["observed"][:,:,0])
    x=np.column_stack([a,X]).astype("float32")
    vol=p["vol"].ravel()
    act=p["active"].ravel()
    count=np.repeat(np.arange(len(p["origin"]))%3==0,len(p["coins"]))
    y=Y[:,5].ravel()
    clocks=cl[:,5].ravel()
    all_frames=[]
    stats=[]
    for tag,a0,b,c in months():
        train=np.flatnonzero(act&count&(o+61*MIN<a0)&(clocks>0)&(clocks<a0)&np.isfinite(y))
        test=np.flatnonzero((o>=b)&(o<c))
        use=act[test]&(o[test]+61*MIN<c)&(clocks[test]>0)&(clocks[test]<c)&np.isfinite(y[test])
        z=np.log1p(y[train])
        fit=StandardScaler().fit(x[train])
        u=fit.transform(x[train])
        mod=Ridge(10.).fit(u,z,sample_weight=vol[train]/vol[train].mean())
        scale=np.quantile(z-mod.predict(u),Q)
        pred=np.maximum(0,np.expm1(mod.predict(fit.transform(x[test]))+scale[:,None]))
        qscore=np.where(use,np.mean([pin(y[test],pr,q) for q,pr in zip(Q,pred)],axis=0),np.nan)
        cols=dict(origin=o[test],asset=a[test],fold=tag,eligible=act[test],outcome_known=use,
                  y=np.where(use,y[test],np.nan),loss=qscore)
        for j,q in enumerate(pred):
            cols["q"+str(j)]=np.where(act[test],q,np.nan)
        out=pd.DataFrame(cols)
        f=pd.read_parquet(OUT/"ladder"/(tag+".parquet"),columns=["origin","asset","arm","loss"],
              filters=[("target","==","rv60"),("arm","in",["tree","recent_volatility","ridge"])])
        f=f.pivot(index=["origin","asset"],columns="arm",values="loss").reset_index()
        out=out.merge(f,on=["origin","asset"],validate="one_to_one")
        assert out.outcome_known.eq(out.tree.notna()).all()
        all_frames.append(out)
        stats.append(dict(fold=tag,fitting_rows=len(train),rows=int(use.sum()),alpha=10.,features=X.shape[1]+1))
    out=pd.concat(all_frames,ignore_index=True)
    pq(out,OUT/"har-rv-opportunities.parquet")
    records=[];daily=[]
    for ref,chall in (("loss","tree"),("recent_volatility","loss"),("ridge","tree")):
        v=out[ref]-out[chall]
        for tag in [*out.fold.unique(),"all"]:
            use=out.fold.eq(tag) if tag!="all" else np.ones(len(out),bool)
            z=v[use].groupby(out.origin[use]//DAY).mean()
            daily.extend(dict(fold=tag,ref=ref,arm=chall,day=k,gain=c) for k,c in z.items())
            if tag=="all":
                records.extend(dict(ref=ref,arm=chall,gain=z.mean(),**s) for s in blocks(z.to_numpy()))
    pd.DataFrame(daily).to_csv(OUT/"har-rv-daily.csv",index=False)
    pd.DataFrame(records).to_csv(OUT/"har-rv-comp.csv",index=False)
    pd.DataFrame(stats).to_csv(OUT/"har-rv-fits.csv",index=False)

if __name__=="__main__":
    with attempt("RV_HAR_STYLE_BENCHMARK"):
        run()
