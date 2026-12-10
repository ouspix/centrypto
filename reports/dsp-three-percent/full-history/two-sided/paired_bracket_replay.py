"""Replay two independently funded brackets on the original strong-alert clocks."""
import argparse
import json

import numpy as np
import pandas as pd

from extract_windows import CACHE, CUTOFF, EVID, HERE, MIN, RUN, alert_list, days_for, digest
import prints
from bracket_path import prepare, price_ticket
from prints import Archive, scan

PIVOT = int(pd.Timestamp("2026-08-01",tz="UTC").timestamp()*1000)
TICKET = 100.
TP = .03
SL = .002
LATENCY = 2000


def before_boundary(arc, coin, start, end, boundary, *args, **kwargs):
    if start>=boundary:
        return "immature",None
    status,value=scan(arc,coin,start,min(end,boundary),*args,**kwargs)
    if status=="none" and end>boundary:
        return "immature",None
    return status,value


def leg(arc,coin,entry,side,slip_bp,boundary,*,tp=TP,sl=SL,hold_minutes=60):
    entry_ms,px,trade_id,index,_=entry
    adjusted=px*(1+side*slip_bp/10000)
    low,high=(adjusted*(1-sl),adjusted*(1+tp)) if side==1 else (adjusted*(1-tp),adjusted*(1+sl))
    result=dict(entry_ms=entry_ms,entry_print=px,entry_id=trade_id,entry_fill=adjusted,
                lower=low,upper=high,side=side,slip_bp=slip_bp)
    deadline=entry_ms+hold_minutes*MIN
    # Include equality when thresholds are within two floating-point steps of the trade price.
    low+=2*np.spacing(low)
    high-=2*np.spacing(high)
    state,hit=before_boundary(arc,coin,entry_ms,deadline,boundary,low,high,after_index=index)
    if state=="event":
        trigger,trigger_px,trigger_id,_,barrier=hit
        reason="tp" if barrier==side else "sl"
        result.update(trigger_print=trigger_px,trigger_id=trigger_id)
    elif state=="none":
        reason="timeout"
        trigger=deadline
    else:
        return dict(result,status=state+"_path")
    result.update(trigger_ms=trigger,reason=reason)
    due=trigger+LATENCY
    state,ex=before_boundary(arc,coin,due,due+MIN+1,boundary)
    if state!="event":
        return dict(result,status=state+"_exit")
    exit_ms,exit_px,exit_id,_,_=ex
    result.update(exit_ms=exit_ms,exit_print=exit_px,exit_id=exit_id)
    factor,count=arc.book.funding_factor(coin,entry_ms,exit_ms)
    if not np.isfinite(factor):
        return dict(result,status="unknown_funding")
    priced=price_ticket(px,exit_px,side,factor)
    suffix="" if slip_bp==2.5 else "_stress"
    for key in ("gross","fees","slippage","funding","net"):
        result[key]=priced[key+suffix]*TICKET/1000
    result["exit_fill"]=priced["exit_fill"+suffix]
    np.testing.assert_allclose(result["net"],result["gross"]+result["funding"]-result["fees"]-result["slippage"],atol=1e-10)
    return dict(result,status="priced",funding_events=count)


def one(arc,r,mode,slip_bp,*,tp=TP,sl=SL,hold_minutes=60):
    coin,origin=r.symbol,int(r.origin)
    bound=PIVOT if r.period=="early" else CUTOFF
    state,entry=before_boundary(arc,coin,origin+LATENCY,origin+MIN,bound)
    base=dict(origin=origin,symbol=coin,period=r.period,probability=r.probability,mode=mode,slip_bp=slip_bp)
    if state!="event":
        return [dict(base,side=s,status="cancelled" if state=="none" else state+"_entry",
                     net=0. if state=="none" else np.nan) for s in (1,-1)]
    return [base|leg(arc,coin,entry,s,slip_bp,bound,tp=tp,sl=sl,hold_minutes=hold_minutes) for s in (1,-1)]


def aggregate(legs):
    pairs=[]
    keys=["mode","slip_bp","origin","symbol","period"]
    for key,g in legs.groupby(keys,sort=False):
        assert sorted(g.side)==[-1,1]
        priced=g.status.eq("priced").all()
        cancelled=g.status.eq("cancelled").all()
        row=dict(zip(keys,key))|dict(status="priced" if priced else "cancelled" if cancelled else "unknown",
             long_status=g.loc[g.side==1,"status"].item(),short_status=g.loc[g.side==-1,"status"].item(),
             gross=np.nan,fees=np.nan,slippage=np.nan,funding=np.nan,net=np.nan,exit_pattern=None)
        if priced:
            for col in ("gross","fees","slippage","funding","net"):
                assert g[col].notna().all()
                row[col]=g[col].sum()
            row["exit_pattern"]="+".join(sorted(g.reason))
        elif cancelled:
            for col in ("gross","fees","slippage","funding","net"):
                row[col]=0.
        pairs.append(row)
    return pd.DataFrame(pairs)


def summarize(d):
    p=d[d.status=="priced"]
    win=int((p.net>0).sum())
    return dict(alerts=len(d),fully_priced=len(p),no_entry=int(d.status.eq("cancelled").sum()),
        unknown=int(d.status.eq("unknown").sum()),positive_pairs=win,win_pct=100*win/len(p) if len(p) else np.nan,
        both_stopped=int(p.exit_pattern.eq("sl+sl").sum()),any_target=int(p.exit_pattern.str.contains("tp").sum()),
        any_timeout=int(p.exit_pattern.str.contains("timeout").sum()),
        **{k: p[k].sum(min_count=1) for k in ("gross","fees","slippage","funding","net")},
        entry_notional_usdc=2*TICKET*len(p),net_pct_of_entry_notional=p.net.mean()/(2*TICKET)*100,
        mean_pair_usdc=p.net.mean(),median_pair_usdc=p.net.median())


def main(follow=False):
    EVID.mkdir(exist_ok=True)
    alerts=alert_list()
    days=days_for(alerts)
    prints.CACHE=CACHE
    book=prepare(int(alerts.origin.min())-60*MIN,int(alerts.origin.max())+63*MIN)
    arc=Archive(days,book,wait_for_extract=follow)
    output=[]
    for index,r in enumerate(alerts.itertuples(index=False),1):
        for mode in ("strict","archive_order"):
            arc.source_order=(mode=="archive_order")
            for slip in (2.5,5.):
                output.extend(one(arc,r,mode,slip))
        if index%150==0:
            print("Replayed",index,"of",len(alerts),flush=True)
    legs=pd.DataFrame(output)
    for k in ("entry_id","exit_id","trigger_id"):
        # IDs must not be cast to floats before serialization.
        legs[k]=pd.array([rec.get(k) for rec in output],dtype="Int64")
    pairs=aggregate(legs)
    rows=[];coins=[]
    for (mode,slip),g in pairs.groupby(["mode","slip_bp"]):
        for period,z in [("pooled",g),*g.groupby("period")]:
            rows.append(dict(mode=mode,slip_bp=slip,period=period)|summarize(z))
            for coin,part in z.groupby("symbol"):
                coins.append(dict(mode=mode,slip_bp=slip,period=period,symbol=coin)|summarize(part))
    scores=pd.DataFrame(rows)
    assert len(legs)==len(alerts)*8 and len(pairs)==len(alerts)*4
    paired=pairs.pivot(index=["slip_bp","origin","symbol"],columns="mode",values="net")
    strict=paired.strict.notna()
    np.testing.assert_allclose(paired.loc[strict,"strict"],paired.loc[strict,"archive_order"],atol=1e-12)
    scores.to_csv(EVID/"scorecard.csv",index=False)
    pd.DataFrame(coins).to_csv(EVID/"by-coin.csv",index=False)
    legs.groupby(["mode","slip_bp","period","status"]).size().to_csv(EVID/"leg-status.csv")
    pairs.groupby(["mode","slip_bp","period","exit_pattern"],dropna=False).size().to_csv(EVID/"exit-patterns.csv")
    for k,d in [("legs",legs),("pairs",pairs)]:
        d.to_parquet(RUN/(k+".parquet"),index=False)
    results={k:digest(RUN/(k+".parquet")) for k in ("legs","pairs")}
    (EVID/"sources.json").write_text(json.dumps(dict(protocol=digest(HERE/"PROTOCOL.md"),
        alerts_sha256=digest(RUN.parent/"alerts.parquet"),runtime_results=results,
        input_archives=arc.digests),indent=2)+"\n")
    print(scores.to_string(index=False),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--follow-extraction",action="store_true",help="Wait for each day's verified raw extract.")
    main(parser.parse_args().follow_extraction)
