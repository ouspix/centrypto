"""Common clocks, April-only operating points, paired uncertainty, and example keys."""
import numpy as np
import pandas as pd

from study_common import DAY, MIN, OUT, STAGES, KEY, capacity, label_alerts, bound, reference
from pattern_features import ARMS

BANDS=("interior","middle","near","outside")
POINTS=("matched_clocks","april_858","april_false4","april_false8","april_false16")


def schedule(days):
    result=[]
    for day in sorted(set(days)):
        rng=np.random.default_rng([20261206,int(day)])
        blocks=rng.choice(48,28,replace=False)
        minutes=30*blocks+rng.integers(30,size=len(blocks))
        result.extend(day*DAY+minutes*MIN)
    return set(result)


def wins(f,arm):
    return capacity.winners(f,arm).rename(columns={arm:"score"})


def calibration(w,expected,days):
    rank=w.assign(tie=capacity.key_hash(w)).sort_values(["score","tie"],ascending=False)
    yield "april_858",float(rank.score.iloc[857]),int(rank.tie.iloc[857]),858
    flags=rank.join(expected.rename("false"),how="left").false.astype(bool)
    for count in (4,8,16):
        limit=count*days
        first=np.flatnonzero(flags.cumsum().to_numpy()>limit)
        n=int(first[0]) if len(first) else len(rank)
        if not n:
            yield f"april_false{count}",float("inf"),2**64-1,0
        else:
            yield f"april_false{count}",float(rank.score.iloc[n-1]),int(rank.tie.iloc[n-1]),n


def selected(r,cut,tie):
    h=capacity.key_hash(r)
    return r.index[r.score.gt(cut)|((r.score==cut)&(h>=tie))]


def counts(g,n_days,total_ep):
    k=g.status.eq("catch")
    d=g.loc[k,"norm_displacement"].abs()
    lo,hi=bound(g)
    return dict(days=n_days,alerts=len(g),alerts_day=len(g)/n_days,
                catches=int(k.sum()),lower=lo,upper=hi,catches_per100=100*k.sum()/max(1,len(g)),
                false=int(g.status.eq("no_crossing").sum()),
                false_day=g.status.eq("no_crossing").sum()/n_days,
                certainly_short=int(g.status.eq("definite_short_lead").sum()),
                duplicate=int(g.status.eq("duplicate").sum()),
                unresolved=int(g.status.isin(["missing_or_conflict","straddles_lead","straddles_end",
                                              "unresolved_timing"]).sum()),
                current=int((k&g.target_bucket.eq(0)).sum()),following=int((k&g.target_bucket.eq(1)).sum()),
                warning_displacement_q25=d.quantile(.25),warning_displacement_median=d.median(),
                warning_displacement_q75=d.quantile(.75),
                recall=k.sum()/total_ep if total_ep else np.nan)


def compare_bounds(alerts,arm,ref,selection):
    def only(a,b):
        idx=pd.MultiIndex.from_frame(a[KEY])
        return a[~idx.isin(pd.MultiIndex.from_frame(b[KEY]))]
    a=alerts[(alerts.arm==arm)&selection]
    b=alerts[(alerts.arm==ref)&selection]
    # At common selection clocks both arms can choose the identical key. The
    # deduplicated sets of proved/possible events give conservative bounds
    # regardless of overlapping alerts at adjacent times.
    alo,ahi=bound(a)
    blo,bhi=bound(b)
    return dict(arm=arm,comparator=ref,shared_alerts=len(a)-len(only(a,b)),
                observed=int(a.status.eq("catch").sum()-b.status.eq("catch").sum()),
                lower=alo-bhi,upper=ahi-blo)


def paired_blocks(dates,a,b):
    rows=[]
    for scope in ("all",*STAGES):
        ds=dates if scope=="all" else dates[dates.stage.eq(scope)]
        for band in ("all","interior","near"):
            metrics=[]
            for g in (a,b):
                use=g if band=="all" else g[g.band.eq(band)]
                h=use.assign(catch=use.status.eq("catch"),false=use.status.eq("no_crossing"))
                daily=h.groupby("day")[["catch","false"]].sum()
                metrics.append(ds.join(daily).fillna(0))
            diff=metrics[0][["catch","false"]].to_numpy()-metrics[1][["catch","false"]].to_numpy()
            for width in (3,7,14):
                rng=np.random.default_rng(20261206)
                pieces=[]
                for idx in ds.groupby("stage").indices.values():
                    n=len(idx)
                    take=(rng.integers(n,size=(1999,(n+width-1)//width))[...,None]+np.arange(width))%n
                    pieces.append(diff[np.asarray(idx)[take.reshape(1999,-1)[:,:n]]].sum(1))
                lo,hi=np.quantile(np.sum(pieces,axis=0)/len(ds),[.025,.975],axis=0)
                for i,k in enumerate(("catch","false")):
                    rows.append(dict(arm=a.arm.iloc[0],comparator=b.arm.iloc[0],policy=a.policy.iloc[0],
                                     scope=scope,band=band,metric=k+"_per_day",days=width,
                                     value=diff[:,i].mean(),low=lo[i],high=hi[i]))
    return rows


def conditional_differences(dates,alerts):
    # Crossing location is a property of a catch. False alarms have no
    # crossing bucket and are reported in the operating scorecard.
    rows=[]
    for arm,base in (("patterns","distance"),("energy","patterns")):
        pool=alerts[alerts.policy.eq("matched_clocks")]
        for stage in ("all",*STAGES):
            date=dates if stage=="all" else dates[dates.stage.eq(stage)]
            p=pool if stage=="all" else pool[pool.stage.eq(stage)]
            for band in BANDS:
                v=p[p.band.eq(band)]
                a=v[v.arm.eq(arm)]
                b=v[v.arm.eq(base)]
                for bucket in (0,1):
                    daily=[]
                    identified=[]
                    for g in (a,b):
                        caught=g[g.status.eq("catch")&g.target_bucket.eq(bucket)]
                        certain=g[g.certified_lower&g.target_bucket.eq(bucket)].episode.nunique()
                        possible=g.loc[g[f"possible{bucket}"].ge(0),f"possible{bucket}"].nunique()
                        identified.append((certain,possible))
                        daily.append(date.join(caught.groupby("day").size().rename("n")).n.fillna(0).to_numpy())
                    diff=daily[0]-daily[1]
                    for width in (3,7,14):
                        rng=np.random.default_rng(20261206)
                        pieces=[]
                        for idx in date.groupby("stage").indices.values():
                            n=len(idx)
                            take=(rng.integers(n,size=(1999,(n+width-1)//width))[...,None]+np.arange(width))%n
                            pieces.append(diff[np.asarray(idx)[take.reshape(1999,-1)[:,:n]]].sum(1))
                        lo,hi=np.quantile(np.sum(pieces,axis=0)/len(date),[.025,.975])
                        rows.append(dict(arm=arm,comparator=base,scope=stage,band=band,bucket=bucket,
                            block_days=width,observed=int(diff.sum()),gain_per_day=diff.mean(),low=lo,high=hi,
                            identified_lower=identified[0][0]-identified[1][1],
                            identified_upper=identified[0][1]-identified[1][0]))
    return rows


def extras(a,b,ref):
    points=[]
    extra=[]
    for g,h,direction in ((a,b,"added"),(b,a,"lost")):
        caught=g[g.status.eq("catch")]
        other=h[h.status.eq("catch")]
        unique=caught[~caught.episode.isin(other.episode)].copy()
        unique["change"]=direction
        points.append(unique)
        for stage in ("all",*STAGES):
            f=unique if stage=="all" else unique[unique.stage.eq(stage)]
            d=f.norm_displacement.abs()
            extra.append(dict(policy=g.policy.iloc[0],change=direction,scope=stage,
                  catches=len(f),interior=int(f.band.eq("interior").sum()),near=int(f.band.eq("near").sum()),
                  median_displacement=d.median(),q25=d.quantile(.25),q75=d.quantile(.75),
                  current=int(f.target_bucket.eq(0).sum()),following=int(f.target_bucket.eq(1).sum())))
    return pd.concat(points),extra


def examples(alerts,ref):
    g=alerts[alerts.policy.eq("matched_clocks")]
    pat=g[g.arm.eq("patterns")]
    base=g[g.arm.eq("distance")]
    unique=pat[pat.status.eq("catch")&~pat.episode.isin(base.loc[base.status.eq("catch"),"episode"])]
    def verified(f):
        return f[f.proved&f.status.eq("catch")]
    out=[]
    for name,pool in (
        ("interior_early",verified(unique[unique.band.eq("interior")&unique.target_bucket.eq(0)])),
        ("near_early",verified(pat[pat.band.eq("near")])),
        ("false_alarm",pat[pat.status.eq("no_crossing")])):
        if len(pool):
            out.append(pool.sort_values(KEY).head(1).assign(example=name))
    edges=pd.read_parquet(OUT/"miss-clock-scores.parquet")
    candidates=edges[edges.cadence.eq(1)&edges.above_but_outranked&edges.other_contract_alerted]
    caught=set(pd.read_parquet(OUT/"miss-ledger.parquet").query("cadence==1 and caught").episode)
    candidates=candidates.loc[~candidates.episode.isin(caught)]
    if len(candidates):
        v=candidates.sort_values(["rank","minute","origin"],ascending=[True,False,True]).head(1)
        v=v.merge(ref[ref.episode_start][["episode","cross_lo","cross_hi"]],on="episode",how="left")
        out.append(v.assign(example="suppressed_frozen"))
    cols=["example",*KEY,"stage","episode","band","norm_displacement","cross_lo","cross_hi",
          "target_bucket","status","rank","minute","top_asset","alerted_asset"]
    pd.concat(out,ignore_index=True).reindex(columns=cols).to_csv(OUT/"examples.csv",index=False)


def main():
    dev=pd.read_parquet(OUT/"predictions-tune.parquet")
    f=pd.concat([pd.read_parquet(OUT/f"predictions-{s}.parquet") for s in STAGES],ignore_index=True)
    ref=reference().query("stage!='tune'")
    r=ref[ref.episode_start]
    by_asset=ref.drop_duplicates("asset").set_index("asset").asset_name
    dates=f[["stage"]].assign(day=f.origin//DAY).drop_duplicates().set_index("day").sort_index()
    clocks=schedule(dates.index)
    day_n=dev.origin.floordiv(DAY).nunique()
    scored=[]
    receipts=[]
    for arm in ARMS:
        rank_dev=wins(dev,arm)
        rank_outer=wins(f,arm)
        ix=rank_outer.index[rank_outer.origin.isin(clocks)]
        scored.append(label_alerts(f.loc[ix]).assign(arm=arm,policy="matched_clocks"))
        for policy,cut,tie,n in calibration(rank_dev,dev.no_crossing,day_n):
            dec=selected(rank_dev,cut,tie)
            assert len(dec)==n
            receipts.append(dict(arm=arm,policy=policy,cut=cut,tie=tie,april_alerts=n,
                                 april_false=int(dev.loc[dec,"no_crossing"].sum())))
            g=label_alerts(f.loc[selected(rank_outer,cut,tie)])
            scored.append(g.assign(arm=arm,policy=policy))
    alerts=pd.concat(scored,ignore_index=True)
    fixed=alerts[alerts.policy.eq("matched_clocks")]
    c=fixed.groupby("arm").origin.agg(list)
    assert all(v==c.iloc[0] for v in c), "the identical preassigned clocks must be used"
    rows=[]
    cross=[]
    for (arm,policy),g in alerts.groupby(["arm","policy"]):
        def append(scope,x,d,n=None):
            rows.append(dict(arm=arm,policy=policy,scope=scope,**counts(x,d,n)))
        append("all",g,len(dates),len(r))
        for stage in STAGES:
            w=g[g.stage.eq(stage)]
            days=int(dates.stage.eq(stage).sum())
            append(stage,w,days,int(r.stage.eq(stage).sum()))
            for band in BANDS:
                v=w[w.band.eq(band)]
                append(stage+"/"+band,v,days)
                for bucket in (0,1):
                    q=v[v.status.eq("catch")&v.target_bucket.eq(bucket)]
                    cross.append(dict(arm=arm,policy=policy,stage=stage,band=band,target_bucket=bucket,
                                      catches=len(q)))
        if policy in ("matched_clocks","april_858"):
            for name in BANDS:
                append(name,g[g.band.eq(name)],len(dates))
            for v,name in ((True,"volatile"),(False,"quiet")):
                append(name,g[g.high_vol.eq(v)],len(dates))
            for a,name in by_asset.items():
                append(name.split(":")[-1],g[g.asset.eq(a)],len(dates),int(r.asset.eq(a).sum()))
    pd.DataFrame(conditional_differences(dates,alerts)).to_csv(OUT/"conditional-paired.csv",index=False)
    context=f.assign(identified=f.target.ge(0),positive=f.target.eq(1)).groupby(["stage","band"]).agg(
        eligible=("origin","size"),identified=("identified","sum"),positive=("positive","sum"))
    context.to_csv(OUT/"distance-support.csv")
    summary=pd.DataFrame(rows)
    summary.to_csv(OUT/"scorecard.csv",index=False)
    pd.DataFrame(cross).to_csv(OUT/"distance-by-window.csv",index=False)
    pd.DataFrame(receipts).to_csv(OUT/"calibration.csv",index=False)
    intervals=[]
    bounds=[]
    additional=[]
    tapes=[]
    for policy in POINTS:
        for arm,base in (("patterns","distance"),("energy","patterns"),("patterns","frozen")):
            sel=alerts.policy.eq(policy)
            a=alerts[sel&alerts.arm.eq(arm)]
            b=alerts[sel&alerts.arm.eq(base)]
            for scope in ("all",*STAGES):
                period=sel if scope=="all" else sel&alerts.stage.eq(scope)
                bounds.append(dict(policy=policy,scope=scope,**compare_bounds(alerts,arm,base,period)))
            if policy in ("matched_clocks","april_858"):
                intervals.extend(paired_blocks(dates,a,b))
        if policy in ("matched_clocks","april_false4","april_false8","april_false16","april_858"):
            sel=alerts.policy.eq(policy)
            tape,items=extras(alerts[sel&alerts.arm.eq("patterns")],alerts[sel&alerts.arm.eq("distance")],ref)
            tapes.append(tape)
            additional.extend(items)
    pd.DataFrame(intervals).to_csv(OUT/"paired-calendar.csv",index=False)
    pd.DataFrame(bounds).to_csv(OUT/"identification-bounds.csv",index=False)
    pd.DataFrame(additional).to_csv(OUT/"extra-catch-displacement.csv",index=False)
    pd.concat(tapes,ignore_index=True).to_parquet(OUT/"changed-catches.parquet",index=False,compression="zstd")
    alerts.to_parquet(OUT/"alert-ledger.parquet",index=False,compression="zstd")
    examples(alerts,ref)
    print(f"Scored {len(alerts):,} alerts over causal ranking and April operating points",flush=True)


if __name__=="__main__":
    main()
