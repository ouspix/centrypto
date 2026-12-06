"""Measure alert burden and distinct catches at two candle decision cadences."""
import numpy as np
import pandas as pd

from minute_study import ARMS, OUT, PRIOR, STAGES, DAY, MIN, capacity


def ranked(f,arm):
    name="minute" if arm=="five_minute" else arm
    v=f[f.offset.eq(0)] if arm=="five_minute" else f
    score=v[["origin","asset",name]].rename(columns={name:"score"}).copy()
    score["score"]=score.score.fillna(-1.)
    return capacity.winners(score,"score")


def derive(dev,arm,n):
    g=ranked(dev,arm)
    g["tie"]=capacity.key_hash(g)
    order=g.sort_values(["score","tie"],ascending=False)
    return float(order.score.iloc[n-1]),int(order.tie.iloc[n-1])


def select(f,arm,threshold,tie):
    r=ranked(f,arm)
    h=capacity.key_hash(r)
    mask=r.score.gt(threshold)|((r.score==threshold)&(h>=tie))
    return f.loc[r[mask].index].copy()


def judge(alarms):
    g=alarms.sort_values(["origin","asset"]).copy()
    have=g.episode.gt(0)
    duplicate=pd.Series(False,index=g.index)
    duplicate.loc[have]=g.loc[have,"episode"].duplicated()
    g["status"]=np.select(
        [have&~duplicate,duplicate,g.false,g.known_repeat,g.known_late],
        ["catch","duplicate","false","duplicate","late"],default="unresolved")
    # Keep a later proved alert even when the displayed early catch is potentially
    # at an unproved start. Each proved episode is counted once for the lower bound.
    g["certified_lower"]=False
    one=g[g.proved&have].drop_duplicates("episode")
    g.loc[one.index,"certified_lower"]=True
    g["day"]=g.origin//DAY
    g["lead_low_s"]=np.where(g.status.eq("catch"),(g.cross_lo-g.origin-1000)/1000,np.nan)
    g["lead_high_s"]=np.where(g.status.eq("catch"),(g.cross_hi-g.origin-1000)/1000,np.nan)
    return g


def summary(g,ref,episodes,days,bounds):
    counts=g.status.value_counts()
    c=int(counts.get("catch",0))
    n=int(counts.get("false",0))
    sample=g[g.status.eq("catch")]
    # No alert can score twice. Different possible minute alerts may be the same movement.
    possible=np.unique(g[["possible0","possible1"]].to_numpy().ravel())
    lo=int(g.certified_lower.sum())
    hi=min(len(g),int((possible>=0).sum()))
    el,eh=bounds
    return dict(days=days,origins=len(ref),alerts=len(g),alerts_day=len(g)/days,
        catches=c,catches_low=lo,catches_high=hi,recall=c/episodes,
        recall_low=lo/eh,recall_high=min(1.,hi/el),misses=episodes-c,
        false=n,false_day=n/days,catches_100=100*c/max(1,len(g)),
        duplicate=int(counts.get("duplicate",0)),late=int(counts.get("late",0)),
        unresolved=int(counts.get("unresolved",0)),
        lead_p10_s=sample.lead_low_s.quantile(.10),lead_p50_s=sample.lead_low_s.median(),
        lead_upper_p50_s=sample.lead_high_s.median(),lead_p90_s=sample.lead_low_s.quantile(.90))


def blocks(daily,base,arm):
    rows=[]
    for n in (3,7,14):
        rng=np.random.default_rng(20261206)
        pieces=[]
        for _,d in daily.groupby("stage"):
            values=d[[arm+x for x in ("_catch","_false","_n")]].to_numpy()-d[
                [base+x for x in ("_catch","_false","_n")]].to_numpy()
            length=len(values)
            ix=(rng.integers(length,size=(1999,(length+n-1)//n))[...,None]+np.arange(n))%length
            pieces.append(values[ix.reshape(1999,-1)[:,:length]].sum(1))
        lo,hi=np.quantile(np.sum(pieces,axis=0)/len(daily),[.025,.975],axis=0)
        for i,k in enumerate(("catch","false","n")):
            value=(daily[f"{arm}_{k}"]-daily[f"{base}_{k}"]).mean()
            rows.append(dict(arm=arm,base=base,block_days=n,metric=k+"_per_day",value=value,low=lo[i],high=hi[i]))
    return rows


def confirmation(days):
    previous = pd.read_parquet(PRIOR/"confirmation-ledger.parquet")
    previous=previous[previous.extra_receipt_minutes.eq(0)].copy()
    # Poll the identical recorded events. A receipt at the polling time is usable.
    stats=[]
    for cadence in (1,5):
        every=cadence*MIN
        t=previous.action_ms.to_numpy()-1000
        stamp=(t+every-1)//every*every+1000
        g=previous.assign(poll_ms=stamp)
        g=g[g.poll_ms.le(g.origin+6*MIN)]
        catch=g[g.status.eq("hit")&g.poll_ms.ge(g.ref_hi)].sort_values(["poll_ms","origin","asset"])
        catch=catch.drop_duplicates("episode")
        lo=(catch.poll_ms-catch.ref_hi)/1000
        hi=(catch.poll_ms-catch.ref_lo)/1000
        stats.append(dict(poll_minutes=cadence,attaining_attempts=len(g),confirmed=len(catch),
                          no_crossing=int(g.status.eq("clear").sum()),alerts_day=len(g)/days,
                          p50_delay_lower_s=lo.median(),p50_delay_upper_s=hi.median(),
                          definitely_over_60s=int((lo>60).sum())))
    pd.DataFrame(stats).to_csv(OUT/"confirmation-cadence.csv",index=False)


def main():
    dev=pd.read_parquet(OUT/"predictions-tune.parquet")
    parts=pd.concat([pd.read_parquet(OUT/f"predictions-{s}.parquet") for s in STAGES[1:]],ignore_index=True)
    ref=pd.read_parquet(PRIOR/"event-opportunities.parquet")
    ref=ref[ref.stage.ne("tune")]
    n_e=int(ref.episode_start.sum())
    bounds=(int(ref.certain_event_block.sum()),n_e+int(ref.status.eq("unknown").sum()))
    dates=ref[["utc_day","stage"]].drop_duplicates().set_index("utc_day").sort_index()
    n_slots=dev.loc[dev.offset.eq(0),"origin"].nunique()
    recipes=[]
    stats=[]
    flags=[]
    primary={}
    for arm in ARMS:
        rates=(.05,.10,.20) if arm in ("minute","five_minute") else (.10,)
        for rate in rates:
            n=int(rate*n_slots)
            cut,tie=derive(dev,arm,n)
            assert len(select(dev,arm,cut,tie))==n
            recipes.append(dict(arm=arm,calibration_slots=n_slots,alerts=n,rate=rate,threshold=cut,tie=tie))
            a=judge(select(parts,arm,cut,tie)).assign(arm=arm,rate=rate)
            flags.append(a)
            if rate==.10:
                primary[arm]=a
            stats.append(dict(arm=arm,rate=rate,scope="all",**summary(a,parts,n_e,len(dates),bounds)))
            for stage in STAGES[1:]:
                v=ref[ref.stage.eq(stage)]
                e=int(v.episode_start.sum())
                b=(int(v.certain_event_block.sum()),e+int(v.status.eq("unknown").sum()))
                stats.append(dict(arm=arm,rate=rate,scope=stage,
                    **summary(a[a.stage.eq(stage)],parts[parts.stage.eq(stage)],e,v.utc_day.nunique(),b)))
    pd.DataFrame(stats).to_csv(OUT/"scorecard.csv",index=False)
    pd.DataFrame(recipes).to_csv(OUT/"calibration.csv",index=False)
    pd.concat(flags,ignore_index=True).to_parquet(OUT/"alerts.parquet",index=False,compression="zstd")
    daily=dates.copy()
    by_coin=[]
    names=ref.drop_duplicates("asset").set_index("asset").asset_name
    for arm,a in primary.items():
        daily=daily.join(a.assign(catch=a.status.eq("catch"),false=a.status.eq("false"),n=1)
                     .groupby("day")[["catch","false","n"]].sum().add_prefix(arm+"_"))
        for j,g in a.groupby("asset"):
            by_coin.append(dict(arm=arm,asset=j,contract=names.at[j],alerts=len(g),catches=g.status.eq("catch").sum(),
                                false=g.status.eq("false").sum()))
    pd.DataFrame(by_coin).to_csv(OUT/"per-contract.csv",index=False)
    daily=daily.fillna(0)
    daily.to_csv(OUT/"daily.csv")
    intervals=blocks(daily,"five_minute","minute")+blocks(daily,"minute","multiscale_minute")
    pd.DataFrame(intervals).to_csv(OUT/"paired-blocks.csv",index=False)
    e=ref.loc[ref.episode_start,["episode","origin","asset","asset_name","cross_lo","cross_hi","side","high_vol","burst_assets"]]
    e=e.copy().set_index("episode",verify_integrity=True)
    matches=[]
    for arm in ARMS:
        g=primary[arm].loc[primary[arm].status.eq("catch")].set_index("episode",verify_integrity=True)
        e[arm+"_warning"]=g.origin+1000
        for scope,spec in (("volatile",e.high_vol),("quiet",~e.high_vol),
                           ("burst",e.burst_assets.ge(3)),("isolated",e.burst_assets.eq(1))):
            matches.append(dict(arm=arm,scope=scope,episodes=int(spec.sum()),
                                catches=int(e.loc[spec,arm+"_warning"].notna().sum())))
    pd.DataFrame(matches).to_csv(OUT/"episode-slices.csv",index=False)
    e.to_parquet(OUT/"episode-warnings.parquet",compression="zstd")
    a,b=e.minute_warning,e.five_minute_warning
    shared=a.notna()&b.notna()
    difference=(b[shared]-a[shared])/1000
    pd.DataFrame([dict(shared=int(shared.sum()),minute_only=int((a.notna()&b.isna()).sum()),
                       five_only=int((b.notna()&a.isna()).sum()),minute_earlier=int((difference>0).sum()),
                       minute_later=int((difference<0).sum()),same_time=int((difference==0).sum()),
                       median_extra_lead_seconds=difference.median())]).to_csv(OUT/"shared-episodes.csv",index=False)
    examples=[]
    for name,pool in (("earlier_on_one_minute",e[shared & (a<b)]),
                       ("one_minute_only",e[a.notna()&b.isna()]),
                       ("missed_by_both",e[a.isna()&b.isna()])):
        if len(pool):
            row=pool.sort_values(["origin","asset"]).head(1).reset_index()
            examples.append(row.assign(example=name))
    false=primary["minute"].query("status=='false'").sort_values(["origin","asset"]).head(1)
    examples.append(false.assign(example="no_reference_crossing",asset_name=false.asset.map(names),
                                 minute_warning=false.origin+1000))
    keep=["example","asset_name","origin","cross_lo","cross_hi","minute_warning","five_minute_warning"]
    pd.concat(examples,ignore_index=True).reindex(columns=keep).to_csv(OUT/"examples.csv",index=False)
    confirmation(len(dates))
    print("Completed shared-catalog minute and five-minute replay",flush=True)


if __name__=="__main__":
    main()
