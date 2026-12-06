"""Fit matched distance, price/activity and energy arms on the historical clock."""
import json
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from study_common import (OUT,PRIOR,MIN,PERIOD,STAGES,KEY,reference,one,capacity,
                          key_of,audit)
from catalog import make_stage, episodes

ARMS=("distance","patterns","energy","frozen")


def history_state(x,minute_ix,asset,clock,anchor,width,elapsed):
    """0 unknown, 1 clear, 2 crossed. A partial path can prove a crossing."""
    known=np.isfinite(anchor)&np.isfinite(width)&(width>0)
    complete=known.copy()
    hit=np.zeros(len(clock),bool)
    up=anchor*np.exp(width/10000)
    down=anchor*np.exp(-width/10000)
    for k in range(5):
        i=minute_ix+k
        requires=k<elapsed
        receipt=x["available_at"][i,asset]
        higher=x["high"][i,asset]
        lower=x["low"][i,asset]
        received=(receipt>0)&(receipt<=clock)&np.isfinite(higher)&np.isfinite(lower)
        hit |= known&requires&received&((higher>=up)|(lower<=down))
        complete &= ~requires|received
    return np.select([hit,complete],[2,1],default=0).astype("int8")


def feature_matrices(f,meta,t0,x,native):
    log,_,_=native
    t=f.origin.to_numpy()
    a=f.asset.to_numpy(dtype=int)
    parent=t//PERIOD*PERIOD
    p=key_of(parent,a)
    prev=meta.reindex(p-14)
    now=meta.reindex(p)
    anchor=now.anchor_price.to_numpy()
    width=now.band_bp.to_numpy()
    offset=f.offset.to_numpy()
    assert np.isfinite(anchor).all() and (width>0).all()
    px=x["close"][(t-t0)//MIN-1,a]
    displacement=10000*np.log(px/anchor)/width
    ix=(parent-t0)//MIN
    seen=history_state(x,ix,a,t+1000,anchor,width,offset)
    earlier=history_state(x,ix-5,a,t+1000,prev.anchor_price.to_numpy(),
                          prev.band_bp.to_numpy(),np.full(len(a),5))
    d=np.column_stack((a,offset,width,1-displacement,1+displacement,seen,earlier)).astype("float32")
    price,energy,_=one.columns(t0,x,native,f.assign(anchor_price=anchor))
    # Distance already provides identity, minute and anchor displacement.
    pa=price[:,[2,4,5,6,7,8,9,10]]
    rich=np.column_stack((d,pa))
    extra=np.column_stack((rich,price[:,11:14],energy[:,14:]))
    receipt=dict(norm_displacement=displacement, width_bp=width, decision_price=px,
                 current_cross_state=seen, previous_cross_state=earlier,
                 high_vol=now.high_vol.eq(True).to_numpy())
    return (d,rich,extra),receipt


def anchor_metadata(ref):
    # The feature reader accepts only origin identity, predecision anchor, band and regime.
    return ref[["anchor_price","band_bp","high_vol"]].set_index(
        key_of(ref.origin,ref.asset),verify_integrity=True)


def batches(f, length=150_000):
    for start in range(0,len(f),length):
        yield f.iloc[start:start+length]


def fit():
    start=time.monotonic()
    p,ids,y,known=one.panel_and_labels()
    source=capacity.replay.tape(p)
    t0,x,a=source
    native=one.native_features(t0,x)
    raw,_,_=make_stage(p,ids,y,known,source,{},"train",np.full(14,np.inf))
    train,_=episodes(raw)
    f,_=one.opportunity(t0,p,ids,train,native,"train")
    f=f.drop(columns=["target","episode","proved","known_late","known_repeat","false",
                      "possible0","possible1","cross_lo","cross_hi"])
    audited=[]
    for part in batches(f):
        z=audit(part,train,p,"train")
        audited.append(z.target)
    targets=pd.concat(audited).to_numpy()
    known_fit=np.flatnonzero(targets>=0)
    chosen=np.sort(np.random.default_rng(20261206).choice(known_fit,180_000,replace=False))
    matrices,_=feature_matrices(f.iloc[chosen],anchor_metadata(train),t0,x,native)
    models=[HistGradientBoostingClassifier(max_iter=40,max_leaf_nodes=15,min_samples_leaf=100,
                   early_stopping=False,random_state=7).fit(design,targets[chosen]) for design in matrices]
    print(f"Matched fit: {len(chosen):,} rows and {int(targets[chosen].sum()):,} positive labels",flush=True)
    ref=reference()
    full_meta=anchor_metadata(ref)
    coverage=[]
    audit_transitions=[]
    for stage in ("tune",*STAGES):
        old=pd.read_parquet(PRIOR/f"predictions-{stage}.parquet",
                            columns=KEY+["offset","stage","minute","target"])
        before=old.pop("target").to_numpy()
        r=ref[ref.stage.eq(stage)]
        out=[]
        for part in batches(old):
            views,evidence=feature_matrices(part,full_meta,t0,x,native)
            labels=audit(part,r,p,stage)
            g=part.join(labels).rename(columns={"minute":"frozen"})
            for name,m,view in zip(ARMS,models,views):
                g[name]=m.predict_proba(view)[:,1]
            g=g.assign(**evidence)
            out.append(g)
        merged=pd.concat(out,ignore_index=True)
        if stage=="tune":
            d=abs(merged.norm_displacement)
            basis=d[d.lt(1)]
            far=min(.50,float(basis.quantile(.40)))
            near=max(.75,float(basis.quantile(.75)))
            dev=dict(development_inside=len(basis),far=far,near=near,
                     apr_band_counts=dict(inside=int(d.le(far).sum()),middle=int(d.gt(far).sum()-d.ge(near).sum()),
                                         near=int((d.ge(near)&d.lt(1)).sum()),outside=int(d.ge(1).sum())))
            (OUT/"distance-bands.json").write_text(json.dumps(dev,indent=2)+"\n")
        d=abs(merged.norm_displacement)
        merged["band"]=np.select([d.le(far),d.ge(1),d.ge(near)],
                                 ["interior","outside","near"],default="middle")
        coverage.append(dict(stage=stage,rows=len(merged),eligible_clock=merged.origin.nunique(),
                             positive=int(merged.target.eq(1).sum()),negative=int(merged.target.eq(0).sum()),
                             unknown=int(merged.target.eq(-1).sum())))
        revised=merged.target.to_numpy()
        disagree=before!=revised
        if disagree.any():
            d=merged.loc[disagree,["bucket0","bucket1","target"]].copy()
            d["legacy_target"]=before[disagree]
            for (p0,p1,x0,x1),count in d.groupby(["bucket0","bucket1","legacy_target","target"]).size().items():
                audit_transitions.append(dict(stage=stage,bucket0=p0,bucket1=p1,legacy=x0,audited=x1,rows=count))
        merged.to_parquet(OUT/f"predictions-{stage}.parquet",index=False,compression="zstd")
        print(stage,len(merged),flush=True)
    pd.DataFrame(coverage).to_csv(OUT/"feature-coverage.csv",index=False)
    from study_common import SCOPE_CODES
    changes=pd.DataFrame(audit_transitions)
    for k in ("bucket0","bucket1"):
        changes[k]=changes[k].map(dict(enumerate(SCOPE_CODES)))
    changes.to_csv(OUT/"opportunity-label-changes.csv",index=False)
    (OUT/"run.json").write_text(json.dumps(dict(fit_rows=len(chosen),positive=int(targets[chosen].sum()),
        seconds=time.monotonic()-start),indent=2)+"\n")


if __name__=="__main__":
    fit()
