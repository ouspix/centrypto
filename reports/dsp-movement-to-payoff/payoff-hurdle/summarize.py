"""Report paired net differences, influence, calibration and synchronized uncertainty."""
import argparse
import json
from statistics import NormalDist

import numpy as np
import pandas as pd

from experiment import ar,EVID,FOLDS,RUN
from replay_account import DAY,SETTINGS,TRADE_KEY,spans
from target_tools import digest,write_json

KEYS=TRADE_KEY
CONTRASTS={
    "J0 hurdle":(("J0",5),("J0",0)),
    "J1 hurdle":(("J1",5),("J1",0)),
    "J1 vs J0 above 0":(("J1",0),("J0",0)),
    "J1 vs J0 above 5":(("J1",5),("J0",5)),
    "J0 vs P0 above 0":(("J0",0),("P0",0)),
    "J0 vs P0 above 5":(("J0",5),("P0",5)),
    "J0 vs cash above 0":(("J0",0),("cash",0)),
    "J1 vs cash above 0":(("J1",0),("cash",0)),
    "J0 vs cash above 5":(("J0",5),("cash",0)),
    "J1 vs cash above 5":(("J1",5),("cash",0)),
}

def contrast(a,b,weight):
    def counts(g,n):
        use=g[g.status.isin(("priced","unknown_entry","unknown_exit","unknown_funding"))]
        if use.empty:
            return pd.Series(dtype=float,index=pd.MultiIndex.from_arrays([[]]*4,names=KEYS))
        return use.groupby(KEYS).size()*n
    diff=counts(a,weight).subtract(counts(b,weight),fill_value=0)
    ind=diff[diff!=0].rename("tickets").reset_index()
    receipts=pd.concat([a,b],ignore_index=True)
    priced=receipts[receipts.status=="priced"][KEYS+["lower","upper"]].drop_duplicates()
    assert not priced.duplicated(KEYS).any()
    x=ind.merge(priced,on=KEYS,how="left",validate="one_to_one")
    x["bound_low"]=x.tickets*np.where(x.tickets>0,x.lower,x.upper)
    x["bound_high"]=x.tickets*np.where(x.tickets>0,x.upper,x.lower)
    x["unknown_equiv"]=x.tickets.abs().where(x.lower.isna(),0)
    x["date"]=x.origin//DAY
    return x

def calendar_stats(daily,block,seed=17,alpha=.05):
    n=len(daily)
    rng=np.random.default_rng(seed)
    q=(rng.integers(n,size=(2000,(n+block-1)//block,1))+np.arange(block))%n
    s=daily[q.reshape(2000,-1)[:,:n]].sum(1)
    return list(np.quantile(s,[alpha/2,1-alpha/2]))+[float(s.std(ddof=1))]

def primary(folds,accounts,ledger):
    t=ledger[(ledger.schedule=="original")&(ledger.latency==2)&(ledger.slippage==5.)&
             (ledger.reserve=="period_end")&(ledger.policy=="network")].copy()
    a=accounts[(accounts.schedule.astype(str)=="original")&(accounts.latency==2)&
               (accounts.slippage==5.)&(accounts.reserve=="period_end")&(accounts.policy=="network")]
    calendar={}
    for fold in folds:
        calendar.update(spans(fold))
    periods=[*calendar,"sum"]
    influence=[]; rows=[]
    for period in periods:
        dates = np.array(sorted({d for p,(start,stop) in calendar.items() if period in (p,"sum")
                                 for d in range(start//DAY,(stop-1)//DAY+1)}),np.int64)
        for name,(lhs,rhs) in CONTRASTS.items():
            options=t if period=="sum" else t[t.period==period]
            fits=a if period=="sum" else a[a.period==period]
            for seed,passes in [("equal",0),*((s,k) for s in (17,29,43) for k in (1,2))]:
                selected=options if seed=="equal" else options[options.seed.eq(seed)&options.passes.eq(passes)]
                g=contrast(selected[(selected.arm==lhs[0])&(selected.hurdle==lhs[1])],
                           selected[(selected.arm==rhs[0])&(selected.hurdle==rhs[1])],
                           1/6 if seed=="equal" else 1.)
                ys=g.groupby("date")[["bound_low","bound_high","unknown_equiv"]].sum().reindex(dates,fill_value=0)
                lo,hi,u=ys.sum()
                row=dict(period=period,comparison=name,seed=seed,passes=passes,net_low=lo,net_high=hi,
                         unknown_unmatched_tickets=u,n_days=len(dates),
                         contributing_days=int(((ys.bound_low!=0)|(ys.bound_high!=0)).sum()),
                         unknown_days=int((ys.unknown_equiv>0).sum()))
                for block in (3,7,14):
                    interval=calendar_stats(ys.bound_low.to_numpy(),block,alpha=.05/(4 if name in list(CONTRASTS)[:4] else 1))
                    upper=calendar_stats(ys.bound_high.to_numpy(),block,alpha=.05/(4 if name in list(CONTRASTS)[:4] else 1))
                    row.update({f"cal{block}_low":interval[0],f"cal{block}_high":upper[1]})
                    if block==7:
                        z=NormalDist().inv_cdf(1-.05/8)+NormalDist().inv_cdf(.8)
                        row["mde80_usdc"]=z*max(interval[2],upper[2])
                largest=ys.bound_low.nlargest(2)
                row["net_low_ex_top_two"]=lo-largest.sum()
                row["top_two_dates"]="|".join(pd.to_datetime(largest.index*DAY,unit="ms",utc=True).strftime("%Y-%m-%d"))
                rows.append(row)
                if seed=="equal":
                    influence.append(ys.reset_index().assign(period=period,comparison=name))
    pd.DataFrame(rows).to_csv(EVID/"primary-contrasts.csv",index=False)
    pd.concat(influence,ignore_index=True).to_csv(EVID/"primary-daily.csv",index=False)
    primary_fits=a.groupby(["period","arm","passes","hurdle"],as_index=False)[
        ["net_low","net_high","priced","unknown","blocked","proposed","exposure"]].mean()
    primary_fits.to_csv(EVID/"primary-pass-means.csv",index=False)
    heads=a.groupby(["period","arm","hurdle"],as_index=False)[
        ["net_low","net_high","priced","unknown","blocked","proposed","exposure"]].mean()
    heads.to_csv(EVID/"primary-means.csv",index=False)
    keep=t[t.status=="priced"]
    mix=keep.groupby(["period","arm","seed","passes","hurdle","coin","h","side"],as_index=False).agg(
        tickets=("origin","size"),days=("date","nunique"),net_low=("lower","sum"),net_high=("upper","sum"))
    mix["symbol"]=np.asarray(ar.COINS)[mix.coin.to_numpy(int)]
    mix.to_csv(EVID/"primary-by-coin.csv",index=False)
    bydate=keep.groupby(["period","arm","seed","passes","hurdle","date"],as_index=False).agg(
        tickets=("origin","size"),net_low=("lower","sum"),net_high=("upper","sum"))
    bydate["utc_date"]=pd.to_datetime(bydate.date*DAY,unit="ms",utc=True)
    bydate.to_csv(EVID/"primary-attribution.csv",index=False)
    account_key=["period","arm","seed","passes","hurdle"]
    concentrations=[]
    clusters=[]
    for k,g in keep.groupby(account_key):
        meta=dict(zip(account_key,k))
        d=g.groupby("date")[["lower","upper"]].sum()
        best=d.nlargest(2,"lower")
        total=d.sum()
        concentrations.append(meta|dict(days=len(d),largest_dates="|".join(
            pd.to_datetime(best.index*DAY,unit="ms",utc=True).strftime("%Y-%m-%d")),
            ex_top_low=total.lower-best.lower.iloc[0],ex_top_high=total.upper-best.upper.iloc[0],
            ex_two_low=total.lower-best.lower.sum(),ex_two_high=total.upper-best.upper.sum()))
        running_end=-1
        cluster=-1
        group=[]
        for r in g.sort_values("origin").itertuples():
            if r.origin>=running_end:
                cluster+=1
                running_end=-1
            running_end=max(running_end,int(r.exit))
            group.append(cluster)
        z=g.sort_values("origin").assign(cluster=group)
        for cluster,c in z.groupby("cluster"):
            clusters.append(meta|dict(cluster=cluster,entry=int(c.entry.min()),exit=int(c.exit.max()),trades=len(c),
                coins=int(c.coin.nunique()),net_low=c.lower.sum(),net_high=c.upper.sum()))
    pd.DataFrame(concentrations).to_csv(EVID/"primary-influence.csv",index=False)
    pd.DataFrame(clusters).to_csv(EVID/"primary-overlap-clusters.csv",index=False)
    print(heads.to_string(index=False),flush=True)

def diagnostics(a,ledger):
    tech=ledger[(ledger.schedule=="original")&(ledger.latency==2)&(ledger.slippage==5.)&
                (ledger.reserve=="period_end")&(ledger.hurdle==0)&ledger.policy.eq("network")]
    tech=tech[tech.status.isin(["priced","cancelled"])]
    t=tech.copy()
    t["score_bin"]=pd.cut(t.score,[0,5,10,20,50,float("inf")],right=True)
    for k in ("lower","upper"):t[k]=t[k].fillna(0.)
    d=t.groupby(["period","arm","seed","passes","score_bin"],observed=True).agg(
        known=("origin","size"),net_low=("lower","mean"),net_high=("upper","mean"),
        mean_score_bp=("score","mean"))
    d.to_csv(EVID/"selected-payoff-calibration.csv")
    raw=a[a.policy=="network"]
    keys=["period","schedule","arm","hurdle","latency","slippage","reserve"]
    control=raw.groupby(keys,as_index=False)[["net_low","net_high","unknown","priced","proposed"]].mean()
    control.to_csv(EVID/"sensitivity-means.csv",index=False)
    m=a[(a.policy=="matched_long")&(a.reserve=="period_end")]
    common=["period","arm","seed","passes","hurdle","latency","slippage","reserve","schedule"]
    ref=a[(a.policy=="network")&(a.reserve=="period_end")]
    cols=common+["proposed","priced","unknown","net_low","net_high"]
    m[cols].merge(ref[cols],on=common,suffixes=("_long","_model")).to_csv(EVID/"long-control.csv",index=False)
    thin=pd.concat([pd.read_csv(x) for x in sorted(EVID.glob("*-thinning.csv"))],ignore_index=True)
    groups=thin.groupby(["fold","period","arm","seed","passes"])
    rows=[]
    for keys,g in groups:
        rows.append(dict(zip(("fold","period","arm","seed","passes"),keys),n=g.matched_n.iloc[0],
                         priced_mean=g.priced.mean(),unknown_mean=g.unknown.mean(),
                         mean_net_low=g.net_low.mean(),p95_net_low=g.net_low.quantile(.95),
                         mean_net_high=g.net_high.mean(),p95_net_high=g.net_high.quantile(.95)))
    pd.DataFrame(rows).to_csv(EVID/"thinning-summary.csv",index=False)

def main(folds):
    book=[];accounts=[]
    for fold in folds:
        book.append(pd.read_parquet(RUN/f"{fold}-account-ledger.parquet").assign(schedule=lambda d:d.schedule.astype(str)))
        accounts.append(pd.read_csv(EVID/f"{fold}-accounts.csv",dtype={"schedule":str}))
    both=pd.concat(accounts,ignore_index=True)
    ledger=pd.concat(book,ignore_index=True)
    primary(folds,both,ledger);diagnostics(both,ledger)
    runtime=[p for p in RUN.iterdir() if p.is_file()]
    evidence=[p for p in EVID.iterdir() if p.is_file() and p.name!="manifest.json"]
    proof=RUN/"primary-recovery"
    runtime.extend(path for path in proof.iterdir() if path.is_file())
    for directory in ("endpoint-days","raw-hashes","primary-recovery/block-responses"):
        runtime.extend((RUN/directory).glob("*.json"))
    evidence.extend(path for path in EVID.parent.iterdir() if path.suffix in (".py",".sh",".md") and
                    path.name!="README.md")
    write_json(EVID/"manifest.json",dict(files={str(p.relative_to(ar.ROOT)):digest(p) for p in sorted(runtime+evidence)},
                              split=digest(EVID/"split.json"),folds=folds))
if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--folds",nargs="+",choices=FOLDS,default=list(FOLDS))
    main(cli.parse_args().folds)
