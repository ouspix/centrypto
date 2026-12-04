"""Replay the frozen outcomes using Binance as a same-path counterfactual."""
import json
import sys
import zipfile
from pathlib import Path
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-program-closeout"))
from overlap import tape,evaluate,panel,verify_direction
from common import RT,MIN,DAY,sha,pq,dump,blocks
from fetch import MAP,BASE

OHLC=("open","high","low","close")
TOKENS=["t","o","h","l","c","v","end","quote","n","buy","buy_quote","ignore"]
MAY=int(pd.Timestamp("2026-05-01",tz="UTC").value//10**6)
DEC=int(pd.Timestamp("2026-12-01",tz="UTC").value//10**6)
APRIL=int(pd.Timestamp("2026-04-01",tz="UTC").value//10**6)
CLASS_NAMES=("upper","lower","neither","ambiguous")

def source(include_volume=False):
    closeout=RT/"program-closeout"
    fingerprint=json.loads((HERE.parent/"dsp-program-closeout/ARTIFACTS.json").read_text())
    path=closeout/"candles.parquet"
    expected=fingerprint["members"][str(path.relative_to(HERE.parents[1]))]["sha256"]
    if sha(path)!=expected:
        raise ValueError("previous Binance core source changed")
    cols=["symbol","t","o","h","l","c"] + (["v"] if include_volume else [])
    x=pd.read_parquet(path,columns=cols,
                      filters=[("t",">=",APRIL),("t","<",DEC)])
    frames=[x]
    meta=json.loads((BASE/"extra-sources.json").read_text())
    provenance=[]
    for r in meta:
        if r["status"]!="verified":
            continue
        file=BASE/"raw"/r["source"].rsplit("/",1)[1]
        if sha(file)!=r["sha256"]:raise ValueError("mismatched extra archive")
        with zipfile.ZipFile(file) as z:
            if len(z.namelist())!=1: raise ValueError("unexpected archive members")
            with z.open(z.namelist()[0]) as blob:
                f=pd.read_csv(blob,header=None,names=TOKENS)
        f=f.loc[pd.to_numeric(f.t,errors="coerce").notna()].apply(pd.to_numeric)
        if not (f.t%MIN==0).all() or not (f.end == f.t+MIN-1).all():
            raise ValueError("unexpected minute clock")
        begin=pd.Timestamp(r["period"]+"-01",tz="UTC")
        if not f.t.between(begin.value//10**6,(begin+pd.offsets.MonthBegin()).value//10**6-1).all():
            raise ValueError("archive month mismatch")
        if not np.isfinite(f[["o","h","l","c"]]).all().all() or (f[["o","h","l","c"]]<=0).any().any():
            raise ValueError("invalid Binance price")
        if not ((f.h>=f[["o","c","l"]].max(axis=1))&(f.l<=f[["o","c","h"]].min(axis=1))).all():
            raise ValueError("invalid Binance OHLC")
        f["symbol"]=r["symbol"]
        if include_volume and (not np.isfinite(f.v).all() or (f.v<0).any()):
            raise ValueError("invalid Binance volume")
        frames.append(f[cols])
        provenance.append(dict(file=file.name,rows=len(f),first_ms=int(f.t.min()),last_ms=int(f.t.max()),**r))
    z=pd.concat(frames,ignore_index=True)
    if z.duplicated(["symbol","t"]).any():raise ValueError("duplicate verified donor")
    pd.DataFrame(provenance).to_csv(BASE/"donor-files.csv",index=False)
    return z

def donor_matrix(t0,shape,roster):
    d=source()
    m={k:np.full(shape,np.nan) for k in OHLC}
    symbols=[MAP[x.rsplit(":",1)[1]] for x in roster]
    cat=pd.Categorical(d.symbol,categories=symbols)
    ii=((d.t.to_numpy()-t0)//MIN,cat.codes)
    use=(ii[0]>=0)&(ii[0]<shape[0])&(ii[1]>=0)
    ix=tuple(z[use] for z in ii)
    for k in m:m[k][ix]=d.loc[use,k[0]]
    return m

def project(t0,native,donor,first=MAY,stop=DEC):
    rows=np.arange(native["close"].shape[0])
    times=t0+rows*MIN
    observed=native["available_at"]>0
    synchronous=observed&np.isfinite(donor["close"])
    # An anchor must have closed and arrived by the inferred bar's close.
    i,j=np.where(synchronous)
    released=np.maximum(i+1, (native["available_at"][i,j]-t0-1)//MIN)
    in_range=released<len(rows)
    candidates=np.full(observed.shape,-1,dtype=np.int64)
    np.maximum.at(candidates,(released[in_range],j[in_range]),i[in_range])
    last=np.maximum.accumulate(candidates,axis=0)
    has_anchor=last>=0
    idx=(last.clip(0),np.arange(observed.shape[1]))
    ratio=np.full(observed.shape,np.nan)
    with np.errstate(divide="ignore",invalid="ignore"):
        ratio[has_anchor]=(native["close"][idx]/donor["close"][idx])[has_anchor]
    can=~observed&np.isfinite(donor["open"])&has_anchor&(times[:,None]>=first)&(times[:,None]<stop)
    assert (last[can]<np.broadcast_to(rows[:,None],last.shape)[can]).all()
    result={k:v.copy() for k,v in native.items()}
    for k in OHLC:
        result[k][can]=ratio[can]*donor[k][can]
    result["available_at"][can]=np.broadcast_to(times[:,None]+MIN,can.shape)[can]
    return result,can,last

def consistent(native,filled,assigned,agg):
    n=len(assigned)//5
    k=assigned.reshape(n,5,-1)
    g=k.any(axis=1)&agg["official"]
    partial=(filled["available_at"].reshape(n,5,-1)>0)
    prices={name:arr.reshape(n,5,-1) for name,arr in filled.items() if name in OHLC}
    high=np.max(np.where(partial,prices["high"],-np.inf),axis=1)
    low=np.min(np.where(partial,prices["low"],np.inf),axis=1)
    def eq(s,t):return np.isclose(s,t,rtol=1e-10,atol=1e-12)
    out=(high>agg["high"])&~eq(high,agg["high"]) | (low<agg["low"])&~eq(low,agg["low"])
    out|=partial[:,0]&~eq(prices["open"][:,0],agg["open"])
    out|=partial[:,-1]&~eq(prices["close"][:,-1],agg["close"])
    out|=partial.all(axis=1)&(~eq(high,agg["high"])|~eq(low,agg["low"]))
    rejected=g&out
    reject=k&rejected[:,None,:]
    accepted={name:np.where(reject.reshape(assigned.shape),native[name],v) for name,v in filled.items()}
    return accepted,reject.reshape(assigned.shape),int(g.sum()),int(rejected.sum())

def loss_summary(data,kind,arm_p):
    margins=[("conditional",data.label.isin(("upper","lower"))),("four_class",data.label.isin(CLASS_NAMES))]
    rows=[];daily_rows=[]
    for metric,use in margins:
        for population,sub in [("combined",use),("observed",use&~data.inferred),("inferred",use&data.inferred)]:
            f=data.loc[sub]
            if f.empty:continue
            y=f.label.eq("upper").to_numpy()
            errors={}
            for arm in arm_p:
                p=f[arm].to_numpy()
                if metric=="conditional":
                    err=(p-y)**2
                else:
                    h=f.hit.to_numpy()
                    q=np.column_stack([h*p,h*(1-p),f.neither_p,f.ambiguous_p])
                    truth=np.column_stack([f.label.eq(label) for label in CLASS_NAMES])
                    err=((q-truth)**2).sum(axis=1)
                errors[arm]=err
            g=pd.DataFrame(errors).groupby(f.origin.to_numpy()//DAY).mean()
            gain=g.prior-g.adjusted
            rows.append(dict(scenario=kind,metric=metric,population=population,n=len(f),days=len(g),
                **{f"loss_{name}":g[name].mean() for name in arm_p},gain=gain.mean()))
            daily_rows.extend(dict(scenario=kind,metric=metric,population=population,day=int(d),gain=v) for d,v in gain.items())
    return rows,daily_rows

def mismatch(t0,p,f,native,donor):
    observed=native["available_at"]>0
    observed_d=np.isfinite(donor["close"])
    dates=t0+np.arange(observed.shape[0])*MIN
    both=observed&observed_d&(dates[:,None]>=MAY)&(dates[:,None]<DEC)
    do={k:donor[k] for k in OHLC}
    do["available_at"]=np.where(observed_d,dates[:,None]+MIN,0)
    take=f.loc[f.outcome.isin(["upper","lower"])].copy()
    y=evaluate(take,do,t0)
    s=np.isin(y,["upper","lower"])
    take["proxy_resolved"]=s
    take["same_binance_side"]=s&(y==take.outcome.to_numpy())
    rows=[]
    for i,coin in enumerate(p["coins"]):
        use=both[1:,i]&both[:-1,i]
        with np.errstate(invalid="ignore"):
            v=np.log(native["close"][1:,i]/native["close"][:-1,i])-np.log(donor["close"][1:,i]/donor["close"][:-1,i])
        z=10000*abs(v[use])
        f=take.loc[take.coin==coin]
        n=int(f.proxy_resolved.sum())
        same=int(f.same_binance_side.sum())
        rows.append(dict(coin=coin,symbol=MAP[coin.rsplit(":",1)[1]],paired_minute_returns=int(use.sum()),
                       median_abs_difference_bp=float(np.median(z)) if len(z) else None,
                       p95_abs_difference_bp=float(np.quantile(z,.95)) if len(z) else None,
                       matched_resolved_sides=n,different_side=n-same,side_disagreement=(n-same)/n if n else None))
    return pd.DataFrame(rows)

def run():
    p=panel()
    frozen_tape=verify_direction()
    f=pd.read_parquet(frozen_tape)
    f=f.loc[~f.outcome.isin(["immature","ineligible"])].reset_index(drop=True)
    f["asset"]=pd.Categorical(f.coin,categories=p["coins"]).codes
    t0,x,a=tape(p)
    d=donor_matrix(t0,x["open"].shape,p["coins"])
    f2,filled,age=project(t0,x,d)
    f3,rejected,official_tot,official_reject=consistent(x,f2,filled,a)
    observed=f.outcome.isin(CLASS_NAMES)
    reports=[];dailies=[];by_contract=[];rows=[]
    for name,obj in [("original",x),("requested_parity",f2),("only_aggregate_consistent",f3)]:
        label=evaluate(f,obj,t0) if name!="original" else f.outcome.astype(str).to_numpy()
        if not np.array_equal(label[observed],f.outcome[observed].to_numpy()):
            raise ValueError("resolved original label changed")
        out=f.assign(label=label,inferred=~observed & np.isin(label,CLASS_NAMES))
        f[name]=pd.Categorical(label)
        r,day=loss_summary(out,name,["neutral","prior","adjusted"])
        reports.extend(r);dailies.extend(day)
        for key,g in out.groupby("coin",observed=True):
            for k in ("upper","lower","neither","ambiguous","missing_entry","gap"):
                by_contract.append(dict(scenario=name,coin=key,label=k,counts=int(g.label.eq(k).sum()),
                            proxy_resolved=int((g.inferred&g.label.eq(k)).sum())))
        summary=dict(scenario=name,scheduled_mature=len(f),observed_original=int(observed.sum()),new_inferred=int(out.inferred.sum()),
                     unknown=int((~np.isin(label,CLASS_NAMES)).sum()))
        rows.append(summary)
    for name,rr in [("scores",reports),("daily-gains",dailies),("by-contract",by_contract),("coverage",rows)]:
        pd.DataFrame(rr).to_csv(BASE/(name+".csv"),index=False)
    mismatch(t0,p,f,x,d).to_csv(BASE/"observed-venue-disagreements.csv",index=False)
    use=np.argwhere(filled)
    available_minutes=[]
    for j,key in enumerate(p["coins"]):
        i=use[use[:,1]==j,0]
        available_minutes.append(dict(coin=key,donor_symbol=MAP[key.rsplit(":",1)[1]],inferred_minutes=len(i),
                    minutes_rejected_against_aggregate=int(rejected[:,j].sum()),
                    max_anchor_age_minutes=int(np.max(i-age[i,j])) if len(i) else None))
    pd.DataFrame(available_minutes).to_csv(BASE/"proxy-minute-coverage.csv",index=False)
    i,j=use.T
    z=pd.DataFrame(dict(coin=np.asarray(p["coins"])[j],minute=t0+i*MIN,
         anchor_minute=t0+age[i,j]*MIN,anchor_available_at=x["available_at"][age[i,j],j],
         rejected_by_official_aggregate=rejected[i,j],
         assumption="Binance same-underlying relative OHLC",**{k:f2[k][i,j] for k in OHLC}))
    pq(z,BASE/"proxy-minutes.parquet")
    pq(f[["origin","coin","fold","outcome","prior","adjusted","hit","neither_p","ambiguous_p",
         "original","requested_parity","only_aggregate_consistent"]],BASE/"outcome-comparison.parquet")
    audit=dict(aggregate_buckets_checked=official_tot,aggregate_buckets_conflicting=official_reject,
               forecastable_mature=len(f),inferred_minutes=int(filled.sum()),
               source_assumptions="same percentage OHLC path, observed last synchronized close as price anchor",
               original_forecasts_sha256=sha(frozen_tape))
    dump(BASE/"method-receipt.json",audit)
    tr=int(pd.Timestamp("2026-08-23 08:15:00Z").value//10**6)
    coin=p["coins"].index("hyperliquid:mainnet:perp:TRUMP")
    ix=(tr-t0)//MIN+4
    if filled[ix,coin]:
        econ=HERE.parent/"dsp-offline-2026-12-02"/"economics"
        missing=pd.read_csv(econ/"unresolved.csv")
        assert missing.origin.eq(tr).all() and missing.unknown_exit.all() and ~missing.unknown_entry.any()
        assert missing.coin.eq(p["coins"][coin]).all() and missing.side.eq(-1).all()
        entry=float(missing.entry.unique().item())
        exit_close=f2["close"][ix,coin]
        risk=pd.read_csv(econ/"risk-comparison.csv")
        key=["version","period","normalization","arm"]
        cash=missing.merge(risk[key+["net_usd","unknown_exits"]],on=key,validate="one_to_one",suffixes=("","_risk"))
        assert len(cash)==len(missing) and cash.unknown_exits.eq(1).all()
        quantity=cash.notional / cash.entry
        cash["proxy_mark3"]=f2["close"][ix-1,coin] if filled[ix-1,coin] else np.nan
        cash["proxy_exit"]=exit_close
        cash["proxy_exit_cash_before_costs"]=cash.side * quantity * (exit_close-entry)
        cash["proxy_exit_cost"]=.0007 * quantity * exit_close
        cash["inferred_position_net"]=cash.proxy_exit_cash_before_costs + cash.entry_cash - cash.proxy_exit_cost
        cash["inferred_total_net"]=cash.net_usd+cash.inferred_position_net
        cash[key+["notional","entry","proxy_mark3","proxy_exit","entry_cash","proxy_exit_cost","net_usd",
                  "inferred_position_net","inferred_total_net"]].to_csv(BASE/"trump-execution-cash.csv",index=False)
        row=cash.query("version == 'v2' and arm == 'candidate'").iloc[0]
        dump(BASE/"trump-scenario.json",dict(origin_utc="2026-08-23T08:15:00Z",planned_exit_utc="2026-08-23T08:20:00Z",
              actual_entry=entry,proxy_exit=exit_close,anchor_minute=int(t0+age[ix,coin]*MIN),
              net_cash_usdc=row.inferred_position_net,earlier_v2_candidate_priced_net=row.net_usd,
              v2_candidate_including_scenario_net=row.inferred_total_net,coin="TRUMP",
              assumption="unobserved exit valued from cross-venue price proxy, no recorded fill"))
    print(pd.DataFrame(rows).to_string(index=False),flush=True)

if __name__=="__main__":
    run()
