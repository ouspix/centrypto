"""Calibrated advance warnings and causal minute-close confirmation."""
import json

import numpy as np
import pandas as pd

from benchmark import ARMS, KEY, OUT, MIN, DAY, STAGES, capacity

RATES = (.025,.05,.10,.20)
CORE_ARMS=("price_activity","multiscale")


def thresholds(dev,arm,rates):
    wins=capacity.winners(dev,arm)
    wins["tie"]=capacity.key_hash(wins)
    rank=wins.sort_values([arm,"tie"],ascending=False)
    for rate in rates:
        n=int(len(rank)*rate)
        r=rank.iloc[n-1]
        yield dict(arm=arm,rate=rate,threshold=float(r[arm]),tie=int(rank.tie.iloc[n-1]),
                   dev_slots=len(rank),dev_alerts=n)


def candidates(f,arm,rule):
    f=f.dropna(subset=[arm])
    ranks=capacity.winners(f,arm)
    h=capacity.key_hash(ranks)
    alarm=(ranks[arm]>rule["threshold"])|((ranks[arm]==rule["threshold"])&(h>=rule["tie"]))
    return f.loc[ranks.index[alarm]].copy()


def warn(f,arm,rule,delay):
    g=candidates(f,arm,rule)
    t=g.decision_ms+delay*MIN
    deadline=t+MIN
    eligible_start=g.episode_start
    caught=eligible_start & g.cross_lo.ge(deadline)
    g["arm"]=arm
    g["rate"]=rule["rate"]
    g["delay"]=delay
    g["action_ms"]=t
    g["warning_status"]=np.select(
        [g.status.eq("clear"),g.status.eq("unknown"),~eligible_start,caught,g.cross_hi.lt(deadline)],
        ["false_no_crossing","unknown_outcome","duplicate","catch","late"],default="ambiguous_lead")
    g["catch_lower"]=caught&g.proved_episode_start
    g["catch_upper"]=g.possible_episode_start & g.cross_hi.ge(deadline)
    g["false_upper"]=g.status.eq("clear") | ((g.first_hit_mask&32)!=0)
    g["lead_low_s"]=np.where(caught,(g.cross_lo-t)/1000,np.nan)
    g["lead_high_s"]=np.where(caught,(g.cross_hi-t)/1000,np.nan)
    return g


def warning_summary(g,ref,days,full_catalog=True):
    known=g.warning_status.value_counts()
    n=len(g)
    ct=int(known.get("catch",0))
    unknown=int(ref.status.eq("unknown").sum())
    starts=int(ref.episode_start.sum())
    lower_e=int((ref.certain_event_block if full_catalog else ref.proved_episode_start).sum())
    upper_e=starts+unknown
    low_ct=int(g.catch_lower.sum())
    high_ct=min(int(g.catch_upper.sum()),upper_e)
    false=int(known.get("false_no_crossing",0))
    sample=g.lead_low_s.dropna()
    return dict(days=days,origins=len(ref),known_fraction=float(ref.status.ne("unknown").mean()),
        observed_episodes=starts,episodes_lower=lower_e,episodes_upper=upper_e,
        catchable_episodes=int((ref.episode_start&ref.cross_hi.ge(ref.decision_ms+MIN)).sum()),
        alerts=n,catches=ct,catches_lower=low_ct,catches_upper=high_ct,
        false_alarms=false,false_hi=int(g.false_upper.sum()),false_per_day=false/max(days,1),
        false_hi_per_day=int(g.false_upper.sum())/max(days,1),
        alerts_per_day=n/max(days,1),catches_per_100=100*ct/n if n else np.nan,
        recall=ct/starts if starts else np.nan,
        recall_lower=low_ct/upper_e if upper_e else np.nan,
        recall_upper=min(1.,high_ct/lower_e) if lower_e else (1. if upper_e else np.nan),
        duplicate=int(known.get("duplicate",0)),late=int(known.get("late",0)),
        ambiguous=int(known.get("ambiguous_lead",0)),unknown_alerts=int(known.get("unknown_outcome",0)),
        misses=starts-ct,lead_p10_s=sample.quantile(.10),lead_p50_s=sample.quantile(.50),
        lead_p90_s=sample.quantile(.90),lead_upper_median_s=g.lead_high_s.dropna().median())


def confirmation_times(clock,threshold,extra=0):
    t=clock[[f"ready{i}" for i in range(5)]].to_numpy(dtype="int64")
    v=clock[[f"close{i}" for i in range(5)]].to_numpy()
    o=clock.origin.to_numpy()
    received=t+extra*MIN
    ok=(t>0)&(received>o[:,None]+1000)&(received<=o[:,None]+6*MIN)&(abs(v)>=threshold)
    never=np.iinfo(np.int64).max
    first=np.where(ok,received,never).min(1)
    return np.where(first==never,-1,first)


def confirmation(g,clock,threshold,extra=0):
    source=g.merge(clock,on=KEY,validate="one_to_one")
    assert len(source)==len(g)
    source["action_ms"]=confirmation_times(source,threshold,extra)
    a=source.loc[source.action_ms.ge(0),list(g)+["action_ms"]].copy()
    ref=g.loc[g.episode_start,["episode","cross_lo","cross_hi","origin","proved_episode_start"]].rename(
        columns={"cross_lo":"ref_lo","cross_hi":"ref_hi","origin":"ref_origin","proved_episode_start":"ref_proved"})
    a=a.merge(ref,on="episode",how="left",validate="many_to_one")
    after = a.status.eq("hit") & a.action_ms.ge(a.ref_hi)
    a["status_confirmation"]=np.select(
        [a.status.eq("clear"),a.status.eq("unknown"),a.action_ms.lt(a.ref_lo),after],
        ["false_no_crossing","unknown_outcome","false_premature","catch"],default="ambiguous_delay")
    hits=a.loc[after].sort_values(["action_ms","origin","asset"])
    repeats=hits.index[hits.episode.duplicated()]
    a.loc[repeats,"status_confirmation"]="duplicate"
    k=a.status_confirmation.eq("catch")
    a["delay_low_s"]=np.where(k,(a.action_ms-a.ref_hi)/1000,np.nan)
    a["delay_high_s"]=np.where(k,(a.action_ms-a.ref_lo)/1000,np.nan)
    a["confirmation_lower"]=k&a.ref_proved.eq(True)
    a["confirmation_upper"]=a.status.ne("clear")&(
        ~a.status_confirmation.eq("false_premature")|~a.ref_proved.eq(True))
    a["extra_receipt_minutes"]=extra
    return a


def confirmation_summary(a,ref,days):
    e=int(ref.episode_start.sum())
    c=a.status_confirmation.value_counts()
    caught=c.get("catch",0)
    f0=c.get("false_no_crossing",0)
    f1=c.get("false_premature",0)
    unk=c.get("unknown_outcome",0)+c.get("ambiguous_delay",0)
    el=int(ref.certain_event_block.sum())
    eh=e+int(ref.status.eq("unknown").sum())
    lo=int(a.confirmation_lower.sum())
    hi=min(eh,int(a.confirmation_upper.sum()))
    return dict(days=days,alerts=len(a),observed_episodes=e,confirmed=caught,
        confirmation_lower=lo,confirmation_upper=hi,
        recall_lower=lo/eh if eh else np.nan,recall_upper=min(1.,hi/el) if el else (1. if eh else np.nan),
        recall=caught/e if e else np.nan,misses=e-caught,false_no_crossing=f0,false_premature=f1,
        false_per_day=(f0+f1)/days,false_upper_per_day=(f0+f1+unk)/days,unknown=unk,
        duplicate=c.get("duplicate",0),delay_p10_lower_s=a.delay_low_s.quantile(.1),
        delay_median_lower_s=a.delay_low_s.dropna().median(),delay_median_upper_s=a.delay_high_s.dropna().median(),
        delay_p90_upper_s=a.delay_high_s.quantile(.9),definitely_over_60s=int(a.delay_low_s.gt(60).sum()))


def calendar_groups(f):
    isolated=f.burst_assets.eq(1)
    burst=f.burst_assets.ge(3)
    yield "all", np.ones(len(f),bool)
    yield from ((s,f.stage.eq(s)) for s in STAGES)
    yield "high_vol",f.high_vol
    yield "quiet",~f.high_vol
    yield "isolated",isolated
    yield "market_burst",burst
    yield "two_contracts",f.burst_assets.eq(2)
    for a in sorted(f.asset_name.unique()):
        yield a.rsplit(":",1)[1],f.asset_name.eq(a)


def slices(f):
    g=f.copy()
    g["key"]=g.origin.astype(str)+"/"+g.asset.astype(str)
    days=f.utc_day.nunique()
    return [(n,set(g.loc[k,"key"]),g[k],g[k].utc_day.nunique() if n in STAGES else days)
            for n,k in calendar_groups(g)]


def conditional_slice(stats,scope):
    if scope in ("high_vol","quiet","isolated","market_burst","two_contracts"):
        for key in ("episodes_lower","episodes_upper","recall_lower","recall_upper"):
            if key in stats:
                stats[key]=np.nan
    if scope in ("isolated","market_burst","two_contracts"):
        for key in ("false_alarms","false_hi","false_per_day","false_hi_per_day",
                    "false_no_crossing","false_premature","false_upper_per_day"):
            if key in stats:
                stats[key]=np.nan
    return stats


def daily_series(warnings, references):
    result=[]
    for (arm,rate,delay),g in warnings.groupby(["arm","rate","delay"]):
        days=references[["utc_day","stage"]].drop_duplicates().set_index("utc_day").sort_index()
        day=g.assign(catch=g.warning_status.eq("catch"),false=g.warning_status.eq("false_no_crossing"),
                     duplicate=g.warning_status.eq("duplicate"),unknown=g.warning_status.eq("unknown_outcome"),
                     issue=1).groupby("utc_day")[["catch","false","duplicate","unknown","issue"]].sum()
        joined=days.join(day).fillna(0).reset_index()
        result.append(joined.assign(arm=arm,rate=rate,delay=delay))
    return pd.concat(result,ignore_index=True)


def confirmation_daily(ledger,f):
    days=f[["utc_day","stage"]].drop_duplicates().set_index("utc_day").sort_index()
    e=f.groupby("utc_day").episode_start.sum().rename("episode_starts")
    daily=[]
    for extra,g in ledger.groupby("extra_receipt_minutes"):
        k=g[g.status_confirmation.eq("catch")]
        catches=k.groupby(k.ref_origin.astype("int64")//DAY).size().rename("confirmed")
        other=g.assign(issue=1,false=g.status_confirmation.isin(["false_no_crossing","false_premature"])
                       ).groupby("utc_day")[["issue","false"]].sum()
        daily.append(days.join(e).join(catches).join(other).fillna(0).assign(extra=extra))
    ds=pd.concat(daily).reset_index()
    ds.to_csv(OUT/"confirmation-daily.csv",index=False)
    result=[]
    for extra,g in ds.groupby("extra"):
        values=g[["confirmed","episode_starts","false"]].to_numpy()
        point=values.sum(axis=0)
        for width in (3,7,14):
            rng=np.random.default_rng(20261206)
            pieces=[]
            for idx in g.groupby("stage").indices.values():
                n=len(idx)
                take=(rng.integers(n,size=(1999,(n+width-1)//width))[...,None]+np.arange(width))%n
                indices=np.asarray(idx)[take.reshape(1999,-1)[:,:n]]
                pieces.append(values[indices].sum(1))
            simulated=np.sum(pieces,axis=0)
            for name,val,draws in (("confirmed_recall",point[0]/point[1],simulated[:,0]/simulated[:,1]),
                                   ("false_per_day",point[2]/len(g),simulated[:,2]/len(g))):
                lo,hi=np.quantile(draws,[.025,.975])
                result.append(dict(extra_delay_minutes=extra,block_days=width,metric=name,value=val,low=lo,high=hi))
    pd.DataFrame(result).to_csv(OUT/"confirmation-blocks.csv",index=False)


def joined_key(a):
    return a.origin.astype(str)+"/"+a.asset.astype(str)


def block_intervals(d,f,comparisons):
    dates=f[["stage","utc_day"]].drop_duplicates().sort_values(["stage","utc_day"])
    out=[]
    episode_counts=f.groupby("utc_day").episode_start.sum()
    denom=dates.join(episode_counts,on="utc_day").episode_start.to_numpy()
    for arm,base in comparisons:
        daily=dates.copy()
        for name in (arm,base):
            g=d[d.arm.eq(name)&d.rate.eq(.10)&d.delay.eq(0)]
            day=g.assign(catch=g.warning_status.eq("catch"),false=g.warning_status.eq("false_no_crossing"),
                         issue=1).groupby("utc_day")[["catch","false","issue"]].sum()
            daily=daily.join(day.add_suffix("_"+name),on="utc_day")
        daily=daily.fillna(0)
        cols=["catch","false","issue"]
        values=daily[[c+"_"+arm for c in cols]].to_numpy()-daily[[c+"_"+base for c in cols]].to_numpy()
        for width in (3,7,14):
            rng=np.random.default_rng(20261206)
            pieces=[]
            counts=[]
            for idx in daily.groupby("stage").indices.values():
                n=len(idx)
                take=(rng.integers(n,size=(1999,(n+width-1)//width))[...,None]+np.arange(width))%n
                indices=np.asarray(idx)[take.reshape(1999,-1)[:,:n]]
                pieces.append(values[indices].sum(1))
                counts.append(denom[indices].sum(1))
            simulated=np.sum(pieces,axis=0)/len(daily)
            interval=np.quantile(simulated,[.025,.975],axis=0)
            for i,k in enumerate(cols):
                out.append(dict(arm=arm,comparator=base,block_days=width,metric=k+"_per_day",
                                value=values[:,i].mean(),low=interval[0,i],high=interval[1,i]))
            recall=np.sum(pieces,axis=0)[:,0]/np.sum(counts,axis=0)
            lo,hi=np.quantile(recall,[.025,.975])
            out.append(dict(arm=arm,comparator=base,block_days=width,metric="observed_recall",
                            value=values[:,0].sum()/denom.sum(),low=lo,high=hi))
    return out


def episode_scorecard(f,primary):
    all_starts=f.loc[f.episode_start,["episode",*KEY,"asset_name","stage","cross_lo","cross_hi","side","high_vol",
                                     "burst_assets","proved_episode_start","decision_ms"]].copy()
    for arm in ARMS:
        issued=primary[primary.arm.eq(arm)]
        exact_status=issued.set_index(KEY).warning_status
        joined=pd.MultiIndex.from_frame(all_starts[KEY])
        label=exact_status.reindex(joined).to_numpy()
        other=all_starts.origin.isin(issued.origin)
        elapsed=all_starts.cross_hi < all_starts.decision_ms+MIN
        preconditions=np.select([elapsed,other],["crossed_too_early","different_contract_warned"],
                                default="no_warning")
        all_starts[arm]=np.where(pd.notna(label),label,preconditions)
    all_starts.to_parquet(OUT/"episode-warnings.parquet",index=False,compression="zstd")
    pd.concat({arm:all_starts[arm].value_counts() for arm in ARMS},axis=1).fillna(0).astype(int).to_csv(
        OUT/"episode-warning-breakdown.csv",index_label="reason")


def paired_missing(d):
    out=[]
    for arm,base in (("timing","incumbent"),("timing","recent"),("multiscale","price_activity")):
        d0=d[d.arm.eq(arm)&d.rate.eq(.10)&d.delay.eq(0)]
        d1=d[d.arm.eq(base)&d.rate.eq(.10)&d.delay.eq(0)]
        if not len(d0) or not len(d1):
            continue
        only0=d0.loc[~d0.key.isin(d1.key)]
        only1=d1.loc[~d1.key.isin(d0.key)]
        out.append(dict(arm=arm,comparator=base,shared_alerts=len(d0)-len(only0),
            observed_delta=int(only0.warning_status.eq("catch").sum()-only1.warning_status.eq("catch").sum()),
            low=int(only0.catch_lower.sum()-only1.catch_upper.sum()),
            high=int(only0.catch_upper.sum()-only1.catch_lower.sum())))
    pd.DataFrame(out).to_csv(OUT/"paired-missing-bounds.csv",index=False)


def concentration(f,alerts):
    groups=[]
    for arm,group in alerts[alerts.warning_status.eq("catch")].groupby("arm"):
        for field in ("asset_name","utc_day"):
            hits=group[field].value_counts()
            groups.append(dict(arm=arm,dimension=field,largest=str(hits.index[0]),largest_share=hits.iloc[0]/hits.sum(),
                               top5_share=hits.iloc[:5].sum()/hits.sum()))
    # Signed difference for the best-established comparison.
    wide=alerts.assign(c=alerts.warning_status.eq("catch")).groupby(["arm","asset_name"]).c.sum().unstack(0).fillna(0)
    wide.to_csv(OUT/"catch-by-asset.csv")
    pd.DataFrame(groups).to_csv(OUT/"concentration.csv",index=False)


def examples(f,w,a):
    rows=[]
    for example,pool,sort,ascending in (
        ("early_catch",w[w.arm.eq("timing")&w.catch_lower],"lead_low_s",False),
        ("late_confirmation",a[a.status_confirmation.eq("catch")&a.delay_low_s.gt(60)],"delay_low_s",True),
        ("false_alarm",w[w.arm.eq("timing")&w.warning_status.eq("false_no_crossing")],"timing",False)):
        if len(pool):
            r=pool.sort_values([sort,"origin","asset"],ascending=[ascending,True,True]).iloc[0].to_dict()
            r["example"]=example
            rows.append(r)
    taken=set(w.loc[w.arm.eq("timing"),"episode"])-{0}
    miss=f[f.episode_start & f.proved_episode_start & f.cross_lo.ge(f.decision_ms+MIN) & ~f.episode.isin(taken)]
    if not miss.empty:
        r=miss.sort_values(["origin","asset"]).iloc[0].to_dict()
        r["example"]="miss"
        rows.append(r)
    columns=["example","origin","asset_name","decision_ms","action_ms","status","warning_status",
             "status_confirmation","cross_lo","cross_hi","ref_lo","ref_hi","side","band_bp","timing",
             "lead_low_s","lead_high_s","delay_low_s","delay_high_s","episode"]
    pd.DataFrame(rows).reindex(columns=columns).to_csv(OUT/"examples.csv",index=False)


def main():
    f=pd.read_parquet(OUT/"event-opportunities.parquet")
    bursts=f.loc[f.episode_start&f.stage.ne("tune")].groupby("burst_assets").agg(
        episode_starts=("episode","size"),starting_utc_bins=("origin","nunique"))
    bursts.to_csv(OUT/"burst-counts.csv")
    source=pd.concat([pd.read_parquet(OUT/f"forecasts-{s}.parquet",
                         columns=KEY+list(ARMS)) for s in ("tune",*STAGES)],ignore_index=True)
    full=f.merge(source,on=KEY,validate="one_to_one").reset_index(drop=True)
    assert len(full)==len(f)
    dev=full[full.stage.eq("tune")]
    outer=full[~full.stage.eq("tune")]
    phases=[("frozen",dev,outer,ARMS,RATES)]
    added=OUT/"matched-features.parquet"
    if added.is_file():
        common=full.merge(pd.read_parquet(added),on=KEY,validate="one_to_one")
        phases.append(("matched",common[common.stage.eq("tune")],
                       common[~common.stage.eq("tune")],CORE_ARMS,(.10,)))
    receipts,stats,flags,ci=[],[],[],[]
    for name,d,e,arms,rates in phases:
        scope=slices(e)
        alarms=[]
        for arm in arms:
            for rule in thresholds(d,arm,rates):
                receipts.append(dict(comparison=name,**rule))
                for delay in ((0,1) if rule["rate"]==.10 else (0,)):
                    g=warn(e,arm,rule,delay)
                    g["key"]=joined_key(g)
                    alarms.append(g.assign(comparison=name))
                    for slice_name,keys,ref,days in scope:
                        if slice_name!="all" and (rule["rate"]!=.10 or delay):
                            continue
                        sub=g[g.key.isin(keys)]
                        stats.append(dict(comparison=name,arm=arm,rate=rule["rate"],delay_minutes=delay,
                                          scope=slice_name,**conditional_slice(
                                              warning_summary(sub,ref,days,full_catalog=(name=="frozen")),slice_name)))
        scored=pd.concat(alarms,ignore_index=True)
        flags.append(scored)
        pairs=([("timing","incumbent"),("timing","recent")] if name=="frozen"
               else [("multiscale","price_activity")])
        ci.extend(block_intervals(scored,e,pairs))
        if name=="frozen":
            primary=scored[scored.rate.eq(.10)&scored.delay.eq(0)]
            daily_series(scored,e).to_csv(OUT/"warning-daily.csv",index=False)
            concentration(e,primary)
            episode_scorecard(e,primary)
        else:
            keys=KEY+["lead_low_s","lead_high_s"]
            a,b=(scored[scored.arm.eq(arm)&scored.delay.eq(0)&scored.warning_status.eq("catch")][keys]
                 for arm in CORE_ARMS)
            pair=a.merge(b,on=KEY,validate="one_to_one",suffixes=("_base","_energy"))
            assert (pair.lead_low_s_base==pair.lead_low_s_energy).all()
            pd.DataFrame([dict(common_catches=len(pair),same_lead=len(pair),
                               energy_only=len(b)-len(pair),base_only=len(a)-len(pair))]).to_csv(
                OUT/"matched-catches.csv",index=False)
    pd.DataFrame(receipts).to_csv(OUT/"warning-thresholds.csv",index=False)
    pd.DataFrame(stats).to_csv(OUT/"warning-scorecard.csv",index=False)
    pd.DataFrame(ci).to_csv(OUT/"warning-blocks.csv",index=False)
    warnings=pd.concat(flags,ignore_index=True)
    paired_missing(warnings)
    warnings.to_parquet(OUT/"warning-ledger.parquet",index=False,compression="zstd")

    clock=pd.read_parquet(OUT/"native-close-clock.parquet")
    gate=[]
    devdays=dev.utc_day.nunique()
    for q in (.80,.90,.95,1.,1.1):
        a=confirmation(dev,clock,q)
        false=int(a.status_confirmation.isin(["false_premature","false_no_crossing"]).sum())
        gate.append(dict(threshold=q,alerts=len(a),false=false,false_per_day=false/devdays))
    chosen=min((r["threshold"] for r in gate if r["false_per_day"]<=5),default=float("inf"))
    pd.DataFrame(gate).assign(selected=lambda x:x.threshold.eq(chosen)).to_csv(OUT/"confirmation-calibration.csv",index=False)

    ledger=[]
    records=[]
    scope=slices(outer)
    for delay in (0,1):
        a=confirmation(outer,clock,chosen,delay)
        k=joined_key(a)
        ledger.append(a)
        for label,keys,e,n in scope:
            # Confirmed catches inherit the initial origin's regime and burst class.
            ref_rows=a.ref_origin.notna() if label not in STAGES else a.ref_origin.notna() & a.status_confirmation.eq("catch")
            ref_key=a.ref_origin.fillna(a.origin).astype("int64").astype(str)+"/"+a.asset.astype(str)
            sub=a[np.where(ref_rows,ref_key.isin(keys),k.isin(keys))]
            records.append(dict(scope=label,extra_delay_minutes=delay,
                                **conditional_slice(confirmation_summary(sub,e,n),label)))
    confirmations=pd.concat(ledger,ignore_index=True)
    confirmation_daily(confirmations,outer)
    confirmations.to_parquet(OUT/"confirmation-ledger.parquet",index=False,compression="zstd")
    pd.DataFrame(records).to_csv(OUT/"confirmation-scorecard.csv",index=False)
    examples(outer,primary,ledger[0])
    print("Causal warning and confirmation scorecards completed",flush=True)


if __name__=="__main__":
    main()
