"""One-minute causal inputs on a fixed historical movement catalog."""
import json
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"dsp-movement-detection"))
from benchmark import OUT as PRIOR, RT, MIN, DAY, CUTOFF, capacity, digest, panel_and_labels, verified_trades
from catalog import make_stage, episodes


OUT = RT/"movement-detection-1m"
ARMS=("minute","five_minute","recent_minute","multiscale_minute")
STAGES=("tune","confirmation","reserve")


def verified_inputs():
    manifest=json.loads((HERE.parent/"dsp-movement-detection/ARTIFACTS.json").read_text())["members"]
    facts=json.loads((HERE.parent/"dsp-movement-detection/evidence/input-verification.json").read_text())
    root=HERE.parents[1]
    inputs={k:v for k,v in facts.items() if not any(w in k for w in (
        "five-intrabar-predictions","tabular.npy","path-risk/scores","current/","forecasts-",
        "alert-april","alert-fixed","alert-native-adjudication","risk-alert-opportunities"))}
    for path in (PRIOR/"event-opportunities.parquet",PRIOR/"confirmation-ledger.parquet"):
        name=str(path.relative_to(root))
        inputs[name]=manifest[name]
    for name,value in inputs.items():
        p=root/name
        assert p.stat().st_size==value["bytes"] and digest(p)==value["sha256"],name
    (OUT/"input-verification.json").write_text(json.dumps(inputs,indent=2)+"\n")
    print(f"Verified {len(inputs)} historical members",flush=True)


def rolling(v,n):
    s=np.cumsum(v,axis=0,dtype="float64")
    s[n:]-=s[:-n].copy()
    return s


def native_features(t0,x):
    time=t0+np.arange(x["close"].shape[0])*MIN
    seen=(x["available_at"]>0)&(x["available_at"]<=time[:,None]+MIN+1000)&np.isfinite(x["close"])
    log=np.full(seen.shape,np.nan,dtype="float32")
    np.log(x["close"],out=log,where=seen)
    returns=np.zeros_like(log)
    np.subtract(log[1:],log[:-1],out=returns[1:])
    returns*=10000
    known=np.isfinite(returns)
    known[0]=False
    zero=np.where(known,returns,0.)
    absret=np.abs(zero)
    static={}
    for n in (5,15,60,360):
        count=rolling(known,n)
        required=count>=.8*n
        required[:n-1]=False
        value=rolling(absret,n)/np.maximum(count,1)
        if n!=360:
            static[f"abs{n}"]=np.where(required,value,np.nan).astype("float32")
        if n!=5:
            energy=rolling(zero**2,n)/np.maximum(count,1)
            static[f"en{n}"]=np.where(required,np.log1p(energy),np.nan).astype("float32")
            static[f"mag{n}"]=np.where(required,np.log1p(value),np.nan).astype("float32")
            static[f"support{n}"]=required
    last_range=np.full(seen.shape,np.nan,np.float32)
    np.divide(x["high"],x["low"],out=last_range,where=seen)
    np.log(last_range,out=last_range)
    last_range*=10000
    return log,static,last_range


def columns(t0, x, native, f):
    log,values,width=native
    a=f.asset.to_numpy(dtype=int)
    last=(f.origin.to_numpy()-t0)//MIN-1
    assert (last>=15).all()
    v=log[last,a]
    feature_set=[f.asset.to_numpy(), f.offset.to_numpy(), width[last,a],
                 1e4*(v-np.log(f.anchor_price.to_numpy()))]
    feature_set += [1e4*(v-log[last-n,a]) for n in (1,3,5,15)]
    feature_set += [values[f"abs{n}"][last,a] for n in (5,15,60)]
    feature_set += [values[f"support{n}"][last,a] for n in (15,60,360)]
    simple=np.column_stack(feature_set).astype("float32")
    for n in (15,60,360):
        feature_set.extend(values[f"{d}{n}"][last,a] for d in ("en","mag"))
    energy=np.column_stack(feature_set).astype("float32")
    recent=np.where(np.isfinite(simple[:,10]),simple[:,10],simple[:,8])
    return simple,energy,recent


def attach_targets(frame,reference,t0):
    """Match a minute warning window against at most two adjacent frozen buckets."""
    ref=reference.copy()
    ref["reference_key"]=((ref.origin-t0)//(5*MIN))*14+ref.asset
    ref=ref.set_index("reference_key",verify_integrity=True)
    t=frame.origin.to_numpy()
    key=((t-t0)//(5*MIN))*14+frame.asset.to_numpy()
    anchor=ref.anchor_price.reindex(key).to_numpy()
    frame["anchor_price"]=anchor
    start=t+1000
    early=start+MIN
    end=t+5*MIN
    miss=np.ones(len(frame),bool)
    ep=np.zeros(len(frame),np.int32)
    lo=np.full(len(frame),-1,dtype=np.int64)
    hi=lo.copy()
    proved=np.zeros(len(frame),bool)
    late=proved.copy()
    repeat=proved.copy()
    maybe=proved.copy()
    for b in (0,1):
        ids=key+14*b
        r=ref.reindex(ids)
        rlo=r.cross_lo.fillna(-1).to_numpy(np.int64)
        rhi=r.cross_hi.fillna(-1).to_numpy(np.int64)
        state=r.status.to_numpy()
        overlaps=(rhi>=start)&(rlo<end)&(rlo>=0)
        in_span=overlaps&(rlo>=start)&(rhi<end)
        may_cross=r.possible_episode_start.eq(True).to_numpy()&(rhi>=early)&(rlo<end)&(rlo>=0)
        hit=r.episode_start.eq(True).to_numpy()&in_span&(rlo>=early)
        assert not (hit&(ep>0)).any()
        ep[hit]=r.loc[hit,"episode"].astype(int)
        lo[hit]=rlo[hit]
        hi[hit]=rhi[hit]
        proved |= hit&r.proved_episode_start.eq(True).to_numpy()
        late |= r.episode_start.eq(True).to_numpy()&in_span&(rhi<early)
        repeat |= (state=="hit")&in_span&~r.episode_start.eq(True).to_numpy()
        maybe |= may_cross
        miss &= ~overlaps
        frame[f"possible{b}"]=np.where(may_cross,ids,-1)
    frame["episode"]=ep
    frame["cross_lo"]=lo
    frame["cross_hi"]=hi
    frame["proved"]=proved
    frame["false"]=miss
    frame["known_late"]=late
    frame["known_repeat"]=repeat
    frame["target"]=np.select([proved,~maybe],[1,0],default=-1).astype("int8")
    return frame


def opportunity(t0,p,splits,reference,native,stage):
    ix=splits[stage]
    start=p["origin"][ix]
    cut=min(CUTOFF,capacity.CUT[stage]["end_ms"])
    grid=start[:,None]+np.arange(5)*MIN
    active=np.repeat(p["active"][ix,None,:],5,axis=1)&(grid+5*MIN<cut)[:,:,None]
    r,o,a=np.where(active)
    t=grid[r,o]
    now_idx=(t-t0)//MIN-1
    log,_,_=native
    latest=max(0,15)
    available=(now_idx>=latest)&np.isfinite(log[now_idx,a])&np.isfinite(log[now_idx-1,a])
    f=pd.DataFrame(dict(origin=t[available],asset=a[available].astype("int8"),offset=o[available],
                        stage=stage))
    f=attach_targets(f,reference,t0)
    f=f.loc[f.anchor_price.notna()].reset_index(drop=True)
    counts=dict(stage=stage,active_mature=len(t),timely_latest_pair=int(available.sum()),
                eligible=len(f),positive=int(f.target.eq(1).sum()),negative=int(f.target.eq(0).sum()),
                unresolved=int(f.target.eq(-1).sum()),five_minute_clocks=int(f[f.offset.eq(0)].origin.nunique()))
    print(counts,flush=True)
    return f,counts


def fit_and_replay():
    start=time.monotonic()
    p,splits,y,known=panel_and_labels()
    source=capacity.replay.tape(p)
    t0,x,a=source
    native=native_features(t0,x)
    raw,_,_=make_stage(p,splits,y,known,source,verified_trades(),"train",np.full(14,np.inf))
    train,_=episodes(raw)
    f,receipt=opportunity(t0,p,splits,train,native,"train")
    good=np.flatnonzero(f.target.ge(0))
    rng=np.random.default_rng(20261206)
    ids=np.sort(rng.choice(good,size=min(180_000,len(good)),replace=False))
    simple,extra,_=columns(t0,x,native,f.iloc[ids])
    target=f.target.to_numpy()[ids]
    models=[HistGradientBoostingClassifier(max_iter=40,max_leaf_nodes=15,min_samples_leaf=100,
           early_stopping=False,random_state=7).fit(design,target) for design in (simple,extra)]
    registr=dict(fitting_rows=len(ids),fitting_positive=int(target.sum()))
    ref=pd.read_parquet(PRIOR/"event-opportunities.parquet")
    counts=[receipt]
    for stage in STAGES:
        f,info=opportunity(t0,p,splits,ref[ref.stage.eq(stage)],native,stage)
        counts.append(info)
        for cols in np.array_split(np.arange(len(f)), 1+len(f)//150_000):
            base,enhanced,recent=columns(t0,x,native,f.iloc[cols])
            f.loc[cols,"minute"]=models[0].predict_proba(base)[:,1]
            f.loc[cols,"multiscale_minute"]=models[1].predict_proba(enhanced)[:,1]
            f.loc[cols,"recent_minute"]=recent
        f.drop(columns=["anchor_price"]).to_parquet(OUT/f"predictions-{stage}.parquet",
                                                   index=False,compression="zstd")
    pd.DataFrame(counts).to_csv(OUT/"coverage.csv",index=False)
    (OUT/"run.json").write_text(json.dumps(dict(**registr,seconds=time.monotonic()-start),indent=2)+"\n")


if __name__=="__main__":
    OUT.mkdir(exist_ok=True,parents=True)
    verified_inputs()
    fit_and_replay()
