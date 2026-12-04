from pathlib import Path
import sys
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from rules import HERE,DAY
sys.path.insert(0,str(HERE.parent/"dsp-native-audit"))
from audit_common import RT
from common import blocks

OUT=RT/"conditional-intelligence"


def main():
    d=pd.read_parquet(OUT/"historical-opportunities.parquet")
    gate=d.simple&d.path_regime.notna()
    before=d.loc[gate].copy()
    f=before.dropna(subset=[f"older_block_{k}" for k in range(3)]).copy()
    tr=f.fold.lt("2026-09").to_numpy()
    te=~tr
    e=np.log1p(f[[f"older_block_{k}" for k in range(3)]].to_numpy())
    target=f.path_regime.isin(["aligned_expansion","opposed_expansion"]).to_numpy(dtype=float)
    x=np.column_stack([f.hypothesis.eq("flow_proxy").astype(float), f.current*f.side,
                       f.drift*f.side, np.log(f.recent_ratio), np.log(f.medium_energy/f.slow_energy),
                       np.sort(e,axis=1)])
    out=f.loc[te,["origin","asset","fold","hypothesis","path_regime"]].copy()
    result=[]
    for arm,q in [("unordered",x),("ordered",np.column_stack([x,e[:,0]-e[:,-1]]))]:
        scaler=StandardScaler().fit(q[tr])
        clf=LogisticRegression(C=1.,max_iter=200).fit(scaler.transform(q[tr]),target[tr])
        limit=np.quantile(clf.predict_proba(scaler.transform(q[tr]))[:,1],.75)
        forecast=clf.predict_proba(scaler.transform(q[te]))[:,1]
        loss=(forecast-target[te])**2
        review=forecast>=limit
        out[arm+"_prob"]=forecast
        out[arm+"_loss"]=loss
        out[arm+"_review"]=review
        result.append(dict(arm=arm,known_path_before_history_gate=len(before),fit=int(tr.sum()),test=int(te.sum()),
            days=out.origin.floordiv(DAY).nunique(),review=int(review.sum()),review_rate=review.mean(),
            review_precision=target[te][review].mean(),threshold=limit,brier=pd.Series(loss).groupby(out.origin.to_numpy()//DAY).mean().mean()))
    x=pd.DataFrame(result)
    day=(out.unordered_loss-out.ordered_loss).groupby(out.origin//DAY).mean()
    boot=pd.DataFrame(list(blocks(day.reindex(range(int(day.index.min()),int(day.index.max()+1))).to_numpy())))
    boot["gain"]=day.mean()
    gain=x.iloc[1].review_precision-x.iloc[0].review_precision
    boot["expansion_precision_gain"]=gain
    x["gate"]=bool(boot.gain.iloc[0]>=.001 and boot.loc[boot.block.eq(7),"low"].iloc[0]>0 and gain>=.03)
    x.to_csv(OUT/"transition-order.csv",index=False)
    boot.to_csv(OUT/"transition-order-blocks.csv",index=False)
    out.to_parquet(OUT/"transition-order-opportunities.parquet",index=False,compression="zstd")


if __name__=="__main__":
    main()
