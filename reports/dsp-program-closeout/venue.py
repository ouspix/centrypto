"""Official Binance candle normalization and earlier-only cross-venue scoring."""
import sys,json,hashlib,zipfile
from pathlib import Path
import numpy as np
import pandas as pd
import joblib
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-program-continuation"))
from common import RT,DAY,MIN,months,blocks,pq,sha,dump

from cheap import CORE,flat_design,tree,pin
from har import history as har_features
from download import RAW,SYMBOLS,BASE

S=["t","o","h","l","c","v","close_t","quote","n","buy","buy_quote","ignore"]
REF=RT/"program-20261203/ladder"
Q=(.5,.8,.95)
COINS=json.loads((RT/"zip-extension/panel/panel.json").read_text())["asset_ids"]
ASSET=np.array([COINS.index("hyperliquid:mainnet:perp:"+s.replace("USDT","")) for s in SYMBOLS])
START=int(pd.Timestamp("2025-11-18 00:00:00Z").value//10**6)
STOP=int(pd.Timestamp("2026-12-01 00:00:00Z").value//10**6)
STEP=5*MIN
SCALES=np.sqrt(61/5)

def load_candles():
    src=json.loads((BASE/"sources.json").read_text())
    rows=[]; norm=[]
    for r in src:
        if r["status"]!="verified":
            continue
        file=RAW/r["source"].rsplit("/",1)[1]
        if sha(file)!=r["sha256"]:
            raise ValueError(f"{file} changed")
        with zipfile.ZipFile(file) as z:
            if len(z.namelist())!=1:
                raise ValueError(file)
            with z.open(z.namelist()[0]) as inner:
                f=pd.read_csv(inner,header=None,names=S)
        f=f.loc[pd.to_numeric(f.t,errors="coerce").notna()].apply(pd.to_numeric,errors="raise")
        calendar=pd.Period(r["period"],freq="M" if r["archive"]=="monthly" else "D")
        if not (f.t.between(calendar.start_time.value//10**6,calendar.end_time.value//10**6).all() and
                (f.t%MIN==0).all() and (f.close_t==f.t+(MIN-1)).all()):
            raise ValueError(f"false minute clock: {file}")
        if (f.duplicated("t").any() or not (np.isfinite(f[S[:-1]].to_numpy()).all()) or
                (f[["o","h","l","c"]]<=0).any().any() or (f[["v","n","quote","buy"]]<0).any().any() or
                not (f.h>=f[["o","c","l"]].max(axis=1)).all() or not(f.l<=f[["o","c","h"]].min(axis=1)).all()):
            raise ValueError(f"bad OHLC {file}")
        f["symbol"]=r["symbol"]
        f["source"]=file.name
        norm.append(f[["symbol","t","o","h","l","c","v","n","source"]])
        rows.append(dict(symbol=r["symbol"],file=file.name,rows=len(f),first=int(f.t.min()),
                         last=int(f.t.max()),zero_volume=int((f.v==0).sum())))
    if not norm:
        raise ValueError("unavailable free minute data")
    d=pd.concat(norm,ignore_index=True)
    if d.duplicated(["symbol","t"]).any():
        raise ValueError("overlapping or duplicate source")
    d=d[d.t.between(START,STOP-1)]
    pq(d,BASE/"candles.parquet")
    pd.DataFrame(rows).to_csv(BASE/"file-inventory.csv",index=False)
    return d

def build(d):
    t=np.arange(START,STOP,MIN,dtype=np.int64)
    dates=np.arange(START+10*MIN,STOP,STEP,dtype=np.int64)
    ids=np.arange(len(SYMBOLS))
    sample=pd.MultiIndex.from_product([t,SYMBOLS],names=["t","symbol"])
    x=d.set_index(["t","symbol"]).reindex(sample)
    x={k:x[k].to_numpy(dtype=np.float64).reshape(-1,len(ids)) for k in "ohlcv"}
    with np.errstate(divide="ignore",invalid="ignore"):
        old=np.vstack([np.full(len(ids),np.nan),x["c"][:-1]])
        close_square=np.log(x["c"]/old)**2
        close_square=np.where(np.isfinite(close_square),close_square,0.)
        prefix=np.vstack([np.zeros((1,len(ids))),np.cumsum(close_square,axis=0)])
        cc=np.vstack([np.zeros((1,len(ids)),dtype=int),np.cumsum(np.isfinite(x["o"]),axis=0)])
        start=(dates-START)//MIN+1
        end=start+60
        safe=np.minimum(end,len(t)); first=np.minimum(start,len(t)-1)
        whole=(cc[safe]-cc[first]==60)&(end<=len(t))[:,None]
        first_return=np.log(x["c"][first]/x["o"][first])**2
        actual=np.where(whole,np.sqrt(np.maximum(prefix[safe]-prefix[np.minimum(first+1,len(t))]+first_return,0.))*10000,np.nan)
        def aggregate(offset):
            right=(dates-START)//MIN-offset
            ix=right[:,None]+np.arange(-5,0)
            history={k:z[ix] for k,z in x.items()}
            prev=right[:,None]+np.arange(-10,-5)
            b=np.isfinite(history["o"]).all(axis=1)
            c=b&np.isfinite(x["o"][np.clip(prev,0,None)]).all(axis=1)&(prev>=0).all(axis=1)[:,None]
            o,h,l,z,w=history["o"][:,0],np.max(history["h"],axis=1),np.min(history["l"],axis=1),history["c"][:,-1],np.sum(history["v"],axis=1)
            r=np.log(z/x["c"][np.clip(prev[:,-1],0,None)])
            phase=(dates%DAY+1000)*2*np.pi/DAY
            data=np.zeros((*b.shape,27),"float32")
            mask=np.zeros_like(data,dtype=bool)
            age=np.zeros_like(data)
            for k,y in {0:r,1:abs(r),2:np.log(h/l),3:np.log(z/o),4:np.where(h>l,(z-l)/(h-l),.5),
                        5:np.log1p(w),6:np.log1p(w*z),7:np.log1p(w)-np.log1p(np.sum(x["v"][np.clip(prev,0,None)],axis=1)),
                        10:np.sin(phase)[:,None],11:np.cos(phase)[:,None]}.items():
                is_valid=c if k in (0,1,7) else b
                data[:,:,k]=np.where(is_valid,y,0.)
                mask[:,:,k]=is_valid
                age[:,:,k]=offset+1/60 if k not in (10,11) else 0
            rv=np.zeros_like(r)
            m=np.isfinite(r)&c
            for n in (12,72):
                cp=np.vstack([np.zeros((1,len(ids))),np.cumsum(np.where(m,abs(r)*1e4,0.),axis=0)])
                cs=np.vstack([np.zeros((1,len(ids))),np.cumsum(m,axis=0)])
                q=np.arange(1,len(r)+1);i=np.maximum(q-n,0)
                rv+=(cp[q]-cp[i])/np.maximum(cs[q]-cs[i],1)
            return (data,mask,age),np.clip(rv/2,1,2000),b
        return dates,actual,aggregate(0),aggregate(5)

def score(dates,y,base,delay):
    ids=np.tile(ASSET,len(dates))
    source=np.repeat(dates,len(ASSET))
    slot=(np.repeat(np.arange(len(dates)),len(ASSET))%3)==0
    values=y.ravel()
    f=[]
    summaries=[]
    data,vol,active=base
    v=vol.ravel();active=active.ravel()
    scale=v*SCALES
    yy=values/scale
    har=np.column_stack([ids,har_features(data[0][:,:,0],data[1][:,:,0])]).astype("float32")
    for tag,a,b,c in months():
        avail=active&np.isfinite(yy)
        ti=np.flatnonzero(avail&slot&(source+61*MIN<a))
        dv=np.flatnonzero(avail&(source>=a)&(source+61*MIN<b))
        te=np.flatnonzero((source>=b)&(source<c))
        use=(active[te]&(source[te]+61*MIN<c)&np.isfinite(yy[te]))
        if len(ti)<100 or len(dv)<100:
            raise ValueError(f"{tag} has insufficient fitting support")
        def design(d,z,rows):
            return flat_design(d,rows,ids,z,CORE,CORE)
        x=design(data,v,ti);test=design(data,v,te);dev=design(data,v,dv)
        package=joblib.load(REF/f"{tag}-rv60.joblib")
        models=package[3]
        tv=[tree(x,yy[ti],scale[ti],q) for q in Q]
        ratio=np.column_stack([np.quantile(yy[ti[ids[ti]==i]],Q) for i in ASSET])
        idlookup=np.array([list(ASSET).index(i) for i in ids[te]])
        raw=[m.predict(test) for m in models]
        calibrate=[np.quantile(yy[dv]-m.predict(dev),q) for m,q in zip(models,Q)]
        d2,v2,ok2=delay
        dtest=design(d2,v2.ravel(),te)
        lin=StandardScaler().fit(har[ti])
        tr=lin.transform(har[ti])
        z=np.log1p(values[ti])
        re=Ridge(10.).fit(tr,z,sample_weight=v[ti]/v[ti].mean())
        eps=np.quantile(z-re.predict(tr),Q)
        hp=np.expm1(re.predict(lin.transform(har[te]))+eps[:,None])
        high=np.array([np.quantile(v[ti[ids[ti]==i]],.75) for i in ASSET])
        result=pd.DataFrame(dict(origin=source[te],fold=tag,contract=np.array(SYMBOLS)[idlookup],eligible=active[te],
                 ready=np.isfinite(yy[te]),known=use,delayed_eligible=ok2.ravel()[te],high_vol=v[te]>=high[idlookup],
                 y=np.where(use,values[te],np.nan)))
        preds={"vol":ratio[:,idlookup]*scale[te],"target_har":hp,"target_tree":np.array([m.predict(test) for m in tv])*scale[te],
           "zero":np.array(raw)*scale[te],"adapted":(np.array(raw)+np.array(calibrate)[:,None])*scale[te],
           "zero_delayed":np.array([m.predict(dtest) for m in models])*v2.ravel()[te]*SCALES}
        for name,yhat in preds.items():
            xx=use if name!="zero_delayed" else use&ok2.ravel()[te]
            qv=np.sort(np.maximum(yhat,0),axis=0)
            result["loss_"+name]=np.where(xx,np.mean([pin(values[te],p,q) for p,q in zip(qv,Q)],axis=0),np.nan)
            for j,z0 in enumerate(qv):
                result[f"{name}_{j}"]=np.where(active[te] if name!="zero_delayed" else ok2.ravel()[te],z0,np.nan)
        assert not result.duplicated(["origin","contract"]).any()
        f.append(result)
        print(tag,int(use.sum()),flush=True)
    x=pd.concat(f,ignore_index=True)
    pq(x,BASE/"venue-opportunities.parquet")
    comparisons=[]
    for ref,arm in [("vol","zero"),("target_har","zero"),("target_tree","zero"),("zero","adapted"),
                    ("target_har","adapted"),("target_har","target_tree"),("zero","zero_delayed"),
                    ("target_har","zero_delayed")]:
        z=x.assign(gain=x["loss_"+ref]-x["loss_"+arm],day=x.origin//DAY).dropna(subset="gain")
        for dim,val,g in [("all","all",z),*[(k,v,s) for k in ("contract","fold","high_vol") for v,s in z.groupby(k)],
                          *[(f"without_{k}",v,z[z[k]!=v]) for k in ("contract","fold") for v in z[k].unique()]]:
            daily=g.groupby("day").gain.mean()
            rec=dict(ref=ref,arm=arm,group=dim,value=val,gain=daily.mean(),n=len(g),days=len(daily),
                     equal_contract_gain=g.groupby("contract").gain.mean().mean())
            if dim=="all":comparisons.extend(dict(rec,**s) for s in blocks(daily.reindex(range(int(daily.index.min()),int(daily.index.max())+1)).to_numpy()))
            else:comparisons.append(rec)
    pd.DataFrame(comparisons).to_csv(BASE/"venue-results.csv",index=False)

def main():
    candles=load_candles()
    dates,y,base,delay=build(candles)
    cov=[]
    for tag,a,b,c in months():
        sel=(dates>=b)&(dates<c)
        for i,k in enumerate(SYMBOLS):
            use=base[2][sel,i]&np.isfinite(y[sel,i])&(dates[sel]+61*MIN<c)
            cov.append(dict(fold=tag,contract=k,calendar=int(sel.sum()),forecastable=int(base[2][sel,i].sum()),scored=int(use.sum()),
                occupied_days=len(set(dates[sel][use]//DAY)),path_fraction=float(use.mean())))
    table=pd.DataFrame(cov)
    table.to_csv(BASE/"venue-coverage.csv",index=False)
    print("minimum coverage",table.path_fraction.min(),flush=True)
    score(dates,y,base,delay)
if __name__=="__main__":
    main()
