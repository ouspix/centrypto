"""Reproduce the published alert policies and reclassify their outcome evidence."""
import numpy as np
import pandas as pd

from study_common import (OUT,PRIOR,STAGES,KEY,SCOPE_CODES,capacity,one,reference,audit,
                          verify_inputs,label_alerts,bound)
from score_cadence import select,judge


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    verify_inputs()
    p=capacity.load_panel()
    ref=reference()
    outer=pd.concat([pd.read_parquet(PRIOR/f"predictions-{s}.parquet") for s in STAGES],
                    ignore_index=True)
    archived=pd.read_parquet(PRIOR/"alerts.parquet")
    cuts=pd.read_csv(PRIOR/"calibration.csv")
    frames=[]
    replay=[]
    for r in cuts.itertuples():
        f=select(outer,r.arm,r.threshold,r.tie)
        legacy=judge(f)
        old=archived[archived.arm.eq(r.arm)&archived.rate.eq(r.rate)]
        keys=KEY+["status","episode","possible0","possible1"]
        pd.testing.assert_frame_equal(legacy[keys].reset_index(drop=True),old[keys].reset_index(drop=True),
                                      check_dtype=False)
        joined=[]
        for stage in STAGES:
            a=f[f.stage.eq(stage)].copy()
            native=ref[ref.stage.eq(stage)]
            z=audit(a,native,p,stage)
            keep=a[KEY+["stage","offset","minute"]].copy()
            joined.append(keep.join(z))
        g=label_alerts(pd.concat(joined))
        g=g.merge(legacy[KEY+["status","episode"]].rename(columns={"status":"legacy_status",
                 "episode":"legacy_episode"}),on=KEY,validate="one_to_one")
        g["arm"]=r.arm
        g["rate"]=r.rate
        for scope in ("all",*STAGES):
            x=g if scope=="all" else g[g.stage.eq(scope)]
            o=old if scope=="all" else old[old.stage.eq(scope)]
            l,h=bound(x)
            left,right=bound(o)
            same=pd.read_csv(PRIOR/"scorecard.csv").query("arm==@r.arm and rate==@r.rate and scope==@scope").iloc[0]
            caught=int(o.status.eq("catch").sum())
            assert caught==same.catches and l<=x.status.eq("catch").sum()<=h
            assert left==same.catches_low and right==same.catches_high
            item=dict(arm=r.arm,rate=r.rate,scope=scope,alerts=len(o),days=same.days,
                      published_catches=caught,published_no_crossing=int(o.status.eq("false").sum()),
                      published_lower=left,published_upper=right,audited_lower=l,audited_upper=h)
            item.update({k:int((x.status==k).sum()) for k in ("catch","duplicate","no_crossing",
                "missing_or_conflict","straddles_lead","straddles_end","definite_short_lead","unresolved_timing")})
            for name in ("maybe_prior","known_repeat","straddles_lead","straddles_end","missing_or_conflict"):
                item["flag_"+name]=int(x[name].sum())
            item["legacy_unresolved"]=int(x.legacy_status.eq("unresolved").sum())
            replay.append(item)
        frames.append(g)
    a=pd.concat(frames,ignore_index=True)
    a.to_parquet(OUT/"reference-alert-audit.parquet",index=False,compression="zstd")
    pd.DataFrame(replay).to_csv(OUT/"reference-reproduction.csv",index=False)
    counts=[]
    for name in ("bucket0","bucket1"):
        for (arm,rate,stage),x in a.groupby(["arm","rate","stage"]):
            counts.extend(dict(arm=arm,rate=rate,stage=stage,bucket=name,category=SCOPE_CODES[k],rows=v)
                          for k,v in x[name].value_counts().items())
    pd.DataFrame(counts).to_csv(OUT/"reference-buckets.csv",index=False)
    a.groupby(["arm","rate","legacy_status","status"]).size().rename("rows").to_csv(
        OUT/"reference-transitions.csv")
    print(f"Reproduced {len(a):,} archived alerts, then audited both reference buckets",flush=True)


if __name__=="__main__":
    main()
