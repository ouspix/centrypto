"""Decompose side accuracy at identical frozen tree coin selections."""
import numpy as np
import pandas as pd
from dataset import OUT, STAGES
from study_common import DAY


def main():
    a = pd.read_parquet(OUT/"alerts.parquet")
    ref = a[a.arm.eq("frozen_side_tree")].sort_values("origin")
    rows = []
    for stage in (*STAGES,"all"):
        base = ref if stage=="all" else ref[ref.stage.eq(stage)]
        days = base.origin.to_numpy()//DAY
        n_days = int(days.max()-days.min()+1)
        rng = np.random.default_rng(20261206)
        starts = rng.integers(n_days,size=(4000,int(np.ceil(n_days/7))))
        draws = ((starts[:,:,None]+np.arange(7))%n_days).reshape(len(starts),-1)[:,:n_days]
        idx = days-days.min()
        good = base.known_picked_side.to_numpy()
        total = np.bincount(idx,weights=good,minlength=n_days)[draws].sum(1)
        for arm in ("frozen_side_network","frozen_side_tree","frozen_majority"):
            g = a[(a.arm==arm) & a.origin.isin(base.origin)].sort_values("origin")
            np.testing.assert_array_equal(g[["origin","asset","side"]],base[["origin","asset","side"]])
            hits = g.joint_hit.to_numpy(int)
            delta = hits-base.joint_hit.to_numpy(int)
            by_day = np.bincount(idx,weights=delta,minlength=n_days)
            ci = np.quantile(100*by_day[draws].sum(1)/total,[.025,.975])
            rows.append(dict(stage=stage,arm=arm,common_known_sides=int(good.sum()),correct=int(hits.sum()),
                accuracy_pct=100*hits.sum()/good.sum(), up_truth=int(g.side[good].sum()),
                predicted_up=int(g.pred_up[good].sum()),brier=np.mean((g.p_up[good]-g.side[good])**2),
                difference_from_tree_pct_points=100*delta.sum()/good.sum(),
                paired_lo_pct_points=ci[0],paired_hi_pct_points=ci[1]))
    pd.DataFrame(rows).to_csv(OUT/"fixed-side.csv",index=False)


if __name__=="__main__":
    main()
