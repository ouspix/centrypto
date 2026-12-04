"""One fixed offline first-passage alert and a matched-burden diagnostic."""
import json
import time
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from audit_common import OUT,ZIP,RT,DAY,MIN,pq,write_csv,score_dates
from history import load_panel

RATE=.10


def calibrate(index,y):
    edges=np.quantile(index,np.arange(.1,1,.1))
    cat=np.searchsorted(edges,index)
    cdf=np.stack([((y[cat==j,None]<=np.arange(1,6))).mean(0) if np.any(cat==j) else np.zeros(5)
                  for j in range(10)])
    return edges,cdf


def main():
    masked=pd.read_csv(OUT/"masked-summary.csv").query("target=='timing' and scenario=='parity' and group=='all'").iloc[0]
    if min(masked.native_gain,masked.proxy_gain)<=0:
        (OUT/"alert-gate.json").write_text(json.dumps({"advance":False,"reason":"timing lost its edge in the matched masking test"})+"\n")
        return
    p=load_panel()
    info=json.loads((RT/"five-minute-14/splits.json").read_text())["partitions"]
    ids=np.load(RT/"five-minute-14/indices.npz")
    labels=np.load(ZIP/"path-risk/outcomes.npz")
    data=np.load(ZIP/"tabular.npy",mmap_mode="r")
    vol=np.load(ZIP/"vol.npy",mmap_mode="r")
    y=labels["barrier"]
    clock=labels["receipts"][:,:,1]
    ix=ids["train"]
    mask=p["active"][ix]&(y[ix]>0)&(clock[ix]>0)&(clock[ix]<info["train"]["end_ms"])
    model=HistGradientBoostingClassifier(max_iter=40,max_leaf_nodes=15,min_samples_leaf=100,
                   early_stopping=False,random_state=7).fit(data[ix][mask].astype("float32"),y[ix][mask])
    np.testing.assert_array_equal(model.classes_,np.arange(1,7))
    ix=ids["tune"]
    mask=p["active"][ix]&(y[ix]>0)&(clock[ix]>0)&(clock[ix]<info["tune"]["end_ms"])
    def width(stage):
        return np.load(ZIP/"predictions/current"/(stage+".npz"))["risk"][:,:,0]
    edges,cdf=calibrate((width("tune")/vol[ix])[mask],y[ix][mask])

    def prediction(stage):
        tab=ids[stage]
        active=p["active"][tab]
        truth=np.where((clock[tab]>0)&(clock[tab]<info[stage]["end_ms"]),y[tab],-1)
        time=np.broadcast_to(p["origin"][tab,None],active.shape)
        coin=np.broadcast_to(np.arange(active.shape[1]),active.shape)
        a0=cdf[np.searchsorted(edges,(width(stage)/vol[tab])[active])]
        a1=model.predict_proba(data[tab][active].astype("float32")).cumsum(1)[:,:5]
        out=pd.DataFrame(dict(origin=time[active],asset=coin[active],hit_minute=truth[active],
                              incumbent=a0[:,4]-a0[:,0],timing=a1[:,4]-a1[:,0],stage=stage))
        out["day"]=out.origin//DAY
        return out

    dev=prediction("tune")
    # Use frozen lexicographic cutoffs so incumbent bins with ties can reach
    # the specified development burden without using an outcome.
    def hash_values(f):
        return pd.util.hash_pandas_object(f[["origin","asset"]],index=False,hash_key="centrypto_alert1").to_numpy()
    dev["tie"]=hash_values(dev)
    thresholds={}
    for arm in ("incumbent","timing"):
        rank=dev.sort_values([arm,"tie"],ascending=[False,False])
        value=rank.iloc[max(0,int(len(rank)*RATE)-1)]
        thresholds[arm]=dict(score=float(value[arm]),tie=int(value.tie))
    thresholds["advance"]=True
    thresholds["rate"]=RATE
    (OUT/"alert-gate.json").write_text(json.dumps(thresholds,indent=2)+"\n")

    test=pd.concat([prediction(stage) for stage in ("confirmation","reserve")],ignore_index=True)
    test["tie"]=hash_values(test)
    test["verified"]=test.hit_minute>0
    for arm in ("incumbent","timing"):
        q=thresholds[arm]
        test[arm+"_alert"]=(test[arm]>q["score"])|((test[arm]==q["score"])&(test.tie>=q["tie"]))
        test[arm+"_matched"]=False
    # Preserve the thresholded decisions and compare an outcome-blind equal
    # count of alerts per day separately. This thinning uses the full day
    # only as a historical comparison and is not an executable alert policy.
    for day,g in test.groupby("day"):
        burden=min(int(g[k+"_alert"].sum()) for k in ("incumbent","timing"))
        for k in ("incumbent","timing"):
            key=g.loc[g[k+"_alert"]].sort_values("tie",kind="stable").head(burden).index
            test.loc[key,k+"_matched"]=True
    pq(test,OUT/"risk-alert-opportunities.parquet")
    summarize(test)


def summarize(test):
    records=[]; intervals=[]
    for mode in ("alert","matched"):
        for stage in ("confirmation","reserve","all"):
            v=test if stage=="all" else test[test.stage==stage]
            for delay in (0,1):
                day_rows=[]
                for arm in ("incumbent","timing"):
                    m=v[f"{arm}_{mode}"]
                    known=v.verified
                    possible=v.hit_minute.between(2+delay,5)
                    g=pd.DataFrame(dict(day=v.day,alerts=m,catch=m&possible,false=m&known&~possible,
                         no_touch=m&v.hit_minute.eq(6),too_late=m&v.hit_minute.between(1,1+delay), unknown=m&~known))
                    by=g.groupby("day").sum()
                    totals=by.sum()
                    records.append(dict(mode=mode,period=stage,delay_minutes=delay,arm=arm,n=len(v),days=len(by),
                        alerted=int(totals.alerts),verified_catches=int(totals.catch),verified_no_touch=int(totals.no_touch),
                        verified_too_late=int(totals.too_late),unknown=int(totals.unknown),
                        false_per_day=totals["false"]/len(by),catches_per_day=totals.catch/len(by),
                        recall=totals.catch/max(1,possible.sum())))
                    day_rows.append(by)
                diff=day_rows[1]-day_rows[0]
                intervals.append(score_dates(diff.assign(origin=diff.index*DAY,mode=mode,period=stage,delay=delay),
                     ["mode","period","delay"],["catch","false"]))
    write_csv("risk-alert",pd.DataFrame(records))
    write_csv("risk-alert-blocks",pd.concat(intervals))
    print("Fixed matched-burden alert completed",flush=True)


if __name__=="__main__":
    import sys
    if "--score" in sys.argv:
        summarize(pd.read_parquet(OUT/"risk-alert-opportunities.parquet"))
    else:
        main()
