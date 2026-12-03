"""Read the old vintages and attach distinct, availability-stamped future labels."""
from pathlib import Path
import numpy as np
import pandas as pd
from common import OUT, RT, OLD, HERE, BASE, panel, CUTOFF, MIN, months, checked_patch, native_receipts, validate_minutes, attempt, pq

BOUND=RT/"november-gap/boundary/dataset"
NATIVE=RT/"continuation-20261202/execution/minutes.parquet"
BOOKS=RT/"zip-extension/books"
TARGETS=["signed5","size5","endpoint15","endpoint60","endpoint240","rv60","adverse60"]
HORIZONS=[5,5,16,61,241,61,61]
GROUPS={"flow":[8,9],"derivatives":[12,13,14],"external":list(range(15,27)),
        "books":list(range(27,32)),"peer":list(range(32,35))}
CORE=[0,1,2,3,4,5,6,7,10,11]
BOOK_NAMES=["spread_bps","top_depth","top_imbalance","depth","imbalance"]
PEER_NAMES=["peer_signed_average","peer_abs_average","peer_fraction"]

def minute_matrix(p):
    col=["instrument_id","timestamp","available_at","open","high","low","close","volume"]
    first,last=int(p["origin"][0]),int(p["origin"][-1])
    d=pd.read_parquet(NATIVE,columns=col,filters=[("instrument_id","in",p["coins"]),
                     ("timestamp",">=",first),("timestamp","<",CUTOFF)])
    native_receipts(d)
    m=pd.read_parquet(checked_patch(),columns=col)
    d=pd.concat([d,m],ignore_index=True)
    mask=validate_minutes(d)&(d.available_at<=CUTOFF)
    d=d.loc[mask]
    ix=((d.timestamp.to_numpy()-first)//MIN,pd.Categorical(d.instrument_id,categories=p["coins"]).codes)
    shape=((last-first)//MIN+244,len(p["coins"]))
    matrix={}
    for k in ("open","close","low","available_at"):
        matrix[k]=np.zeros(shape,"int64") if k=="available_at" else np.full(shape,np.nan,"float64")
        matrix[k][ix]=d[k]
    return matrix

def path_targets(a,start):
    """Native path including observed terminal minute's open for endpoint returns."""
    entry=a["open"][start]
    active=np.isfinite(entry)
    ready=np.zeros_like(entry,dtype="int64")
    variance=np.zeros_like(entry)
    min_low=entry.copy()
    prior=entry.copy()
    out={}
    for i in range(241):
        ix=start+i
        clocks=a["available_at"][ix]
        active &= clocks>0
        ready=np.maximum(ready,clocks)
        if i<60:
            with np.errstate(divide="ignore",invalid="ignore"):
                variance+=np.log(a["close"][ix]/prior)**2
            prior=a["close"][ix]
            min_low=np.minimum(min_low,a["low"][ix])
        if i==59:
            out["rv60"]=(np.where(active,1e4*np.sqrt(variance),np.nan),np.where(active,ready,0))
            out["adverse60"]=(np.where(active,1e4*np.log(entry/min_low),np.nan),np.where(active,ready,0))
        if i in (15,60,240):
            with np.errstate(divide="ignore",invalid="ignore"):
                value=np.where(active,1e4*np.log(a["open"][ix]/entry),np.nan)
            out[f"endpoint{i}"]=(value,np.where(active,ready,0))
    return out

def target_tape(p):
    step=p["origin"]; roster=p["coins"]
    y=np.full((*p["active"].shape,len(TARGETS)),np.nan,"float32")
    clocks=np.zeros(y.shape,"int64")
    y[:,:,0]=np.where(p["target_mask"][:,:,0],p["targets"][:,:,0],np.nan)
    clocks[:,:,0]=np.where(p["target_mask"][:,:,0],p["label_end"][:,:,0],0)
    y[:,:,1]=abs(y[:,:,0]);clocks[:,:,1]=clocks[:,:,0]
    matrix=minute_matrix(p)
    start=(step-step[0])//MIN+1
    for i in range(0,len(step),1600):
        ix=slice(i,i+1600)
        for key,(target,ready) in path_targets(matrix,start[ix]).items():
            j=TARGETS.index(key)
            y[ix,:,j]=target
            clocks[ix,:,j]=ready
    return y,clocks

def book_panel(p):
    all_books=pd.read_parquet(sorted(BOOKS.glob("orderbooks_perps_*.parquet")),
                              columns=["coin","decision","t",*BOOK_NAMES])
    all_books=all_books.loc[all_books.decision<=CUTOFF+1000].copy()
    if all_books.duplicated(["coin","decision"]).any():
        raise ValueError("two book rows at one decision")
    map_coins={x.rsplit(":",1)[1]:i for i,x in enumerate(p["coins"])}
    all_books=all_books.loc[all_books.coin.isin(map_coins)]
    lag=(all_books.decision-all_books.t)/MIN
    ix=((all_books.decision.to_numpy()-int(p["times"][0]))//(5*MIN),all_books.coin.map(map_coins).to_numpy())
    valid=(ix[0]>=0)&(ix[0]<len(p["times"]))&(lag>=1)&(lag<=10)
    shape=(*p["active"].shape,len(BOOK_NAMES))
    values=np.zeros(shape,"float32")
    masks=np.zeros(shape,bool);age=np.zeros(shape,"float32")
    i,a=(v[valid] for v in ix)
    v=all_books.loc[valid,BOOK_NAMES].to_numpy(dtype="float32")
    v[:,[1,3]]=np.log1p(np.maximum(v[:,[1,3]],0))
    values[i,a]=v
    masks[i,a]=np.isfinite(v)
    age[i,a]=lag[valid].to_numpy()[:,None]
    return values,masks,age

def peer_panel(returns,observed):
    z=np.where(observed,returns,0)
    cnt=observed.sum(axis=1,keepdims=True)-observed
    values=np.stack(((z.sum(axis=1,keepdims=True)-z)/np.maximum(cnt,1),
                     (abs(z).sum(axis=1,keepdims=True)-abs(z))/np.maximum(cnt,1),cnt/(z.shape[1]-1)),axis=2)
    return values.astype("float32"),np.broadcast_to((cnt>=2)[...,None],values.shape),np.zeros(values.shape,"float32")

def standard_inputs(p):
    b=book_panel(p)
    peer=peer_panel(p["values"][:,:,0],p["observed"][:,:,0])
    return tuple(np.concatenate((p[k],x,z),axis=-1) for k,x,z in zip(("values","observed","ages"),b,peer))

def delayed_sources(v,m,a,minutes=15):
    """Conservative lag stress. Time-derived peer/book snapshots expire rather than being replayed stale."""
    v2=np.zeros_like(v)
    m2=np.zeros_like(m)
    a2=np.zeros_like(a)
    k=minutes//5
    for fam,idx in GROUPS.items():
        limit={"flow":5,"derivatives":125,"external":5760,"books":10,"peer":5}[fam]
        v2[k:,:,idx]=v[:-k,:,idx]
        a2[k:,:,idx]=a[:-k,:,idx]+minutes
        m2[k:,:,idx]=m[:-k,:,idx]&(a2[k:,:,idx]<=limit)
        if fam=="external":
            fast=[j for j in idx if j>=20]
            m2[k:,:,fast] &= a2[k:,:,fast]<=15
    v2[:,:,CORE]=v[:,:,CORE];m2[:,:,CORE]=m[:,:,CORE];a2[:,:,CORE]=a[:,:,CORE]
    return v2,m2,a2

def main():
    p=panel()
    for k in ("targets","target_mask","label_end"):
        p[k]=np.load(Path(RT/"zip-extension/panel")/(k+".npy"),mmap_mode="r")
    y,clocks=target_tape(p)
    v,m,a=standard_inputs(p)
    for k,x in dict(values=v,observed=m,ages=a,targets=y,ready=clocks).items():
        np.save(OUT/(k+".npy"),x)
    meta=pd.read_json(RT/"zip-extension/panel/panel.json",typ="series")
    names=[*meta.feature_names,*BOOK_NAMES,*PEER_NAMES]
    time=p["origin"]
    periods=pd.to_datetime(time,unit="ms",utc=True).strftime("%Y-%m")
    field_rows=[]
    for date in periods.unique():
        sel=periods==date
        for i,coin in enumerate(p["coins"]):
            for j,name in enumerate(names):
                ok=m[sel,i,j]; age=a[sel,i,j]
                field_rows.append(dict(instrument=coin,month=date,feature=name,
                    family=next((k for k,ix in GROUPS.items() if j in ix),"price_activity_clock"),
                    scheduled=int(sel.sum()),available=int(ok.sum()),
                    first_available_decision=int(time[sel][np.flatnonzero(ok)[0]]) if ok.any() else None,
                    max_age_minutes=float(age[ok].max()) if ok.any() else None))
    f=pd.DataFrame(field_rows)
    pq(f,OUT/"instrument-period-field.parquet")
    f.groupby(["month","feature","family"],as_index=False)[["scheduled","available"]].sum().to_csv(OUT/"feature-coverage.csv",index=False)
    data_rows=[]
    for tag,a0,b0,c0 in months():
        for stage,l,r in [("train",int(time[0]),a0),("inner",a0,b0),("outer",b0,c0)]:
            use=(time>=l)&(time<r)
            oo=time[use,None]
            for j,k in enumerate(TARGETS):
                elig=p["active"][use]
                known=np.isfinite(y[use,:,j])
                ready=clocks[use,:,j]
                mature=((oo+HORIZONS[j]*MIN)<r)&(ready<r)
                c=elig&known&mature
                data_rows.append(dict(fold=tag,stage=stage,target=k,scheduled=int(elig.size),
                     feature_eligible=int(elig.sum()),outcomes=int(c.sum()),
                     path_missing=int((elig&~known&((oo+HORIZONS[j]*MIN)<r)).sum()),
                     purged=int((elig&(~((oo+HORIZONS[j]*MIN)<r)|(known&(ready>=r)))).sum()),
                     occupied_days=int(np.unique((oo[:,0]//86400000)[c.any(axis=1)]).size)))
    pd.DataFrame(data_rows).to_csv(OUT/"target-coverage.csv",index=False)

if __name__=="__main__":
    with attempt("DATA"):
        main()
