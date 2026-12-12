"""Freeze a single top action per eligible clock before touching the evaluation prints."""
import argparse
import json

import numpy as np
import pandas as pd

from experiment import EVID, FOLDS, H, RUN, SEEDS, ARMS
from target_tools import digest, write_json

def build(fold):
    cal=pd.read_csv(RUN/"clock-grid.csv.gz")
    start=cal[cal.fold==fold].reset_index(drop=True)
    mask=np.load(RUN/(fold+"-eligible.npy"))
    vol=np.load(RUN/(fold+"-volatility.npy"))
    activity=np.load(RUN/(fold+"-activity.npy"))
    assert mask.shape==(len(start),14,len(H))
    specs=[(a,s,p,f"{fold}-{a}-{s}-{p}") for a in ARMS for s in SEEDS for p in (1,2)]
    specs.append(("ridge",0,0,fold+"-ridge"))
    proposals=[]; calibration=[]; sources={}
    for arm,seed,passes,tag in specs:
        path=RUN/(tag+".npy")
        sha=digest(path)
        assert sha==json.loads((RUN/(tag+".json")).read_text())["prediction"]
        values=np.load(path,mmap_mode="r")
        assert values.shape==(*mask.shape,2)
        assert np.isfinite(values[mask]).all()
        scores=np.where(mask[...,None],values,-np.inf).reshape(len(start),-1)
        ix=scores.argmax(axis=1)
        top=scores[np.arange(len(start)),ix]
        coin=ix//(2*len(H)); horizon=(ix//2)%len(H); side=ix%2
        scores=None
        clocks=start.assign(arm=arm,seed=seed,passes=passes,score=top,coin=coin,h=horizon,side=side,
                            trailing_vol=vol[np.arange(len(start)),coin],activity=activity[np.arange(len(start)),coin],
                            long_match=mask[np.arange(len(start)),coin,-1])
        q=clocks[clocks.score.gt(0)].copy()
        proposals.append(q)
        for period,g in clocks.groupby("period"):
            for schedule,active in (("original",g.original),("all_minute",g.eligible)):
                f=g[active & np.isfinite(g.score)]
                stats=dict(arm=arm,seed=seed,passes=passes,fold=fold,period=period,schedule=schedule,
                           eligible=len(f),positive=int(f.score.gt(0).sum()),above_5=int(f.score.gt(5).sum()),
                           top_median=f.score.median(),top_p95=f.score.quantile(.95),top_max=f.score.max())
                calibration.append(stats)
        sources[tag]=sha
    d=pd.concat(proposals,ignore_index=True)
    p=RUN/(fold+"-proposals.parquet")
    d.to_parquet(p,index=False)
    pd.DataFrame(calibration).to_csv(EVID/(fold+"-scores.csv"),index=False)
    write_json(RUN/(fold+"-proposals.json"),dict(outputs={p.name:digest(p)},predictions=sources))
    print("Frozen",fold,len(d),"positive proposals,",
          len(d[["origin","coin","h","side"]].drop_duplicates()),"unique",flush=True)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("fold",choices=FOLDS)
    build(cli.parse_args().fold)
