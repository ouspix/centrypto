"""Causal scattering and long-memory gates on native one-hour risk."""
import argparse
import time
import numpy as np
import pandas as pd
from scipy.signal import lfilter

from audit_common import OUT,PREV,TABLE,DAY,MIN,ladder,pq,write_csv,score_dates,split_fit,avg_loss,Q
from cheap import flat_design,CORE,tree,pin
from har import history as har_features

SCALES=(4,8,16)
WINDOW=256
AVERAGE=32


def rolling(x,n):
    s=np.concatenate([np.zeros((1,x.shape[1])), np.cumsum(x,axis=0,dtype="float64")])
    i=np.arange(1,len(x)+1)
    return s[i]-s[np.maximum(0,i-n)]


def band(x,valid,length):
    t=np.arange(4*length+1,dtype=float)
    env=np.exp(-.5*((t-2*length)/length)**2)
    oscillation=np.exp(2j*np.pi*t/length)
    h=env*(oscillation-(env*oscillation).sum()/env.sum())/env.sum()
    support=lfilter(env/env.sum(),[1],valid.astype(float),axis=0)>=.85
    support[:len(t)-1]=False
    z=lfilter(h,[1],np.where(valid,x,0),axis=0)
    return np.where(support,abs(z),0.),support


def summarize(x,m,n):
    nobs=rolling(m,n)
    good=nobs>=.85*n
    r=rolling(np.where(m,x,0.),n)/np.maximum(1,nobs)
    return np.where(good,np.log1p(np.maximum(r,0)),0),good


def scattering(x,mask):
    base=[]
    first=[]
    second=[]
    gate=rolling(mask,WINDOW)>=.9*WINDOW
    # Match the raw control's averaging support to every causal cascade.
    horizons={WINDOW,*(AVERAGE+4*s for s in SCALES),
              *(AVERAGE+4*(s+r) for s in SCALES for r in SCALES if r>s)}
    for length in sorted(horizons):
        for v in (x*x,abs(x)):
            q,m=summarize(v,mask,length)
            base.extend([q,m])
    for s in SCALES:
        z,m=band(x,mask,s)
        q,k=summarize(z,m,AVERAGE)
        first.extend([q,k])
        for r in SCALES:
            if r<=s:
                continue
            u,valid=band(z,m,r)
            q,have=summarize(u,valid,AVERAGE)
            second.extend([q,have])
    return np.stack(base,axis=2).astype("float32"),np.stack(first,axis=2).astype("float32"),np.stack(second,axis=2).astype("float32"),gate


def fit_predict(x,y,scale,train,test,levels):
    fit=x[train]
    yy=y[train]/scale[train]
    out=[tree(fit,yy,scale[train],q).predict(x[test])*scale[test] for q in levels]
    return np.sort(np.maximum(np.column_stack(out),0),axis=1)


def native_core():
    p,o,a,d,y,t=split_fit()
    n=len(p["coins"])
    vol=p["vol"].ravel()
    active=p["active"].ravel()
    core=flat_design(d,np.arange(len(o)),a,vol,CORE,CORE)
    bars=np.repeat(np.arange(len(p["origin"])),n)
    return p,o,a,y[:,5],t[:,5],core,vol,active,bars


def scatter_run():
    begin=time.monotonic()
    p,o,a,y,t,core,vol,active,bars=native_core()
    x=p["values"][:,:,0]*10000.
    mask=p["observed"][:,:,0]
    simple,first,second,gate=scattering(x,mask)
    xx=x[:800].copy()
    old=scattering(xx,mask[:800])
    xx[600:]+=100
    new=scattering(xx,mask[:800])
    for m,n in zip(old,new):
        np.testing.assert_array_equal(m[:600],n[:600])
    adds=[g.reshape(len(core),-1) for g in (simple,first,second)]
    A=np.column_stack([core,adds[0]])
    B=np.column_stack([A,adds[1]])
    C=np.column_stack([B,adds[2]])
    eligible=active&gate.ravel()
    support=pd.DataFrame(dict(origin=o,asset=a,active=active,eligible=eligible))
    support["fold"]=pd.to_datetime(support.origin,unit="ms",utc=True).dt.strftime("%Y-%m")
    write_csv("scattering-coverage",support.groupby(["fold","asset"])[["active","eligible"]].sum().reset_index())
    scale=vol*np.sqrt(61/5)
    out=[]
    for tag,a0,b,c in TABLE:
        common=eligible&(t>0)&np.isfinite(y)
        fit=np.flatnonzero(common&(bars%3==0)&(o+61*MIN<a0)&(t<a0))
        te=np.flatnonzero(common&(o>=b)&(o+61*MIN<c)&(t<c))
        z=pd.DataFrame(dict(origin=o[te],asset=a[te],fold=tag,y=y[te]))
        native=ladder(tag,"rv60").query("arm=='tree'").set_index(["origin","asset"])
        k=native.reindex(pd.MultiIndex.from_frame(z[["origin","asset"]]))
        z["high_vol"]=k.high_vol.to_numpy()
        ref=k[["q0","q1","q2"]].to_numpy()
        losses={"reference":avg_loss(y[te],ref)}
        for name,xx in [("A",A),("B",B),("C",C)]:
            f0=time.monotonic()
            pred=fit_predict(xx,y,scale,fit,te,Q)
            losses[name]=avg_loss(y[te],pred)
            z[[name+"50",name+"80",name+"95"]]=pred
            print(tag,name,len(fit),len(te),round(time.monotonic()-f0,2),flush=True)
        for k,v in losses.items():
            z[k+"_loss"]=v
        out.append(z)
    f=pd.concat(out,ignore_index=True)
    pq(f,OUT/"scattering-predictions.parquet")
    records=[]; ci=[]
    for ref,arm in [("A","C"),("B","C"),("reference","C"),("A","B")]:
        g=f.assign(gain=f[ref+"_loss"]-f[arm+"_loss"])
        groups=[("all",g),("high_vol",g[g.high_vol]),("other_vol",g[~g.high_vol])]
        groups.extend((f"asset_{i}",g0) for i,g0 in g.groupby("asset"))
        groups.extend((str(k),g0) for k,g0 in g.groupby("fold"))
        for scope,m in groups:
            dd=m.groupby(m.origin//DAY).gain.mean()
            records.append(dict(ref=ref,arm=arm,scope=scope,rows=len(m),days=len(dd),gain=dd.mean(),
                                runtime_seconds=time.monotonic()-begin if scope=="all" else None))
        ci.append(score_dates(g.assign(comparison=ref+"_to_"+arm),["comparison"],["gain"]))
    write_csv("scattering",pd.DataFrame(records))
    write_csv("scattering-blocks",pd.concat(ci))


def memory_run():
    p,o,asset,y,t,core,vol,active,bars=native_core()
    x=p["values"][:,:,0]*1e4
    m=p["observed"][:,:,0]
    ticks=len(x)
    a=p["values"][:,:,5]
    am=p["observed"][:,:,5]
    ids=np.arange(ticks)
    latest=np.maximum(ids[:,None]+np.arange(-11,1),0)
    z=np.where(m,x,0)
    short=[z[latest].transpose(0,2,1),m[latest].transpose(0,2,1),har_features(x/10000,m).reshape(ticks,x.shape[1],9)]
    hour=[]
    for values,mask in [(z*z,m),(z,m),(a,am)]:
        cnt=rolling(mask,12)
        avg=rolling(np.where(mask,values,0),12)/np.maximum(1,cnt)
        hour.extend([avg,cnt/12])
    blocks=np.stack(hour,axis=2)
    first=(ids[:,None]-np.arange(12,277,12)).clip(0)
    ordered=blocks[first].transpose(0,2,1,3)
    rng=np.random.default_rng(815)
    order=rng.random((ticks,1,23,1)).argsort(axis=2)
    scrambled=np.take_along_axis(ordered,order,axis=2)
    base=np.column_stack([core]+[v.reshape(len(o),-1) for v in short]).astype("float32")
    long=np.column_stack([base,ordered.reshape(len(o),-1)]).astype("float32")
    shuffle=np.column_stack([base,scrambled.reshape(len(o),-1)]).astype("float32")
    scale=vol*np.sqrt(61/5)
    _,a0,b,_=TABLE[0]
    common=(bars>=287)&active&(t>0)&np.isfinite(y)
    train=np.flatnonzero(common&(bars%3==0)&(t<a0)&(o+61*MIN<a0))
    te=np.flatnonzero(common&(o>=a0)&(t<b)&(o+61*MIN<b))
    f=pd.DataFrame(dict(origin=o[te],asset=asset[te],y=y[te]))
    logs=[]
    for name,q in [("recent_hour",base),("ordered",long),("shuffled",shuffle)]:
        begin=time.monotonic()
        pred=fit_predict(q,y,scale,train,te,[.8])[:,0]
        f[name+"_loss"]=pin(y[te],pred,.8)
        f[name]=pred
        logs.append(dict(arm=name,fit_rows=len(train),rows=len(te),seconds=time.monotonic()-begin))
    scores=[]
    for name in ("recent_hour","shuffled"):
        gap=(f[name+"_loss"]-f.ordered_loss).groupby(f.origin//DAY).mean()
        scores.append(dict(ref=name,arm="ordered",gain=gap.mean(),days=len(gap),rows=len(f),advance=gap.mean()>=.05))
    write_csv("long-memory",pd.DataFrame(scores))
    write_csv("long-memory-fit",pd.DataFrame(logs))
    pq(f,OUT/"long-memory-predictions.parquet")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("method",choices=["scattering","memory"])
    name=p.parse_args().method
    (scatter_run if name=="scattering" else memory_run)()
