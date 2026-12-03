"""Fixed out-of-development economic test of one-hour risk predictions on legacy intentions."""
import sys
import duckdb
import numpy as np
import pandas as pd
from common import OUT,OLD,HERE,BASE,RT,MIN,checked_patch,months,attempt,dump,pq
sys.path.insert(0,str(HERE.parent/"dsp-measurement-2026-12-02"/"economics"))
from sources import history
from curves import paths,max_drawdown
sys.path.insert(0,str(OLD/"economics"))
from reprice import patch_rows

ARMS=["tree","rolling_vol","incumbent","constant","cash"]
SCENARIOS=[("base",1,.0007,100),("cost_28bp",1,.0014,100),("entry_delay_2m",2,.0007,100),
           ("participation_0_5pct",1,.0007,200)]

def priced(f,n,charge):
    t=f.copy()
    t["notional"]=n
    t["position"]=t.notional>0
    t["entered"]=t.position&t.entry.notna()
    t["scored"]=t.entered&t.exit.notna()
    t["unknown_entry"]=t.position&~t.entered
    t["unknown_exit"]=t.entered&~t.scored
    t["quantity"]=(t.notional/t.entry).where(t.entered)
    t["gross"]=(t.side*t.quantity*(t.exit-t.entry)).where(t.scored)
    t["turnover"]=(t.quantity*(t.entry+t.exit)).where(t.scored)
    t["fee"]=.00045*t.turnover
    t["slip"]=(charge-.00045)*t.turnover
    t["net"]=t.gross-t.fee-t.slip
    t["entry_cash"]=-charge*t.notional.where(t.entered)
    t["exit_cash"]=(t.gross-charge*t.quantity*t.exit).where(t.scored)
    return t

def valuation(t,delay):
    # The canonical fixed-position mark logic places minutes +2/+3/+4 and the
    # final exit. For delayed entry use an explicit clock for the same economics.
    f=t.copy()
    if delay==2:
        # Advancing the origin in the ledger moves entry to +2. Keep the actual
        # first mark at that entry's own minute close and exit at original +5.
        return delayed_path(f)
    return paths(f)

def delayed_path(f):
    close3=f.mark2;close4=f.mark3
    resolved=f.scored;qty=f.quantity
    n=len(f)
    parts=[]
    def add(offset,component,known_mark,scored_mark,unknown_new=False,price=None):
        d=pd.DataFrame(dict(time=f.origin+offset*MIN))
        d["complete_cash_delta"]=component.where(resolved,0.).fillna(0.)
        d["known_cash_delta"]=component.fillna(0.)
        d["unresolved_new"]=(f.unknown_entry if offset==2 else f.unknown_exit if offset==5 else False)
        d["unrealized"]=scored_mark.fillna(0.)
        d["known_unrealized"]=known_mark.fillna(0.)
        d["missing_mark"]=(resolved & price.isna()) if price is not None else False
        d["known_position_missing_mark"]=(f.entered & price.isna()) if price is not None else False
        parts.append(d)
    zero=pd.Series(0.,index=f.index)
    add(2,f.entry_cash,zero,zero)
    for k,m in [(3,close3),(4,close4)]:
        pnl=f.side*qty*(m-f.entry)
        add(k,zero,pnl,pnl.where(resolved),price=m)
    add(5,f.exit_cash,zero,zero)
    x=pd.concat(parts).groupby("time",sort=True).sum()
    x["complete_cash"]=x.complete_cash_delta.cumsum()
    x["known_cash_components"]=x.known_cash_delta.cumsum()
    x["unresolved_to_date"]=x.unresolved_new.cumsum()
    x["complete_mtm"]=x.complete_cash+x.unrealized.where(x.missing_mark==0)
    x["portfolio_cash"]=x.known_cash_components.where(x.unresolved_to_date==0)
    x["portfolio_mtm"]=(x.known_cash_components+x.known_unrealized.where(x.known_position_missing_mark==0)).where(x.unresolved_to_date==0)
    return x

def run():
    originals=[]; ids=None
    for v,stage,f,cal,ids in history():
        if v=="v2":
            originals.append(f)
    f=pd.concat(originals,ignore_index=True)
    evidence=pd.read_parquet(BASE/"economics/outcomes.parquet")
    f=patch_rows(f,evidence)
    native=pd.read_parquet(checked_patch())
    minute=RT/"continuation-20261202/execution/minutes.parquet"
    db=duckdb.connect()
    delayed=db.execute("""WITH tapes AS (
         SELECT instrument_id,timestamp,open FROM read_parquet(?)
         UNION ALL SELECT instrument_id,timestamp,open FROM native
        ) SELECT f.origin,f.coin,m.open AS delayed_entry FROM f
        LEFT JOIN tapes m ON m.instrument_id=f.coin AND m.timestamp=f.origin+120000""",[str(minute)]).df()
    f=f.merge(delayed,on=["origin","coin"],validate="one_to_one")
    profiles=[]
    for tag,a,b,c in months():
        risk=pd.read_parquet(OUT/"ladder"/(tag+".parquet"),columns=["origin","asset","arm","q1"],
                                    filters=[("target","==","rv60"),("arm","in",["tree","recent_volatility"])])
        wide=risk.pivot(index=["origin","asset"],columns="arm",values="q1").reset_index()
        wide["coin"]=np.asarray(ids)[wide.asset]
        profiles.append(wide.drop(columns="asset"))
    f=f.merge(pd.concat(profiles),on=["origin","coin"],validate="one_to_one")
    vol=np.load(RT/"zip-extension/vol.npy",mmap_mode="r")
    f["tree_score"]=f.tree/vol[f.i,f.a]
    f["rolling_score"]=f.recent_volatility/vol[f.i,f.a]
    may=f[f.day<"2026-06-01"].copy()
    if len(may)!=165 or f[["tree_score","rolling_score"]].isna().any().any():
        raise ValueError("intention/forecast joins")
    med={k:float(may[k+"_score"].median()) for k in ("tree","rolling")}
    intents=dict(tree=np.where(f.tree_score>med["tree"],50.,100.),
                 rolling_vol=np.where(f.rolling_score>med["rolling"],50.,100.),
                 incumbent=f.candidate.to_numpy())
    scale={k:70/np.mean(v[f.index.isin(may.index)]) for k,v in intents.items()}
    for k,v in intents.items():
        f[k+"_notional"]=v*scale[k]
    f["constant_notional"]=70.
    f["cash_notional"]=0.
    if f[[k+"_notional" for k in ARMS]].max().max()>100:
        raise ValueError("development sizing above common capacity hurdle")
    f=f[f.day>="2026-06-01"]
    summary=[];dates=[];curves=[];ledgers=[]
    cal=pd.date_range("2026-06-01","2026-11-30",freq="D").strftime("%Y-%m-%d")
    for scen,delay,charge,cap in SCENARIOS:
        raw=f.loc[f.capacity>=cap].copy()
        if delay==2:
            raw["entry"]=raw.delayed_entry
        for arm in [*ARMS,"constant_matched_to_tree_diagnostic"]:
            n=raw.constant_notional
            if arm!="constant_matched_to_tree_diagnostic":
                n=raw[arm+"_notional"]
            else:
                scored=raw.entry.notna()&raw.exit.notna()
                n=np.full(len(raw),raw.loc[scored,"tree_notional"].mean())
            t=priced(raw,n,charge)
            v=valuation(t,delay)
            v["utc_date"]=pd.to_datetime(v.index,unit="ms",utc=True).strftime("%Y-%m-%d")
            g=v.groupby("utc_date").last().reindex(cal)
            unknown=v.groupby("utc_date").unresolved_new.sum().reindex(cal,fill_value=0).cumsum()
            closed=t[t.scored]
            gross=closed.gross.sum()
            exposure=closed.notional.sum()
            turnover=closed.turnover.sum()
            cost_break_even=20000*gross/turnover if turnover>0 else np.nan
            q05=np.quantile((closed.net/closed.notional)*10000,.05) if exposure>0 else np.nan
            summary.append(dict(scenario=scen,arm=arm,common_submissions=len(t),priced_count=len(closed),
                unknown_entry=int(t.unknown_entry.sum()),unknown_exit=int(t.unknown_exit.sum()),days_unidentified=int((unknown>0).sum()),
                gross=gross,fees=closed.fee.sum(),slippage=closed.slip.sum(),funding=0.,net=closed.net.sum(),
                priced_exposure=exposure,entered_exposure=t.loc[t.entered,"notional"].sum(),turnover=turnover,
                peak_entry_exposure=t.groupby("origin").notional.sum().max(),p05_net_trade_bp=q05,
                cash_drawdown=max_drawdown(v.complete_cash),observed_mtm_drawdown=max_drawdown(v.complete_mtm.dropna()),
                missing_marks=int(v.missing_mark.sum()),break_even_roundtrip_bp=cost_break_even))
            g["day"]=cal
            g["unresolved_to_date"]=unknown.to_numpy()
            for k in ("complete_cash","complete_mtm","known_cash_components"):
                g[k]=g[k].ffill().fillna(0.)
            g["identified_cash"]=g.known_cash_components.where(unknown.to_numpy()==0)
            dates.append(g[["day","complete_cash","complete_mtm","identified_cash","unresolved_to_date"]].assign(scenario=scen,arm=arm))
            curves.append(v.reset_index().assign(scenario=scen,arm=arm))
            ledgers.append(t[["origin","coin","side","entry","exit","capacity","notional","scored",
                "unknown_entry","unknown_exit","gross","fee","slip","net"]].assign(scenario=scen,arm=arm))
    pd.DataFrame(summary).to_csv(OUT/"risk-use-scenarios.csv",index=False)
    pq(pd.concat(ledgers,ignore_index=True),OUT/"risk-use-execution.parquet")
    pq(pd.concat(curves,ignore_index=True),OUT/"risk-use-curves.parquet")
    pq(pd.concat(dates,ignore_index=True),OUT/"risk-use-calendar.parquet")
    dump(OUT/"risk-use-calibration.json",dict(development_submissions=len(may),thresholds=med,scales=scale,
                   development_average_notional=70.,months="June–November 2026",funding="legacy fixed holds exclude settlement crossings"))

if __name__=="__main__":
    with attempt("RV_FIXED_RISK_USE"):
        run()
