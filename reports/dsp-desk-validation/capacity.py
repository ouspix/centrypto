"""Replay a one-alert cross-asset budget and adjudicate historical lead times."""
import gzip
import json
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from desk_common import OUT,RT,ZIP,ROOT,MIN,DAY,csv,pq,sha,accepted,intervals,replay
from alert import calibrate
from history import load_panel

ARMS=("incumbent","timing")
NO_HIT=1<<5
RAW=RT/"offline-20261202/economics/raw"
CUT=json.loads((RT/"five-minute-14/splits.json").read_text())["partitions"]
CASE=ROOT/"reports/dsp-offline-2026-12-02/economics/cases.csv"


def key_hash(f):
    return pd.util.hash_pandas_object(f[["origin"]],index=False,hash_key="desk_capacity_01").to_numpy()


def april(p):
    ids=np.load(RT/"five-minute-14/indices.npz")
    labels=np.load(ZIP/"path-risk/outcomes.npz")
    data=np.load(ZIP/"tabular.npy",mmap_mode="r")
    vol=np.load(ZIP/"vol.npy",mmap_mode="r")
    y=labels["barrier"]
    clock=labels["receipts"][:,:,1]
    ix=ids["train"]
    mask=p["active"][ix]&(y[ix]>0)&(clock[ix]>0)&(clock[ix]<CUT["train"]["end_ms"])
    model=HistGradientBoostingClassifier(max_iter=40,max_leaf_nodes=15,min_samples_leaf=100,
                   early_stopping=False,random_state=7).fit(data[ix][mask].astype("float32"),y[ix][mask])
    np.testing.assert_array_equal(model.classes_,np.arange(1,7))
    ix=ids["tune"]
    mask=p["active"][ix]&(y[ix]>0)&(clock[ix]>0)&(clock[ix]<CUT["tune"]["end_ms"])
    width=np.load(ZIP/"predictions/current/tune.npz")["risk"][:,:,0]
    edges,cdf=calibrate((width/vol[ix])[mask],y[ix][mask])
    active=p["active"][ix]
    span=np.broadcast_to(p["origin"][ix,None],active.shape)
    coin=np.broadcast_to(np.arange(active.shape[1]),active.shape)
    a0=cdf[np.searchsorted(edges,(width/vol[ix])[active])]
    a1=model.predict_proba(data[ix][active].astype("float32")).cumsum(1)[:,:5]
    return pd.DataFrame(dict(origin=span[active],asset=coin[active],incumbent=a0[:,4]-a0[:,0],timing=a1[:,4]-a1[:,0]))


def winners(f,arm):
    return (f.sort_values(["origin",arm,"asset"],ascending=[True,False,True])
             .drop_duplicates("origin").loc[:,["origin","asset",arm]].copy())


def budget(dev,outer):
    dev=dev[dev.origin+5*MIN<CUT["tune"]["end_ms"]]
    clocks=outer.stage.map({k:x["end_ms"] for k,x in CUT.items()})
    outer=outer.copy()
    outer["capacity_mature"]=outer.origin.add(5*MIN)<clocks
    fit=[]
    for arm in ARMS:
        tune=winners(dev,arm)
        tune["tie"]=key_hash(tune)
        rank=tune.sort_values([arm,"tie"],ascending=[False,False])
        count=int(.10*len(rank))
        key=rank.index[count-1]
        cut=float(rank.at[key,arm])
        tie=int(rank.at[key,"tie"])
        fitted=(tune[arm]>cut)|((tune[arm]==cut)&(tune.tie>=tie))
        assert int(fitted.sum())==count
        w=winners(outer.loc[outer.capacity_mature],arm)
        h=key_hash(w)
        choose=(w[arm]>cut)|((w[arm]==cut)&(h>=tie))
        outer[arm+"_capacity"]=outer.index.isin(w.index[choose])
        assert outer.loc[outer[arm+"_capacity"]].origin.is_unique
        fit.append(dict(arm=arm,april_slots=len(tune),april_eligible_rows=len(dev),april_issued=count,
                        forecast_min=cut,equality_time_hash=tie,eval_slots=len(w),eval_issued=int(choose.sum())))
    csv("capacity-calibration",pd.DataFrame(fit))
    return outer


def trade_windows(coins):
    data={}
    evidence=[]
    cases=pd.read_csv(CASE)
    for origin,g in cases.groupby("origin"):
        rec=json.loads((RAW/f"sqd-{origin}.json").read_text())
        file=RAW/f"sqd-{origin}.ndjson.gz"
        assert sha(file)==rec["sha256"]
        clock=[]
        trades=[]
        with gzip.open(file,"rt") as s:
            for line in s:
                b=json.loads(line)
                tm=int(b["header"]["timestamp"])
                clock.append((int(b["header"]["number"]),tm))
                for fill in b.get("fills",()):
                    if fill["crossed"] and origin<=tm<origin+5*MIN:
                        assert tm==int(fill["time"])
                        trades.append((fill["coin"],tm,float(fill["px"]),fill["tid"]))
        time=pd.DataFrame(trades,columns=["symbol","timestamp","price","tid"])
        h,c=np.asarray(clock).T
        assert (np.diff(h)==1).all() and (np.diff(c)>=0).all() and c[0]<origin and c[-1]>=origin+5*MIN
        for row in g.itertuples():
            v=time[time.symbol.eq(row.symbol)]
            assert v.tid.is_unique and len(v)==row.fills_5m
            j=coins.index("hyperliquid:mainnet:perp:"+row.symbol)
            good=bool(row.verified_ohlcv_and_count)
            # August has three matching trade archives but no independent official total.
            # Only independently matched total-count November windows prove absence of a print.
            if good:
                assert row.official_5m_trade_count==len(v)
                data[(int(origin),j)]=(v.timestamp.to_numpy(),v.price.to_numpy())
            evidence.append(dict(origin=origin,asset=j,coin=row.symbol,events=len(v),admissible=good,
                                 source_sha256=rec["sha256"],first_block_ms=int(c[0]),last_block_ms=int(c[-1]),
                                 checked_with="archived official 5m OHLC, volume and trade count" if good else
                                 "cross-archive corroboration, official total unavailable"))
    csv("alert-trade-sources",pd.DataFrame(evidence))
    return data


def possible_first(hit,clear,whole_hit,whole_clear):
    can=hit.copy()
    miss=clear.copy()
    can[whole_clear]=False
    miss[whole_clear]=True
    before=np.column_stack([np.ones(len(can),bool),np.logical_and.accumulate(miss,axis=1)[:,:4]])
    values=(can&before).dot(1<<np.arange(5))
    values=np.bitwise_or(values,np.where(miss.all(1)&~whole_hit,NO_HIT,0))
    return values.astype("int16")


def label(frame,p,t0,x,a,trades):
    o=frame.origin.to_numpy()
    j=frame.asset.to_numpy(dtype=int)
    stage=frame.stage.map({k:info["end_ms"] for k,info in CUT.items()}).to_numpy()
    minute=(o-t0)//MIN
    bucket=minute//5
    i=minute[:,None]+np.arange(5)
    past=a["close"][bucket-1,j].copy()
    old_clock=a["available_at"][bucket-1,j]
    old_anchor=np.isfinite(past)&(old_clock>0)&(old_clock<=o+1000)&(bucket>0)
    recovered=(~old_anchor)&(minute>0)&(x["available_at"][minute-1,j]>0)&(x["available_at"][minute-1,j]<=o+1000)&np.isfinite(x["close"][minute-1,j])
    past[recovered]=x["close"][minute[recovered]-1,j[recovered]]
    clock=x["available_at"][i,j[:,None]]
    available=(clock>0)&(clock<stage[:,None])
    v=np.load(ZIP/"vol.npy",mmap_mode="r")
    ptr=np.searchsorted(p["origin"],o)
    np.testing.assert_array_equal(p["origin"][ptr],o)
    width=v[ptr,j]
    anchor=(old_anchor|recovered)&np.isfinite(width)&(width>0)
    with np.errstate(divide="ignore",invalid="ignore"):
        partial=np.maximum(np.log(x["high"][i,j[:,None]]/past[:,None]),np.log(past[:,None]/x["low"][i,j[:,None]]))*1e4
        whole=np.maximum(np.log(a["high"][bucket,j]/past),np.log(past/a["low"][bucket,j]))*1e4
    known_hit=available&anchor[:,None]&(partial>=width[:,None])
    known_clear=available&anchor[:,None]&(partial<width[:,None])
    whole_proven=a["official"][bucket,j]&(a["available_at"][bucket,j]>0)&(a["available_at"][bucket,j]<stage)&anchor
    valid_horizon=o+5*MIN<stage
    whole_proven&=valid_horizon
    candidate_whole_hit=whole_proven&(whole>=width)
    candidate_whole_clear=whole_proven&(whole<width)
    whole_conflict=(candidate_whole_clear&known_hit.any(axis=1))|(candidate_whole_hit&known_clear.all(1))
    first=possible_first(~known_clear,~known_hit,candidate_whole_hit&~whole_conflict,candidate_whole_clear&~whole_conflict)

    orig=frame.hit_minute.to_numpy()
    verified=(orig>0)&valid_horizon
    original_bit=np.where(verified,1<<np.maximum(0,orig-1),0)
    native_conflict=verified&((first&original_bit)==0)
    # Archived verified native whole paths are an independent outcome source.
    # Preserve them when compatible and retain both possibilities on a source conflict.
    first[verified&~native_conflict]=original_bit[verified&~native_conflict]
    first[native_conflict]|=original_bit[native_conflict]
    first[~valid_horizon]=63
    proof=np.full(len(frame),-1,dtype=np.int64)
    trade_used=np.zeros(len(frame),bool)
    trade_conflict=np.zeros(len(frame),bool)
    for idx,(t,c) in enumerate(zip(o,j)):
        if not (anchor[idx] and valid_horizon[idx]):
            continue
        tape=trades.get((int(t),int(c)))
        if tape is None:
            continue
        tm,prices=tape
        observed=abs(np.log(prices/past[idx]))*1e4>=width[idx]
        exact=int(tm[np.flatnonzero(observed)[0]]) if observed.any() else -1
        position=(exact-t)//MIN if exact>=0 else 5
        bit=1<<position
        if not first[idx]&bit:
            trade_conflict[idx]=True
            first[idx]|=bit
            continue
        first[idx]=bit
        proof[idx]=exact
        trade_used[idx]=True
    assert (first>0).all()
    z=frame.copy()
    z["decision_ms"]=o+1000
    z["known_1m_count"]=available.sum(1)
    z["anchor_path"]=np.select([old_anchor,recovered],["frozen_previous_bar","native_final_minute"],default="unavailable")
    z["verified_aggregate"]=whole_proven&~whole_conflict
    z["native_original_conflict"]=native_conflict
    z["aggregate_conflict"]=whole_conflict
    z["trade_conflict"]=trade_conflict
    z["exact_trade_window"]=trade_used
    z["first_trade_hit_ms"]=proof
    z["first_hit_mask"]=first
    z["outcome_horizon_mature"]=valid_horizon
    return z


def adjudicate(f,delay):
    first=f.first_hit_mask.to_numpy()
    # With one second decision allowance the threshold bisects minute 2,
    # and bisects minute 3 in the extra-minute delay sensitivity.
    ambiguous=1+delay
    early=(1<<ambiguous)-1
    boundary=1<<ambiguous
    later=(NO_HIT-1)^(early|boundary)
    can_early=(first&(early|boundary))!=0
    can_catch=(first&(later|boundary))!=0
    can_none=(first&NO_HIT)!=0
    exact=f.exact_trade_window.to_numpy()
    event=f.first_trade_hit_ms.to_numpy()
    at=f.decision_ms.to_numpy()+(1+delay)*MIN
    can_early[exact]=((event>=0)&(event<at))[exact]
    can_catch[exact]=(event>=at)[exact]
    can_none[exact]=(event<0)[exact]
    lower=can_catch&~can_early&~can_none
    upper=can_catch
    assert (lower<=upper).all()
    return f.assign(catch_low=lower,catch_high=upper,definite_late=can_early&~can_catch&~can_none,
                    definite_no_hit=can_none&~can_early&~can_catch)


def annotate_episodes(f,mode):
    chosen=f[[k+"_"+mode for k in ARMS]].any(axis=1)
    z=f.loc[chosen].copy()
    time=np.sort(z.origin.unique())
    root=time[0]
    prior=time[0]
    groups={}
    for t in time:
        if t-prior>15*MIN or t-root>=60*MIN or t//DAY!=root//DAY:
            root=t
        groups[t]=root
        prior=t
    z["episode"]=z.origin.map(groups)
    return z


def detailed(f,p):
    metrics=[]; bounds=[]; epi=[]; disputed=[]
    old=f.matched_before_unknown & (f.incumbent_matched!=f.timing_matched)
    assert int((old&f.incumbent_matched).sum())==1985
    assert int((old&f.timing_matched).sum())==878
    for mode in ("capacity","matched"):
        source=annotate_episodes(f,mode)
        for delay in (0,1):
            z=adjudicate(source,delay)
            delta=z["timing_"+mode].astype(int)-z["incumbent_"+mode].astype(int)
            z["diff_low"]=np.where(delta>0,z.catch_low,np.where(delta<0,-z.catch_high.astype(int),0))
            z["diff_high"]=np.where(delta>0,z.catch_high,np.where(delta<0,-z.catch_low.astype(int),0))
            z["diff_verified"]=delta*z.catch_low
            for scope,g in [("all",z),*list(z.groupby("stage"))]:
                days=f.day.nunique() if scope=="all" else f.loc[f.stage.eq(scope),"day"].nunique()
                if mode=="matched":
                    r=g[g.matched_before_unknown&(g.incumbent_matched!=g.timing_matched)]
                    for arm in ARMS:
                        s=r[r[arm+"_matched"]]
                        disputed.append(dict(scope=scope,delay=delay,arm=arm,original_disputed_unknown=len(s),
                                    resolved_catch=int(s.catch_low.sum()),resolved_no=int((~s.catch_high).sum()),
                                    still_unresolved=int((s.catch_high&~s.catch_low).sum()),native_aggregate_rows=int(s.verified_aggregate.sum()),
                                    verified_trade_windows=int(s.exact_trade_window.sum())))
                bounds.append(dict(mode=mode,scope=scope,delay=delay,days=days,
                            episodes=g.episode.nunique(),cancelled=int((g["incumbent_"+mode]&g["timing_"+mode]).sum()),
                            verified_catch_difference=int(g.diff_verified.sum()),lower=int(g.diff_low.sum()),upper=int(g.diff_high.sum())))
                for arm in ARMS:
                    v=g[g[arm+"_"+mode]]
                    def metrics_row(q,scope,scope_days,asset="all"):
                        n=len(q)
                        n0=int(q.catch_low.sum())
                        n1=int(q.catch_high.sum())
                        old_touch=q.hit_minute.between(2,5)
                        return dict(mode=mode,scope=scope,delay=delay,arm=arm,asset=asset,issued=n,
                             catches=n0,possible_catches=n1,catch_per_100=100*n0/max(1,n),
                             catch_high_per_100=100*n1/max(1,n),zero_touch=int(q.definite_no_hit.sum()),
                             late=int(q.definite_late.sum()),unknown=n1-n0,
                             no_timely_per_day=(n-n1)/scope_days,late_per_day=q.definite_late.sum()/scope_days,
                             alerts_per_day=n/scope_days,known_minute2to5=int(old_touch.sum()),days=scope_days,
                             episodes=q.episode.nunique())
                    metrics.append(metrics_row(v,scope,days))
                    for asset,h in v.groupby("asset"):
                        metrics.append(metrics_row(h,scope,days,p["coins"][int(asset)].split(":")[-1]))
                if scope=="all":
                    for i,h in g.groupby("episode"):
                        row=dict(mode=mode,delay=delay,episode=int(i),assets=h.asset.nunique(),
                             origin_count=h.origin.nunique(),common_selections=int((h["incumbent_"+mode]&h["timing_"+mode]).sum()),
                             lower=h.diff_low.sum(),upper=h.diff_high.sum(),verified=h.diff_verified.sum())
                        for arm in ARMS:
                            k=h[h[arm+"_"+mode]]
                            row[arm+"_issued"]=len(k)
                            row[arm+"_caught"]=int(k.catch_low.sum())
                        epi.append(row)
    csv("alert-capacity-results",pd.DataFrame(metrics))
    csv("alert-catch-bounds",pd.DataFrame(bounds))
    csv("legacy-disputed-resolution",pd.DataFrame(disputed))
    pq(pd.DataFrame(epi),OUT/"alert-episodes.parquet")
    summary=[]
    episodes=pd.DataFrame(epi)
    for (mode,delay),g in episodes.groupby(["mode","delay"]):
        day=g.episode//DAY
        counts=g.groupby(day).agg(**{k:(k,"sum") for k in ("verified","lower","upper")})
        filled=counts.reindex(np.arange(day.min(),day.max()+1),fill_value=0)
        for k in ("verified","lower","upper"):
            for ci in intervals(filled[k],np.ones(len(filled))):
                summary.append(dict(mode=mode,delay=delay,measure=k,per_day=True,**ci))
        for arm in ARMS:
            catches=g[arm+"_caught"]
            summary.append(dict(mode=mode,delay=delay,measure=arm+"_top10_episode_share",per_day=False,
                         value=catches.nlargest(10).sum()/max(1,catches.sum()),total_episodes=len(g),
                         simultaneous_multi_asset=int((g.assets>1).sum())))
    csv("alert-episode-summary",pd.DataFrame(summary))


def main():
    p=load_panel()
    dev=april(p)
    pq(dev,OUT/"alert-april-scores.parquet")
    outer=pd.read_parquet(accepted("risk-alert-opportunities.parquet"))
    f=budget(dev,outer)
    f["matched_before_unknown"]=f.hit_minute.lt(0)
    # Decode outcomes only after the actual budget decisions are fixed.
    chosen=f.loc[f[[arm+"_"+policy for arm in ARMS for policy in ("capacity","matched")]].any(axis=1)].copy()
    t0,x,a=replay.tape(p)
    z=label(chosen,p,t0,x,a,trade_windows(p["coins"]))
    all_=f.merge(z[["origin","asset","decision_ms","known_1m_count","anchor_path","verified_aggregate","native_original_conflict",
                   "aggregate_conflict","trade_conflict","exact_trade_window","first_trade_hit_ms","first_hit_mask","outcome_horizon_mature"]],
                 on=["origin","asset"],how="left",validate="one_to_one")
    # Keep the full eligible denominator and never assign a first-hit status
    # to a row the study did not adjudicate.
    pq(f,OUT/"alert-fixed-decisions.parquet")
    for delay in (0,1):
        keys=["origin","asset","catch_low","catch_high","definite_late","definite_no_hit"]
        z=z.merge(adjudicate(z,delay)[keys].rename(columns={k:k+str(delay) for k in keys[2:]}),
                  on=["origin","asset"],validate="one_to_one")
    pq(z,OUT/"alert-native-adjudication.parquet")
    # Unselected rows contribute only the day denominator.
    for col in ("first_hit_mask","first_trade_hit_ms","decision_ms"):
        all_[col]=all_[col].fillna(0).astype("int64")
    all_["exact_trade_window"]=all_.exact_trade_window.eq(True)
    detailed(all_,p)


if __name__=="__main__":
    main()
