"""Reconstruct the native-minute observation risk set from unique outer opportunities."""
import numpy as np
import pandas as pd
from history import RUN, ROOT


def report():
    cols=["origin","coin","fold","eligible","outcome","resolution_minute","first_gap_minute",
          "observed_minutes","high_vol","full_hour"]
    f=pd.read_parquet(RUN/"direction/predictions.parquet",columns=cols)
    rows=[]
    for (fold,coin),g in f.groupby(["fold","coin"],observed=True):
        g=g.loc[g.eligible & g.outcome.ne("immature")]
        e=g.resolution_minute.to_numpy()
        gap=g.first_gap_minute.to_numpy()
        # A nonzero event was proved before the first gap. gapped cases never
        # gain a later resolution. Delayed receipts beyond the cut are kept distinct.
        late=(g.outcome=="gap") & ((e>0) | (gap==0))
        enter=g.outcome.ne("missing_entry").to_numpy() & ~late.to_numpy()
        for minute in range(1,61):
            at_risk=enter & ((e==0)|(minute<=e)) & ((gap==0)|(minute<=gap))
            rows.append(dict(fold=fold,coin=coin,minute=minute,eligible_before_horizon=len(g),
                missing_entry=int((g.outcome=="missing_entry").sum()),late_excluded=int(late.sum()),
                at_risk=int(at_risk.sum()),upper=int(((g.outcome=="upper")&(e==minute)).sum()),
                lower=int(((g.outcome=="lower")&(e==minute)).sum()),ambiguous=int(((g.outcome=="ambiguous")&(e==minute)).sum()),
                pre_resolution_gap=int((enter & (e==0)&(gap==minute)).sum()),
                first_gap_after_resolution=int(((e>0)&(gap==minute)&(gap>e)).sum()),
                neither_at_timeout=int((g.outcome=="neither").sum()) if minute==60 else 0))
    df=pd.DataFrame(rows)
    for _,g in df.groupby(["fold","coin"]):
        next_risk=g.at_risk-g[["upper","lower","ambiguous","pre_resolution_gap","neither_at_timeout"]].sum(axis=1)
        if not np.array_equal(next_risk.to_numpy()[:-1],g.at_risk.to_numpy()[1:]) or next_risk.iloc[-1]!=0:
            raise ValueError("unbalanced native-minute risk set")
    df.to_csv(RUN/"direction/risk-set.csv.gz",index=False)
    total=df.drop(columns=["fold","coin"]).groupby("minute").sum()
    total.to_csv(ROOT/"reports/dsp-offline-2026-12-02/direction/risk-set.csv")


if __name__=="__main__":
    report()
