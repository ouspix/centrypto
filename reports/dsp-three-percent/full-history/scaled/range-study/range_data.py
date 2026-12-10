"""Compare volatility measurements against the same future tape and build selected labels."""
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import scaled_data as base
from scaled_data import ar, HORIZONS, first_touch, grade

WORK = ar.RT/"range-volatility-retrain"
EVID = HERE/"evidence"
NAMES = ("close","range","close_blend","range_blend")
APRIL = int(pd.Timestamp("2026-04-01",tz="UTC").timestamp()*1000)


def bars(coin):
    join=ar.ix(ar.MAY)
    ready=ar.read("native-available_at",ar.DENSE)[:join,coin]
    timely=(ready>0)&(ready<=ar.read("origin",ar.DENSE)[:join]+ar.MIN+1000)
    def price(k):
        return np.r_[np.where(timely,ar.read("native-"+k,ar.DENSE)[:join,coin],np.nan),ar.read(k,ar.LATER)[:,coin]]
    return tuple(price(k) for k in ("close","high","low"))


def energy(bars):
    c,hi,lo = bars
    prev=np.r_[np.nan,c[:-1]]
    close=np.log(np.divide(c,prev,out=np.full_like(c,np.nan),where=(c>0)&(prev>0)))**2
    good=(hi>=lo)&(lo>0)&(prev>0)&np.isfinite(hi+lo+prev)
    inside=np.clip(prev,lo,hi)
    span=np.where(good,np.log(hi/lo)**2/(4*np.log(2))+np.log(inside/prev)**2,np.nan)
    return close,span


def rolling(v,n,required):
    # Direct window sums avoid subtracting cumulative variances on tiny moves.
    kernel=np.ones(n)
    count=np.convolve(np.isfinite(v),kernel,"valid")
    total=np.convolve(np.nan_to_num(v),kernel,"valid")
    out=np.full(len(v),np.nan)
    out[n:]=np.divide(total[:-1],count[:-1],out=np.full(len(count)-1,np.nan),where=count[:-1]>=required)
    return out


def variants(energies,h):
    fast,range_fast=[h*rolling(v,h,h) for v in energies]
    slow,range_slow=[h*rolling(v,60,45) for v in energies]
    return (fast,range_fast,(fast+slow)/2,(range_fast+range_slow)/2)


def compare(period,start,stop):
    offset,end=ar.ix(start),ar.ix(stop)
    active=ar.read("active")
    rows=[]
    for coin in range(len(ar.COINS)):
        # 61 bars warm the adjacent return and 60-minute trailing estimate.
        a=max(0,offset-61)
        series=tuple(v[a:end] for v in bars(coin))
        en=energy(series)
        for h in HORIZONS:
            estimates=variants(en,h)
            actual=np.full(len(en[0]),np.nan)
            actual[:-h+1]=np.convolve(en[0],np.ones(h),"valid")
            use=active[a:end,coin] & np.isfinite(actual) & (np.arange(len(actual))>=offset-a)
            for v in estimates:
                use &= np.isfinite(v)&(v>0)
            ii=np.flatnonzero(use)
            assert (ii+a+h<=end).all()
            day=(a+ii-offset)//1440
            for method,v in zip(NAMES,estimates):
                pred=v[ii]; truth=actual[ii]
                loss=np.log(pred)+truth/pred
                err=np.abs(np.sqrt(truth)-np.sqrt(pred))*1e4
                count=np.bincount(day)
                ls=np.bincount(day,weights=loss); es=np.bincount(day,weights=err)
                rows.extend((period,h,method,d,int(count[d]),ls[d],es[d]) for d in np.flatnonzero(count))
    df=pd.DataFrame(rows,columns=["period","horizon","method","day","n","sum_qlike","sum_mae_bp"])
    days=df.groupby(["period","horizon","method","day"],as_index=False)[["n","sum_qlike","sum_mae_bp"]].sum()
    days["qlike"]=days.sum_qlike/days.n
    days["mae_bp"]=days.sum_mae_bp/days.n
    return days


def run():
    WORK.mkdir(exist_ok=True); EVID.mkdir(exist_ok=True)
    parent=json.loads((base.EVIDENCE/"sources.json").read_text())
    for name,value in parent["inputs"].items():
        assert ar.digest(ar.ROOT/name)==value,name
    dev=compare("April selection",APRIL,ar.MAY)
    ranking=dev.groupby("method").qlike.mean()
    choice=min(NAMES[1:],key=ranking.get)
    ar.savej(EVID/"choice.json",dict(method=choice,april_qlike=ranking.to_dict(),
             protocol=ar.digest(HERE/"PROTOCOL.md")))
    print("Selected on April only:",choice,ranking.to_dict(),flush=True)
    days=pd.concat([dev,compare("early",ar.JUNE,ar.PIVOT),compare("late",ar.PIVOT,ar.END)])
    days.to_csv(EVID/"volatility-daily.csv",index=False)
    days.groupby(["period","horizon","method"]).agg(known=("n","sum"),qlike=("qlike","mean"),
                  mae_bp=("mae_bp","mean")).to_csv(EVID/"volatility-comparison.csv")
    active=ar.read("active")
    shape=(*active.shape,len(HORIZONS))
    width=np.lib.format.open_memmap(WORK/"width.npy",mode="w+",shape=shape,dtype="float32")
    code=np.lib.format.open_memmap(WORK/"outcome.npy",mode="w+",shape=shape,dtype="int8")
    join=ar.ix(ar.MAY)
    for j in range(len(ar.COINS)):
        prices=bars(j); c,hi,lo=prices; anchor=np.r_[np.nan,c[:-1]]
        en=energy(prices)
        ph,pl=(np.r_[np.full(join,np.nan),ar.read(k,ar.LATER)[:,j]] for k in ("posthigh","postlow"))
        for k,h in enumerate(HORIZONS):
            var=variants(en,h)[NAMES.index(choice)]
            w=np.where(active[:,j]&(var>0),5*np.sqrt(var),np.nan)
            width[:,j,k]=w
            code[:,j,k]=first_touch(anchor,w,active[:,j],hi,lo,ph,pl,h)
    width.flush();code.flush()
    ar.savej(EVID/"sources.json",dict(parent=ar.digest(base.EVIDENCE/"sources.json"),
             method=choice,code=ar.digest(Path(__file__)),choice=ar.digest(EVID/"choice.json"),
             derived={k:ar.digest(WORK/(k+".npy")) for k in ("width","outcome")}))
    print("Rebuilt full native barrier and outcome tapes.",flush=True)


if __name__=="__main__":
    run()
