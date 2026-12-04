"""Describe the frozen HAR comparison by original input history and missing cohort."""
import numpy as np
import pandas as pd

from audit_common import PREV,PARITY,OUT,DAY,MIN,RT,TABLE,avg_loss,ladder,pq,write_csv
from har import history as har_features
from history import load_panel


def main():
    p=load_panel()
    feature=har_features(p["values"][:,:,0],p["observed"][:,:,0]).reshape(len(p["origin"]),len(p["coins"]),-1)
    original=np.load(PARITY/"labels.npz")
    labels={k:original[k+"_label"][:,:,5] for k in ("original","parity","aggregate_checked")}
    clocks={k:original[k+"_ready"][:,:,5] for k in labels}
    har=pd.read_parquet(PREV/"har-rv-opportunities.parquet").set_index(["origin","asset"])
    assert np.all((feature[:,:,2::3]>=0)&(feature[:,:,2::3]<=1))
    rows=[]
    for tag,a,b,c in TABLE:
        f=ladder(tag,"rv60").query("arm=='tree' and feature_eligible").copy()
        f=f[f.origin+61*MIN<c]
        position=np.searchsorted(p["origin"],f.origin)
        ix=np.searchsorted(original["origin"],f.origin)
        j=f.asset.to_numpy()
        v={k:np.where((t[ix,j]>0)&(t[ix,j]<c),labels[k][ix,j],np.nan) for k,t in clocks.items()}
        f["cohort"]=np.select([np.isfinite(v["original"]),np.isfinite(v["aggregate_checked"]),np.isfinite(v["parity"])],
                              ["native","inferred_outside_rejected_buckets","inferred_rejected_by_aggregate"],default="unresolved")
        f["history_fraction_1h"]=feature[position,j,2]
        f["history_fraction_6h"]=feature[position,j,5]
        f["history_fraction_24h"]=feature[position,j,8]
        for k in (1,6,24):
            f[f"coverage_{k}h_bin"]=pd.cut(f[f"history_fraction_{k}h"],[-.001,.5,.9,.999,1.001],
                                             labels=["<=50%","50–90%","90–99.9%","100%"])
        h=har.reindex(pd.MultiIndex.from_frame(f[["origin","asset"]]))[["q0","q1","q2"]].to_numpy()
        q=f[["q0","q1","q2"]].to_numpy()
        f["y"]=v["parity"]
        f["tree_loss"]=avg_loss(v["parity"],q)
        f["har_loss"]=avg_loss(v["parity"],h)
        f["har_q80"],f["tree_q80"]=h[:,1],q[:,1]
        f["gain"]=f.har_loss-f.tree_loss
        f["day"]=f.origin//DAY
        rows.append(f)
    z=pd.concat(rows)
    def means(g):
        cols=["history_fraction_1h","history_fraction_6h","history_fraction_24h","tree_loss","har_loss","gain","y","har_q80","tree_q80"]
        d=g.groupby("day")[cols].mean(numeric_only=True)
        return dict(rows=len(g),days=len(d),**d.mean().to_dict())
    all=[]
    for name,g in z.groupby("cohort"):
        all.append(dict(cohort=name,breakdown="all",value="all",**means(g)))
        for k in ("coverage_1h_bin","coverage_6h_bin","coverage_24h_bin","fold"):
            for value,t in g.groupby(k,observed=True):
                all.append(dict(cohort=name,breakdown=k,value=value,**means(t)))
    write_csv("har-cohorts",pd.DataFrame(all))


if __name__=="__main__":
    main()
