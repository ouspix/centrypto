"""Verify economic totals independently from saved fills and exact warning membership."""
import json

import numpy as np
import pandas as pd

from windows import EVID, RUN, STUDY, ar, warnings


def verify():
    df = warnings()
    saved = json.loads((EVID/"sources.json").read_text())
    for name in ("legs","pairs"):
        assert ar.digest(RUN/(name+".parquet")) == saved["outputs"][name]
    legs = pd.read_parquet(RUN/"legs.parquet")
    pairs = pd.read_parquet(RUN/"pairs.parquet")
    keys = ["mode","slip_bp","origin","symbol"]
    assert not legs.duplicated(keys+["side"]).any() and not pairs.duplicated(keys).any()
    assert legs.groupby(keys).size().eq(2).all()
    assert pairs.groupby(["origin","symbol"]).size().eq(4).all()
    assert set(zip(df.origin,df.symbol)) == set(zip(pairs.origin,pairs.symbol))
    priced = legs[legs.status=="priced"].copy()
    q = 100/priced.entry_fill
    expected = priced.side*q*(priced.exit_fill-priced.entry_fill)
    fees = q*(priced.entry_fill+priced.exit_fill)*.00045
    np.testing.assert_allclose(fees,priced.fees,atol=1e-12)
    np.testing.assert_allclose(expected-fees+priced.funding,priced.net,atol=1e-12)
    assert ((priced.exit_ms-priced.trigger_ms).between(2000,62000)).all()
    assert (priced.trigger_ms>=priced.entry_ms).all()
    timeout = priced[priced.reason=="timeout"]
    assert (timeout.trigger_ms==timeout.entry_ms+5*ar.MIN).all()
    sign = np.where(priced.side==1,1,-1)
    np.testing.assert_allclose(np.where(sign==1,priced.upper,priced.lower),
                               priced.entry_fill*(1+sign*4*priced.sigma))
    np.testing.assert_allclose(np.where(sign==1,priced.lower,priced.upper),
                               priced.entry_fill*(1-sign*priced.sigma))
    assert pairs[pairs.status=="unknown"].net.isna().all()
    assert pairs[pairs.status=="cancelled"].net.eq(0.).all()
    sums = pd.read_csv(EVID/"scorecard.csv")
    assert len(sums)==16
    hurdle = []
    for (period,g) in df.groupby("period"):
        for cutoff in (20,30):
            sigma = g.loc[g.probability.astype(float)>=cutoff/100,"sigma"]
            for bp in (2.5,5.):
                slip = bp/10000
                # With the next print at the raw entry price, these two stop conditions both hold.
                stopped = ((1+slip)*(1-sigma)>=1)&((1-slip)*(1+sigma)<=1)
                hurdle.append(dict(period=period,cutoff_pct=cutoff,slip_bp=bp,alerts=len(sigma),
                      median_stop_pct=100*sigma.median(),median_tp_pct=400*sigma.median(),
                      unchanged_next_print_would_cross_both_stops=int(stopped.sum())))
    pd.DataFrame(hurdle).to_csv(EVID/"thresholds-and-costs.csv",index=False)
    for row in sums.itertuples(index=False):
        used = pairs[(pairs["mode"]==row.mode)&(pairs.slip_bp==row.slip_bp)&(pairs.period==row.period)&
                     (pairs.probability.astype(float)>=row.cutoff_pct/100)]
        assert len(used)==row.alerts and used.status.eq("priced").sum()==row.fully_priced
        np.testing.assert_allclose(used.net.sum(min_count=1),row.net,atol=1e-9)
        if not row.blocked:
            np.testing.assert_allclose(100*row.net/2500,row.known_subset_return_pct,atol=1e-9)
    book = priced.groupby(["mode","slip_bp","period","reason"],as_index=False).size()
    book.to_csv(EVID/"priced-leg-exits.csv",index=False)
    ar.savej(EVID/"verification.json",dict(warnings=len(df),pair_rows=len(pairs),leg_rows=len(legs),
             leg_payoffs_checked=len(priced),score_rows_checked=len(sums),scorecard=ar.digest(EVID/"scorecard.csv")))
    print("Verified",len(priced),"individual fill payoffs and all",len(sums),"period/cost/cutoff totals.")


if __name__=="__main__":
    verify()
