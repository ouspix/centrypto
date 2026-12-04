"""Conditional bounds and two globally shared OHLC sensitivity scenarios."""
import sys
import json
from pathlib import Path
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-program-continuation"))
from common import RT,BASE,OLD,MIN,DAY,CUTOFF,panel,months,checked_patch,pq,dump,verify_direction
from data import NATIVE,BOUND
from history import native_receipts,validate_minutes,target_chunk
sys.path.insert(0,str(OLD/"scoring"))
from bounds import ratio_bound
R=RT/"program-closeout"

def tape(p):
    t0=int(p["origin"][0])
    cols=["instrument_id","timestamp","available_at","open","high","low","close","volume"]
    d=pd.read_parquet(NATIVE,columns=cols,filters=[("instrument_id","in",p["coins"]),("timestamp",">=",t0),
                    ("timestamp","<",CUTOFF)])
    native_receipts(d)
    d=pd.concat([d,pd.read_parquet(checked_patch(),columns=cols)],ignore_index=True)
    mask=validate_minutes(d)&(d.available_at<=CUTOFF)
    d=d.loc[mask]
    n=((CUTOFF-t0)//(5*MIN)+14)*5
    x={k:np.full((n,14),np.nan) for k in ("open","high","low","close")}
    x["available_at"]=np.zeros((n,14),dtype=np.int64)
    ix=((d.timestamp.to_numpy()-t0)//MIN,pd.Categorical(d.instrument_id,categories=p["coins"]).codes)
    for k in x:x[k][ix]=d[k]
    b=pd.read_parquet(BOUND/"bars.parquet",columns=cols[:-1],
                     filters=[("timestamp",">=",t0),("timestamp","<",CUTOFF),("instrument_id","in",p["coins"])])
    if b.duplicated(["instrument_id","timestamp"]).any():raise ValueError("ambiguous aggregate")
    a={k:np.full((n//5,14),np.nan) for k in ("open","high","low","close","available_at")}
    i=((b.timestamp.to_numpy()-t0)//(5*MIN),pd.Categorical(b.instrument_id,categories=p["coins"]).codes)
    for k in a:a[k][i]=b[k]
    a["official"]=np.zeros(a["open"].shape,bool)
    raw=RT/"november-gap/raw"
    for idx,coin in enumerate(p["coins"]):
        symbol=coin.rsplit(":",1)[1]
        source=json.loads((raw/f"5m-{symbol}.json").read_text())
        for row in source["rows"]:
            t=int(row["t"])
            if not (t0<=t<CUTOFF and t%(5*MIN)==0 and int(row["T"])==t+5*MIN-1 and row["s"]==symbol and row["i"]=="5m"):
                continue
            j=(t-t0)//(5*MIN)
            good=all(a[k][j,idx]==float(row[k[0]]) for k in ("open","high","low","close"))
            a["official"][j,idx]=good
    return t0,x,a

def gated(x,a):
    n=len(x["open"])//5
    z={k:v.reshape(n,5,14) for k,v in x.items()}
    observed=z["available_at"]>0
    count=observed.sum(1)
    avail=np.isfinite(a["available_at"])&(a["available_at"]<=CUTOFF)
    def near(u,v):
        return np.isclose(u,v,rtol=0,atol=1e-10)
    compatible=(~observed|((z["high"]<=a["high"][:,None,:])&(z["low"]>=a["low"][:,None,:]))).all(1)
    compatible &= (~observed[:,0]|near(a["open"],z["open"][:,0]))&(~observed[:,-1]|near(a["close"],z["close"][:,-1]))
    complete=avail&(count==5)
    high=np.max(np.where(observed,z["high"],-np.inf),axis=1)
    low=np.min(np.where(observed,z["low"],np.inf),axis=1)
    compatible &= np.isfinite(a["low"])&np.isfinite(a["high"])&(a["low"]>0)&(a["open"]>=a["low"])&(a["open"]<=a["high"])&(a["close"]>=a["low"])&(a["close"]<=a["high"])
    part=avail&(count<5)&((count>0)|a["official"])
    return part&compatible,dict(compatible_partial=int((part&compatible).sum()),conflicting_partial=int((part&~compatible).sum()),
            fully_observed=int(complete.sum()),fully_observed_agree=int((complete&compatible&near(high,a["high"])&near(low,a["low"])).sum()),
            empty_aggregate_buckets=int((avail&(count==0)).sum()),
            raw_official_empty=int((avail&(count==0)&a["official"]).sum()))

def witness(x,a,gate,orientation):
    out={k:v.copy() for k,v in x.items()}
    added=0
    for g,i in np.argwhere(gate):
        j=5*g
        ix=np.arange(j,j+5)
        use=ix[out["available_at"][ix,i]==0]
        if orientation<0:
            use=use[::-1]
        h,l=a["high"][g,i],a["low"][g,i]
        mid=(h+l)/2
        for k in ("open","close"):out[k][use,i]=mid
        if j in use:out["open"][j,i]=a["open"][g,i]
        if j+4 in use:out["close"][j+4,i]=a["close"][g,i]
        out["high"][use,i]=np.maximum(out["open"][use,i],out["close"][use,i])
        out["low"][use,i]=np.minimum(out["open"][use,i],out["close"][use,i])
        if out["high"][ix,i].max()<h:out["high"][use[0],i]=h
        if out["low"][ix,i].min()>l:out["low"][use[-1],i]=l
        out["available_at"][use,i]=int(a["available_at"][g,i])
        if (out["open"][j,i]!=a["open"][g,i] or out["close"][j+4,i]!=a["close"][g,i] or
            out["high"][ix,i].max()!=h or out["low"][ix,i].min()!=l):
            raise ValueError("incoherent aggregate completion")
        added+=len(use)
    assert np.array_equal(out["available_at"][x["available_at"]>0],x["available_at"][x["available_at"]>0])
    return out,added

def possibilities(f,x,a,gate,t0,cut):
    """Necessary marginal class possibilities. Shared constraints are relaxed at this stage."""
    i=f.asset.to_numpy()
    start=((f.origin.to_numpy()-t0)//MIN)+1
    entry=f.entry_proxy.to_numpy()
    band=np.maximum(28,1.5*np.sqrt(12)*f.volatility.to_numpy())/10000
    upper=entry*(1+band)
    lower=entry*(1-band)
    live=np.ones(len(f),bool)
    U=np.zeros_like(live);L=U.copy();B=U.copy()
    for j in range(60):
        k=start+j
        bucket=k//5
        observed=(x["available_at"][k,i]>0)&(x["available_at"][k,i]<cut)
        bound=gate[bucket,i]&(a["available_at"][bucket,i]<cut)
        u0=x["high"][k,i]>=upper
        l0=x["low"][k,i]<=lower
        up=np.where(observed,u0,~bound|(a["high"][bucket,i]>=upper))
        lo=np.where(observed,l0,~bound|(a["low"][bucket,i]<=lower))
        # If the aggregate open/close at the minute edge already crosses a barrier,
        # the missing minute must hit that side. These are sufficient conditions.
        force_up=(observed&u0)|(~observed&bound&(((k%5==0)&(a["open"][bucket,i]>=upper))|((k%5==4)&(a["close"][bucket,i]>=upper))))
        force_lo=(observed&l0)|(~observed&bound&(((k%5==0)&(a["open"][bucket,i]<=lower))|((k%5==4)&(a["close"][bucket,i]<=lower))))
        U |= live&up&~force_lo
        L |= live&lo&~force_up
        B |= live&up&lo
        force_bucket=bound&(k%5==4)&(k-4>=start)&((a["high"][bucket,i]>=upper)|(a["low"][bucket,i]<=lower))
        live &= ~(force_up|force_lo|force_bucket)
    unknown=~np.isfinite(entry)
    return np.column_stack((U|unknown,L|unknown,B|unknown,live|unknown))

def paired(f,kind):
    p=f.prior.to_numpy();q=f.adjusted.to_numpy()
    known=f.outcome.isin(["upper","lower"]).to_numpy()
    losses=[p*p-q*q,(1-p)**2-(1-q)**2]
    base=np.where(f.outcome.eq("upper"),losses[1],losses[0])
    records=[]
    for day,ix in f.groupby(f.origin//DAY).indices.items():
        kc=known[ix]
        s=base[ix][kc].sum();n=kc.sum()
        sub=ix[~kc & f.outcome.isin(["missing_entry","gap"]).to_numpy()[ix]]
        u,l,nonres=f[["upper_ok","lower_ok","nonresolved_ok"]].to_numpy(bool)[sub].T
        if kind=="unconstrained":u[:]=True;l[:]=True;nonres[:]=True
        may=u|l
        needed=may&~nonres
        lower=np.minimum(np.where(u,losses[1][sub],np.inf),np.where(l,losses[0][sub],np.inf))
        higher=np.maximum(np.where(u,losses[1][sub],-np.inf),np.where(l,losses[0][sub],-np.inf))
        opt=may&nonres
        records.append(dict(day=day,known=int(n),hours_unknown=len(sub),mandatory=int(needed.sum()),
            low=ratio_bound(s+lower[needed].sum(),n+needed.sum(),lower[opt],True),
            high=ratio_bound(s+higher[needed].sum(),n+needed.sum(),higher[opt],False)))
    return pd.DataFrame(records)

def evaluate(f,x,t0):
    outcomes=np.full(len(f),"gap",dtype="<U16")
    labels=np.array(["upper","lower","neither","ambiguous","missing_entry","gap"])
    for tag,a,b,c in months():
        take=np.flatnonzero(f.fold.eq(tag).to_numpy())
        base=(f.origin.to_numpy()[take]-t0)//MIN+1
        for j in range(0,len(base),3000):
            ids=take[j:j+3000]
            cutrows=base[j:j+3000]
            i=f.asset.to_numpy()[ids]
            vision={k:x[k][cutrows.min():cutrows.max()+60] for k in ("open","high","low","available_at")}
            # Existing late receipts still censor every candidate's consumed future prefix.
            active=vision["available_at"]<c
            vision["available_at"]=np.where(active,vision["available_at"],0)
            vision["open"]=np.where(active,vision["open"],np.nan)
            block=target_chunk(vision,cutrows-cutrows.min(),np.broadcast_to(f.volatility.to_numpy()[ids,None],(len(ids),14)))
            outcomes[ids]=labels[block["raw_outcome"][np.arange(len(ids)),i]]
    return outcomes

def main():
    p=panel()
    f=pd.read_parquet(verify_direction(),columns=["origin","coin","fold","outcome","entry_proxy","volatility","prior","adjusted"])
    f=f.loc[~f.outcome.isin(["immature","ineligible"])].reset_index(drop=True)
    f["asset"]=pd.Categorical(f.coin,categories=p["coins"]).codes
    t0,x,a=tape(p)
    gates,evidence=gated(x,a)
    missing=f.outcome.isin(["gap","missing_entry"])
    options=np.ones((len(f),4),bool)
    for tag,_,b,c in months():
        mask=f.fold.eq(tag)&missing
        options[mask]=possibilities(f.loc[mask],x,a,gates,t0,c)
    void=~options.any(1)
    options[void]=True
    f["upper_ok"]=options[:,0];f["lower_ok"]=options[:,1];f["nonresolved_ok"]=options[:,2:].any(1)
    groups=[]
    for kind in ("unconstrained","aggregate_necessary"):
        r=paired(f,kind)
        r.assign(kind=kind).to_csv(R/f"overlap-{kind}-daily.csv",index=False)
        groups.append(dict(kind=kind,low=r.low.mean(),high=r.high.mean(),forced_resolved=int(r.mandatory.sum())))
    fixed=np.isin(f.outcome,["upper","lower","neither","ambiguous"])
    result=[]
    for orientation in (1,-1):
        completed,added=witness(x,a,gates,orientation)
        y=evaluate(f,completed,t0)
        np.testing.assert_array_equal(y[fixed],f.loc[fixed,"outcome"].to_numpy())
        added_labels=missing.to_numpy()&np.isin(y,["upper","lower","neither","ambiguous"])
        known=np.isin(y,["upper","lower"])
        gain=((f.prior-(y=="upper"))**2-(f.adjusted-(y=="upper"))**2)
        d=gain[known].groupby(f.origin[known]//DAY).mean()
        key="high_earliest" if orientation==1 else "high_latest"
        f[key]=pd.Categorical(y)
        result.append(dict(scenario=key,shared_imputed_minutes=added,new_labels=int(added_labels.sum()),
                           remaining_unknown=int(missing.sum()-added_labels.sum()),new_resolved_sides=int((added_labels&known).sum()),
                           conditional_side_gain=float(d.mean())))
        del completed
    dump(R/"overlap-summary.json",dict(inventory=evidence,unknown=int(missing.sum()),
       void_relaxations=int(void.sum()),excluded_upper=int((missing&~f.upper_ok).sum()),
       excluded_lower=int((missing&~f.lower_ok).sum()),bounds=groups,witnesses=result))
    pq(f,R/"overlap-path-diagnostics.parquet")
if __name__=="__main__":
    main()
