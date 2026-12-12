"""Run frozen proposal policies, carrying execution uncertainty and shared fill prices."""
import argparse
from collections import defaultdict
import heapq
import json

import numpy as np
import pandas as pd

from experiment import ar,EVID,FOLDS,H,MIN,ROOT,RUN
from target_tools import digest,write_json
from panel import payoff
import strict_dense as st

DAY=1440*MIN
SLIPPAGE=(2.5,5.)
LATENCY=(2,10)
HURDLES=(0,5)
TRADE_KEY=["origin","coin","h","side"]
GROUP=["period","arm","seed","passes"]
SETTINGS=["period","schedule","arm","seed","passes","policy","hurdle","latency","slippage","reserve"]
SCENARIO=["period","schedule","latency","slippage","reserve"]

def spans(fold):
    first, blocks=FOLDS[fold]
    result={}
    for period, end in blocks:
        result[period]=(first,end)
        first=end
    return result

def fetch_prices(q,endpoints,fold):
    endpoints["coin"]=endpoints.symbol.map({s:i for i,s in enumerate(ar.COINS)})
    exits=q[TRADE_KEY].assign(terminal=q.origin+H[q.h]*MIN)
    minutes=endpoints.set_index(["offset","minute","coin"])[["status","time","low","high","source"]]
    e=minutes.loc[0].reindex(pd.MultiIndex.from_frame(exits[["terminal","coin"]])).reset_index(drop=True)
    lo=min(start for start,end in spans(fold).values())
    hi=max(end for start,end in spans(fold).values())
    book=st.paired.prepare(lo-60*MIN,hi-MIN)
    outputs={}
    for delay in LATENCY:
        a=minutes.loc[delay].reindex(pd.MultiIndex.from_frame(q[["origin","coin"]])).reset_index(drop=True)
        status=np.where(a.status.eq("empty"),"cancelled",
                 np.where(a.time.isna(),"unknown_entry",np.where(e.time.isna(),"unknown_exit","priced")))
        fund=np.array([book.funding_factor(ar.COINS[c],start,stop)[0] if s=="priced" else np.nan
                        for c,start,stop,s in zip(q.coin,a.time,e.time,status)])
        status=np.where((status=="priced") & ~np.isfinite(fund),"unknown_funding",status)
        offsets=q.side.to_numpy()
        raw_in=np.column_stack([a.low,a.low,a.high,a.high])
        raw_out=np.column_stack([e.low,e.high,e.low,e.high])
        known=status=="priced"
        for slip in SLIPPAGE:
            out=payoff(raw_in,raw_out,fund[:,None],4.5,slip)
            corners=np.stack([part[np.arange(len(q)),:,offsets]/100 for part in out],axis=-1)
            reshaped=np.nan_to_num(corners[:,:,0],nan=0.)
            results=[]
            for col in ("lower","upper"):
                j=reshaped.argmin(1) if col=="lower" else reshaped.argmax(1)
                result=corners[np.arange(len(q)),j].copy()
                result[~known]=np.nan
                results.append(result)
            outputs[delay,slip]=dict(status=status,entry=a.time.to_numpy(),exit=e.time.to_numpy(),
                    entry_status=a.status.to_numpy(),exit_status=e.status.to_numpy(),
                    entry_source=a.source.to_numpy(),exit_source=e.source.to_numpy(),factor=fund,
                    lower=results[0],upper=results[1])
    return outputs

def admission(q,p,end,rule):
    """Check chronological capital on the extreme admissible P&L paths."""
    traces=[]
    for bound in ("lower","upper"):
        cash=2500.
        active=set()
        queue=[]
        trace=[]
        dd=0.;peak=2500.;reserved=0.
        equity=cash
        for r in q.itertuples(index=False):
            i=r.ticket
            while queue and queue[0][0]<=r.origin:
                when,c,y=heapq.heappop(queue)
                active.remove(c);cash+=100.045+y;equity+=y
                peak=max(peak,equity)
                dd=max(dd,(peak-equity)/peak*100)
            if r.coin in active or cash<100.045:
                trace.append(("blocked",False))
                continue
            status=p["status"][i]
            trace.append((status,True))
            if status=="cancelled":
                continue
            fill=p["exit"][i]
            if status=="priced":
                close=int(fill)
                assert p["entry"][i]<close<end
            elif np.isfinite(p["entry"][i]) and np.isfinite(fill):
                close=int(fill)
            else:
                close=end if rule=="period_end" else min(end,r.origin+(H[r.h]+1)*MIN)
            y=p[bound][i,0] if status=="priced" else 0.
            heapq.heappush(queue,(close,r.coin,y))
            active.add(r.coin);cash-=100.045
            reserved=max(reserved,100.045*len(active))
        for _,_,y in sorted(queue):
            equity+=y;peak=max(peak,equity);dd=max(dd,(peak-equity)/peak*100)
        traces.append((trace,dd,reserved,equity))
    assert traces[0][0]==traces[1][0], "Admission depends on tied execution price"
    status=np.array([v[0] for v in traces[0][0]],dtype=object)
    return status, traces[0][1:], traces[1][1:]

def clock_subset(g,schedule):
    if schedule=="original":return g[g.original]
    if schedule=="original-common":return g[g.original & g.common_block]
    return g[g.common_block & g.offset.eq(int(schedule))]

def score_group(q,prices,meta,end,stats,ledger):
    status,lo,hi=admission(q,prices,end,meta["reserve"])
    ids=q.ticket.to_numpy()
    priced=status=="priced"
    missing=np.isin(status,["unknown_entry","unknown_exit","unknown_funding"])
    complete=not missing.any()
    left=prices["lower"][ids[priced]].sum(0)
    right=prices["upper"][ids[priced]].sum(0)
    assert np.isclose(2500+left[0],lo[2]) and np.isclose(2500+right[0],hi[2])
    stats.append(dict(**meta,proposed=len(q),priced=int(priced.sum()),blocked=int((status=="blocked").sum()),
                     cancelled=int((status=="cancelled").sum()),unknown=int(missing.sum()),
                     unknown_entry=int((status=="unknown_entry").sum()),unknown_exit=int((status=="unknown_exit").sum()),
                     unknown_funding=int((status=="unknown_funding").sum()),
                     active_days=int(q.loc[priced|missing,"origin"].floordiv(DAY).nunique()),
                     exposure=100*int(priced.sum()),turnover_entry_exit_face=200*int(priced.sum()),
                     turnover_low_corner=left[2]/.00045,turnover_high_corner=right[2]/.00045,
                     net_low=left[0],net_high=right[0],roi_low=left[0]/25 if complete else np.nan,
                     roi_high=right[0]/25 if complete else np.nan,gross_low=left[1],gross_high=right[1],
                     fees_at_low=left[2],fees_at_high=right[2],slip_at_low=left[3],slip_at_high=right[3],
                     funding_at_low=left[4],funding_at_high=right[4],known_drawdown_low_pct=lo[0],
                     known_drawdown_high_pct=hi[0],max_reserved=lo[1],
                     per_unknown_to_erase_low=-left[0]/missing.sum() if missing.any() else np.nan))
    if len(q)==0:return
    visible=q[TRADE_KEY+["score","trailing_vol","activity"]].copy()
    visible["status"]=status
    for name in ("entry","exit","entry_status","exit_status","entry_source","exit_source","factor"):
        visible[name]=prices[name][ids]
    for key in ("lower","upper"):
        visible[key]=np.where(priced,prices[key][ids,0],np.nan)
    ledger.append(visible.assign(**meta))

def run(fold,initial=False):
    ep=RUN/(fold+"-endpoints.parquet")
    p=RUN/(fold+"-proposals.parquet")
    receipt=json.loads(ep.with_suffix(".json").read_bytes())
    assert digest(ep)==receipt["output"] and digest(p)==receipt["proposals"]
    tape=pd.read_parquet(ep)
    if not initial:
        for label in ("amendments","sensitivity-amendments","block-amendments"):
            addon=RUN/"primary-recovery"/f"{fold}-{label}.parquet"
            if not addon.exists():continue
            meta=json.loads(addon.with_suffix(".json").read_bytes())
            assert digest(addon)==meta["sha256"] and digest(ep)==meta["base"]
            changes=pd.read_parquet(addon).set_index(["minute","symbol","offset"])
            locked=tape.set_index(["minute","symbol","offset"])
            use=locked.status.isin(["missing","conflict"]) & locked.index.isin(changes.index)
            if use.any():
                locked.loc[use,changes.columns]=changes.reindex(locked[use].index).to_numpy()
            tape=locked.reset_index()
    pins=pd.read_parquet(p)
    longs=pins[pins.long_match].copy()
    longs["h"]=len(H)-1
    longs["side"]=0
    universe=pd.concat([pins[TRADE_KEY],longs[TRADE_KEY]],ignore_index=True).drop_duplicates().reset_index(drop=True)
    universe["ticket"]=universe.index
    prices=fetch_prices(universe,tape,fold)
    raw=pins.merge(universe,on=TRADE_KEY,validate="many_to_one")
    match=longs.merge(universe,on=TRADE_KEY,validate="many_to_one")
    ledger=[];stats=[];thin=[]
    fit_table=[(a,s,k) for a in ("J0","J1","P0") for s in (17,29,43) for k in (1,2)]+[("ridge",0,0)]
    groups=dict(tuple(raw.groupby(GROUP)))
    controls=dict(tuple(match.groupby(GROUP)))
    for period,(_,end) in spans(fold).items():
        for arm,seed,passes in fit_table:
            key=(period,arm,seed,passes)
            group=groups.get(key,raw.iloc[:0]).sort_values("origin")
            control=controls.get(key,match.iloc[:0]).sort_values("origin")
            for schedule in ("original","original-common",*[str(i) for i in range(10)]):
                base=clock_subset(group,schedule)
                long=clock_subset(control,schedule)
                for hurdle in HURDLES:
                    main=base[base.score>hurdle]
                    paired=long[long.score>hurdle]
                    keyval=dict(fold=fold,period=period,schedule=schedule,arm=arm,seed=seed,passes=passes,
                                hurdle=hurdle)
                    for (delay,slip),values in prices.items():
                        for rule in ("period_end","window"):
                            meta=keyval|dict(latency=delay,slippage=slip,reserve=rule)
                            score_group(main,values,meta|dict(policy="network"),end,stats,ledger)
                            if schedule=="original" and delay==2 and slip==5 and arm in ("J0","J1"):
                                score_group(paired,values,meta|dict(policy="matched_long"),end,stats,ledger)
                if schedule!="original" or arm not in ("J0","J1"):
                    continue
                count=int(base.score.gt(5).sum())
                if not count:
                    for k in range(64):
                        thin.append(dict(fold=fold,period=period,arm=arm,seed=seed,passes=passes,draw=k,
                                         matched_n=0,priced=0,unknown=0,net_low=0.,net_high=0.))
                    continue
                values=prices[2,5.]
                rng=np.random.default_rng(92173+seed+100*passes)
                for i in range(64):
                    keep=np.sort(rng.choice(len(base),count,replace=False))
                    g=base.iloc[keep]
                    s,lo,hi=admission(g,values,end,"period_end")
                    thin.append(dict(fold=fold,period=period,arm=arm,seed=seed,passes=passes,draw=i,
                                     matched_n=count,priced=int((s=="priced").sum()),
                                     unknown=int(sum(v.startswith("unknown") for v in s)),
                                     net_low=lo[2]-2500,net_high=hi[2]-2500))
        print(fold,period,"account replay complete",flush=True)
    accounts=pd.DataFrame(stats)
    assert (accounts.proposed==accounts.priced+accounts.cancelled+accounts.blocked+accounts.unknown).all()
    np.testing.assert_allclose(accounts.net_low,accounts.gross_low-accounts.fees_at_low-accounts.slip_at_low+
                               accounts.funding_at_low,atol=1e-8)
    np.testing.assert_allclose(accounts.net_high,accounts.gross_high-accounts.fees_at_high-accounts.slip_at_high+
                               accounts.funding_at_high,atol=1e-8)
    suffix="-unamended" if initial else ""
    (RUN if initial else EVID).mkdir(exist_ok=True)
    accounts.to_csv((RUN if initial else EVID)/f"{fold}-accounts{suffix}.csv",index=False)
    led=pd.concat(ledger,ignore_index=True)
    led["date"]=led.origin//DAY
    led.to_parquet(RUN/f"{fold}-account-ledger{suffix}.parquet",index=False)
    pd.DataFrame(thin).to_csv((RUN if initial else EVID)/f"{fold}-thinning{suffix}.csv",index=False)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("fold",choices=FOLDS)
    cli.add_argument("--initial",action="store_true")
    args=cli.parse_args()
    run(args.fold,args.initial)
