"""Run fixed long/short trades and compute realized net USDC."""
import argparse
import numpy as np
import pandas as pd
from scipy.optimize import brentq

from inputs import OUT, FIVE, MIN, HOUR, CUTOFF, FUNDING, minutes

NOTIONAL=1000.0
BASE_FEE_BP=4.5
PRIMARY_SLIP=2.5
SLIPS=(0,1,PRIMARY_SLIP,5,10)
DAY=24*HOUR


def attach_candle(f,d):
    open_=d.set_index(["timestamp","instrument_id"]).open
    volume=d.set_index(["timestamp","instrument_id"]).volume
    f=f.copy()
    for leg,off in (("entry",MIN),("exit",FIVE)):
        t=f.origin+off
        idx=pd.MultiIndex.from_arrays([t,f.instrument_id])
        x=open_.reindex(idx).to_numpy()
        v=volume.reindex(idx).to_numpy()
        valid=np.isfinite(x)&(x>0)&np.isfinite(v)&(v>0)
        f[f"{leg}_px"]=np.where(valid,x,np.nan)
        f[f"{leg}_ms"]=np.where(valid,t,np.nan)
        f[f"{leg}_status"]=np.where(valid,"native_minute_open","no_native_minute_open")
    return f


def attach_prints(f):
    tape=pd.concat([pd.read_parquet(OUT/f"tick-prices-{e}.parquet") for e in ("early","late")],ignore_index=True)
    tape=tape.set_index(["minute","instrument_id"],verify_integrity=True)
    f=f.copy()
    for leg,k,off in (("entry","after2s",0),("exit","open",FIVE)):
        t=f.origin+off
        got=tape.reindex(pd.MultiIndex.from_arrays([t,f.instrument_id]))
        for field in ("px","ms","status","trade_id","source","sha256","proof"):
            f[f"{leg}_{field}"]=got[f"{k}_{field}"].to_numpy()
    return f


def funding(f,d):
    # Match the native event timestamp, which can be a few milliseconds past the top of the hour.
    dates=pd.read_parquet(FUNDING,columns=["instrument_id","timestamp","rate"])
    low=f.origin.min()//HOUR*HOUR
    high=(f.origin.max()+FIVE+MIN)//HOUR*HOUR
    dates=dates[dates.timestamp.between(low,high+MIN-1)].copy()
    dates["hour"]=dates.timestamp//HOUR*HOUR
    assert dates.timestamp.mod(HOUR).lt(MIN).all()
    dates=dates.set_index(["instrument_id","hour"],verify_integrity=True)
    marks = d[d.close.gt(0)&d.volume.gt(0)].set_index(["instrument_id","timestamp"]).close
    factor=np.zeros(len(f))
    cnt=np.zeros(len(f),int)
    missing=np.zeros(len(f),bool)
    proxy_lag=np.zeros(len(f),dtype=np.int8)
    for i in (0,1):
        hour=f.origin//HOUR*HOUR+i*HOUR
        raw=dates.reindex(pd.MultiIndex.from_arrays([f.instrument_id,hour]))
        ts=raw.timestamp.to_numpy()
        rate=raw.rate.to_numpy()
        holds=(f.entry_ms.to_numpy()<ts)&(f.exit_ms.to_numpy()>ts)
        maybe=(f.entry_ms.to_numpy()<hour+MIN)&(f.exit_ms.to_numpy()>=hour)
        missing |= maybe & (~np.isfinite(ts)|~np.isfinite(rate))
        cnt+=holds
        price=np.full(len(f),np.nan)
        for t in range(1,11):
            idx=np.flatnonzero(holds&~np.isfinite(price))
            if not len(idx):
                break
            key=pd.MultiIndex.from_arrays([f.instrument_id.iloc[idx],hour.iloc[idx]-t*MIN])
            price[idx]=marks.reindex(key).to_numpy()
            selected=idx[np.isfinite(price[idx])]
            proxy_lag[selected]=t
        missing |= holds & ~np.isfinite(price)
        factor += np.where(holds,rate*price,0)
    return f.assign(funding_events=cnt,funding_rate_times_proxy=np.where(missing,np.nan,factor),
                    funding_proxy_minutes=proxy_lag)


def cash(entry,exit,side,funding_value,fee_bp,slip_bp):
    sl=slip_bp/10000
    fee=fee_bp/10000
    filled_in=entry*(1+side*sl)
    filled_out=exit*(1-side*sl)
    qty=NOTIONAL/filled_in
    gross=side*qty*(exit-entry)
    slip=qty*sl*(entry+exit)
    fees=fee*qty*(filled_in+filled_out)
    fund=-side*qty*funding_value
    return dict(gross=gross,slippage=slip,fees=fees,funding=fund,net=gross-slip-fees+fund,
                turnover=qty*(filled_in+filled_out),entry_fill=filled_in,exit_fill=filled_out,quantity=qty)


def build(tag,d,f):
    f=attach_prints(f) if tag=="tick" else attach_candle(f,d)
    f=funding(f,d)
    before=f.entry_ms.gt(f.origin+1000)&f.entry_ms.lt(f.origin+FIVE)
    after=f.exit_ms.ge(f.origin+FIVE)&f.exit_ms.lt(f.origin+FIVE+MIN)&f.exit_ms.lt(CUTOFF)
    hasent=f.entry_px.gt(0)
    hasexit=f.exit_px.gt(0)
    assert (before|~hasent).all() and (after|~hasexit).all()
    invested=hasent&hasexit
    f["status"]=np.select([invested & f.funding_rate_times_proxy.notna(),invested,
                 f.entry_status.eq("verified_no_trade"),~hasent],
                ["priced","funding_unknown","verified_no_entry_print","entry_unknown"],default="exit_unknown")
    r=f[f.status.eq("priced")]
    result=cash(r.entry_px,r.exit_px,r.side,r.funding_rate_times_proxy,BASE_FEE_BP,PRIMARY_SLIP)
    for field,v in result.items():
        f[field]=np.nan
        f.loc[r.index,field]=v
    return f


def fixed_subsets(g):
    yield "all",g
    yield "stronger_half",g[g.stronger]
    yield "other_alerts",g[~g.stronger]


def block_interval(g,days):
    values=g.assign(day=g.origin//DAY).groupby("day").net.agg(["sum","count"])
    a=values.reindex(days,fill_value=0).to_numpy()
    rng=np.random.default_rng(20261208)
    size=len(days)
    starts=rng.integers(size,size=(4000,int(np.ceil(size/7))))
    idx=((starts[:,:,None]+np.arange(7))%size).reshape(4000,-1)[:,:size]
    s,n=a[idx].sum(axis=1).T
    return np.quantile(s[n>0]/n[n>0],[.025,.975]) if (n>0).any() else (np.nan,np.nan)


def summary(tag,f):
    rows=[]
    stress=[]
    for panel,g in f.groupby("panel",sort=True):
        for stage,part in (("all",g),*g.groupby("stage")):
            days=np.arange(part.origin.min()//DAY,part.origin.max()//DAY+1)
            for name,a in fixed_subsets(part):
                priced=a[a.status.eq("priced")]
                total=priced[["gross","fees","slippage","funding","net","turnover"]].sum()
                args=tuple(priced[k].to_numpy() for k in ("entry_px","exit_px","side","funding_rate_times_proxy"))
                n=len(priced)
                n_unknown=int(a.status.isin(["funding_unknown","entry_unknown","exit_unknown"]).sum())
                lo,hi=block_interval(priced,days)
                gross0=cash(*args,0,0)["net"].sum()
                no_slip=cash(*args,BASE_FEE_BP,0)["net"].sum()
                be_fee=10000*gross0/cash(*args,0,0)["turnover"].sum() if n else np.nan
                be_slip=(brentq(lambda p: cash(*args,BASE_FEE_BP,p)["net"].sum(),0,2000)
                    if n and no_slip>0 else np.nan)
                event=pd.concat([priced[["entry_ms"]].rename(columns={"entry_ms":"t"}).assign(delta=1),
                                 priced[["exit_ms"]].rename(columns={"exit_ms":"t"}).assign(delta=-1)])
                peak=int(event.sort_values(["t","delta"]).delta.cumsum().max()) if n else 0
                rows.append(dict(execution=tag,panel=panel,stage=stage,policy=name,
                    alerts=len(a),valued=n,entry_unknown=int(a.status.eq("entry_unknown").sum()),
                    exit_unknown=int(a.status.eq("exit_unknown").sum()),funding_unknown=int(a.status.eq("funding_unknown").sum()),
                    verified_no_entry_print=int(a.status.eq("verified_no_entry_print").sum()),
                    long=int(priced.side.eq(1).sum()),short=int(priced.side.eq(-1).sum()),
                    trades_with_funding=int(priced.funding_events.gt(0).sum()),**total.to_dict(),
                    gross_with_funding_at_zero_cost=gross0,fee_only_net=no_slip,
                    avg_net=total.net/n if n else np.nan,avg_net_ci_lo=lo,avg_net_ci_hi=hi,
                    positive_trades=int(priced.net.gt(0).sum()),net_bps_per_entry=total.net*10000/(n*NOTIONAL) if n else np.nan,
                    peak_concurrent_priced=peak,fee_per_side_break_even_bp=be_fee,slip_per_side_break_even_bp=be_slip,
                    avg_unknown_needed_to_break_even=(-total.net/n_unknown if n_unknown else np.nan)))
                for slip in SLIPS:
                    value=cash(*args,BASE_FEE_BP,slip)
                    stress.append(dict(execution=tag,panel=panel,stage=stage,policy=name,slip_bp_per_side=slip,
                                       valued=n,**{k:v.sum() for k,v in value.items() if k in ("gross","funding","fees","slippage","net")}))
    return pd.DataFrame(rows),pd.DataFrame(stress)


def main(tag):
    f=pd.read_parquet(OUT/"alerts.parquet")
    d=minutes(f.origin.min()-10*MIN,f.origin.max()+FIVE+MIN)
    f=build(tag,d,f)
    f.to_parquet(OUT/f"trades-{tag}.parquet",index=False)
    s,c=summary(tag,f)
    s.to_csv(OUT/f"summary-{tag}.csv",index=False)
    c.to_csv(OUT/f"slippage-{tag}.csv",index=False)
    print(s.query("stage=='all'")[["execution","panel","policy","alerts","valued","gross","fees","slippage","funding","net"]].to_string(index=False),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("execution",choices=["candle","tick"])
    main(p.parse_args().execution)
