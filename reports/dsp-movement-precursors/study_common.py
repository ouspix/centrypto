"""Frozen historical sources and lead-window evidence."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"dsp-movement-detection-1m"))
import minute_study as one
from benchmark import MIN, DAY, CUTOFF, capacity, digest

OUT = one.RT/"movement-precursors"
PRIOR = one.OUT
REFERENCE = one.PRIOR
STAGES = ("confirmation","reserve")
KEY = ["origin","asset"]
PERIOD = 5*MIN
SCOPE_CODES = ("outside_window","outside_partition","inactive","missing_bucket","conflict",
               "unknown_path","clear","hit")


def verify_inputs():
    records={}
    for folder in ("dsp-movement-detection","dsp-movement-detection-1m"):
        d=HERE.parent/folder
        info=json.loads((d/"ARTIFACTS.json").read_text())["members"]
        for key,row in info.items():
            name=Path(key).name
            if (name.startswith("predictions-") or name in (
                 "alerts.parquet","calibration.csv","event-opportunities.parquet","scorecard.csv")):
                records[key]=row
    raw=json.loads((HERE.parent/"dsp-movement-detection-1m/evidence/input-verification.json").read_text())
    for key,row in raw.items():
        records[key]=dict(bytes=row["bytes"],sha256=row["sha256"])
    assert len(records)>=35
    for name,row in records.items():
        p=ROOT/name
        if not p.is_file() or p.stat().st_size!=row["bytes"] or digest(p)!=row["sha256"]:
            raise ValueError(f"Restore the frozen input {name}")
    (OUT/"input-verification.json").write_text(json.dumps(records,indent=2)+"\n")
    print(f"Verified {len(records)} archived input members",flush=True)


def reference():
    return pd.read_parquet(REFERENCE/"event-opportunities.parquet",columns=[
        *KEY,"asset_name","stage","anchor_price","band_bp","status","first_hit_mask","conflict","exact_cross",
        "first_trade_hit_ms","cross_lo","cross_hi","episode","episode_start","proved_episode_start",
        "possible_episode_start","side","high_vol","burst_assets","certain_event_block"])


def key_of(origin,asset):
    return np.asarray(origin,dtype="int64")//PERIOD*14+np.asarray(asset,dtype="int64")


def feasibility(interval_lo, interval_hi, clock, end):
    """Half-open warning horizon, inclusive lead cutoff, inclusive event bounds."""
    present=(interval_hi>=clock)&(interval_lo<end)&(interval_lo>=0)
    early=present&(interval_hi>=clock+MIN)
    short=present&(interval_lo<clock+MIN)
    return present,early,short


def audit(f,ref,p,stage):
    t=f.origin.to_numpy()
    a=f.asset.to_numpy(dtype=int)
    begin=t+1000
    end=t+PERIOD
    parent=t//PERIOD*PERIOD
    anchors=p["origin"]
    cfg=capacity.CUT[stage]
    start=cfg["start_ms"]-1000
    cut=min(CUTOFF,cfg["end_ms"])
    lookup=ref.set_index(key_of(ref.origin,ref.asset),verify_integrity=True)
    view=pd.DataFrame(index=f.index)
    any_window=np.zeros(len(f),bool)
    verified_late=any_window.copy()
    straddles=any_window.copy()
    end_straddles=any_window.copy()
    evidence_gap=any_window.copy()
    prior_maybe=any_window.copy()
    repeat=any_window.copy()
    certain=any_window.copy()
    chosen=np.zeros(len(f),dtype="int32")
    lo=np.full(len(f),-1,dtype="int64")
    hi=lo.copy()
    target_bucket=np.full(len(f),-1,dtype="int8")
    for j in (0,1):
        bucket=parent+j*PERIOD
        key=key_of(bucket,a)
        r=lookup.reindex(key)
        ptr=np.searchsorted(anchors,bucket)
        safe=np.minimum(ptr,len(anchors)-1)
        available=(ptr<len(anchors))&(anchors[safe]==bucket)
        inside_window=(bucket<end)&(bucket+PERIOD>begin)
        inside_period=(bucket>=start)&(bucket+PERIOD<cut)
        inactive=available&~p["active"][safe,a]
        status=r.status.to_numpy()
        covered=r.status.notna().to_numpy()
        conflict=r.conflict.eq(True).to_numpy()
        scoped=inside_window&inside_period&~inactive
        missing=scoped&~covered
        code=np.select([~inside_window,~inside_period,inactive,missing,conflict,status=="unknown",status=="clear"],
                       list(range(7)),default=7).astype("int8")
        view[f"bucket{j}"]=code
        miss=r.first_hit_mask.fillna(63).to_numpy(dtype="int8")
        exact=r.exact_cross.eq(True).to_numpy()&~conflict
        exact_time=r.first_trade_hit_ms.fillna(-1).to_numpy(dtype="int64")
        loc=r.cross_lo.fillna(-1).to_numpy(dtype="int64")
        loc_hi=r.cross_hi.fillna(-1).to_numpy(dtype="int64")
        present=np.zeros(len(f),bool)
        early=present.copy()
        short=present.copy()
        beyond=present.copy()
        pre=present.copy()
        for k in range(5):
            il=np.where(exact,exact_time,bucket+k*MIN)
            ir=np.where(exact,exact_time,bucket+(k+1)*MIN-1)
            possible=scoped&((miss&(1<<k))!=0)
            x,y,z=feasibility(il,ir,begin,end)
            present|=possible&x
            early|=possible&y
            short|=possible&z
            beyond|=possible&(ir>=end)
            pre|=possible&(il<begin)
        start_proved=r.proved_episode_start.eq(True).to_numpy()
        start_observed=r.episode_start.eq(True).to_numpy()
        can_start=r.possible_episode_start.eq(True).to_numpy()|missing
        hit=(status=="hit")&~conflict
        verified=hit&scoped&start_observed&(loc>=begin+MIN)&(loc_hi<end)
        assert not (verified&(chosen!=0)).any()
        chosen[verified]=r.loc[verified,"episode"].astype(int)
        lo[verified]=loc[verified]
        hi[verified]=loc_hi[verified]
        target_bucket[verified]=j
        certain|=verified&start_proved
        any_window|=present
        verified_late|=hit&start_observed&present&~early&~beyond
        straddles|=hit&start_observed&early&short
        end_straddles|=hit&start_observed&present&beyond
        prior_maybe|=hit&start_observed&present&pre
        evidence_gap|=present&(missing|conflict|(status=="unknown"))
        repeat|=hit&present&~start_observed&(loc>=begin)&(loc_hi<end)
        view[f"possible{j}"]=np.where(can_start&early,key,-1)
    view=view.assign(episode=chosen,cross_lo=lo,cross_hi=hi,proved=certain,
                     target_bucket=target_bucket,no_crossing=~any_window,
                     known_late=verified_late,straddles_lead=straddles,straddles_end=end_straddles,
                     maybe_prior=prior_maybe,missing_or_conflict=evidence_gap,known_repeat=repeat)
    could=(view[["possible0","possible1"]]>=0).any(axis=1)
    view["target"]=np.select([certain,~could],[1,0],default=-1).astype("int8")
    return view


def label_alerts(f):
    g=f.sort_values(["origin","asset"]).copy()
    has=g.episode.gt(0)
    duplicate=pd.Series(False,index=g.index)
    duplicate.loc[has]=g.loc[has,"episode"].duplicated()
    g["status"]=np.select(
        [has&~duplicate,duplicate,g.no_crossing,g.missing_or_conflict,g.straddles_lead,
         g.straddles_end,g.known_late,g.known_repeat],
        ["catch","duplicate","no_crossing","missing_or_conflict","straddles_lead",
         "straddles_end","definite_short_lead","duplicate"],default="unresolved_timing")
    g["certified_lower"]=False
    one=g[g.proved&has].drop_duplicates("episode")
    g.loc[one.index,"certified_lower"]=True
    g["day"]=g.origin//DAY
    return g


def bound(g):
    possible=np.unique(g[["possible0","possible1"]].to_numpy().ravel())
    return int(g.certified_lower.sum()),min(len(g),int((possible>=0).sum()))
