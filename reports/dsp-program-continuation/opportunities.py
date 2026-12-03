"""Attach explicit ex-ante eligibility, start availability and label-maturity states."""
import numpy as np
import pandas as pd
from common import OUT,MIN,DAY,panel,months,pq,attempt
from data import TARGETS,HORIZONS

def run():
    p=panel()
    y=np.load(OUT/"targets.npy",mmap_mode="r")
    r=np.load(OUT/"ready.npy",mmap_mode="r")
    first=pd.read_parquet(OUT.parent/"offline-20261202/direction/opportunities.parquet",columns=["origin","coin","entry_proxy"])
    expected=np.repeat(p["origin"],len(p["coins"]))
    np.testing.assert_array_equal(first.origin.to_numpy(),expected)
    np.testing.assert_array_equal(first.coin.astype(str).to_numpy(),np.tile(p["coins"],len(p["origin"])))
    known_entry=np.isfinite(first.entry_proxy.to_numpy()).reshape(p["active"].shape)
    rows=[]
    for tag,a,b,c in months():
        sl=(p["origin"]>=b)&(p["origin"]<c)
        origin=p["origin"][sl]
        asset=np.tile(p["coins"],len(origin))
        active=p["active"][sl]
        for j,k in enumerate(TARGETS):
            nominal=origin[:,None]+HORIZONS[j]*MIN
            z=y[sl,:,j]
            clock=r[sl,:,j]
            known=np.isfinite(z)
            missing_entry=(j>=2)&~known_entry[sl]
            state=np.select([~active,nominal>=c,clock>=c,known,missing_entry],
                      ["feature_ineligible","deadline_crosses_cutoff","receipt_crosses_cutoff","known","missing_entry"],
                      default="missing_endpoint" if j<2 else "incomplete_native_path")
            f=pd.DataFrame(dict(fold=tag,target=k,origin=np.repeat(origin,len(p["coins"])),coin=asset,
                  eligible=active.ravel(),nominal_end=np.broadcast_to(nominal,active.shape).ravel(),
                  readiness_clock=np.where(clock>0,clock,np.nan).ravel(),outcome=pd.Categorical(state.ravel()),
                  value=np.where(state=="known",z,np.nan).ravel()))
            rows.append(f)
    f=pd.concat(rows,ignore_index=True)
    if f.duplicated(["target","origin","coin"]).any():
        raise ValueError("non-unique opportunity")
    pq(f,OUT/"market-opportunities.parquet")
    f.groupby(["fold","target","outcome"],observed=True).size().rename("count").to_csv(OUT/"opportunity-status.csv")

if __name__=="__main__":
    with attempt("OPPORTUNITY_AUDIT"):
        run()
