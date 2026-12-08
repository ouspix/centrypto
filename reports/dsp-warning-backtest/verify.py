"""Independent checks for sample membership, post-alert timing and cash arithmetic."""
import numpy as np
import pandas as pd

from inputs import HERE, ISSUANCE, OUT, MIN, FIVE, CUTOFF
from trading_replay import cash


def fixtures():
    long=cash(100.,101.,1,1.,4.5,2.5)
    short=cash(100.,99.,-1,1.,4.5,2.5)
    assert long["entry_fill"]>100 and long["exit_fill"]<101 and long["funding"]<0
    assert short["entry_fill"]<100 and short["exit_fill"]>99 and short["funding"]>0
    for side,case in ((1,long),(-1,short)):
        want=side*case["quantity"]*(case["exit_fill"]-case["entry_fill"])+case["funding"]-case["fees"]
        np.testing.assert_allclose(case["net"],want,atol=1e-10)
    flat=cash(100.,100.,1,0.,4.5,2.5)
    assert -1.401<flat["net"]<-1.399


def actual(style):
    f=pd.read_parquet(OUT/f"trades-{style}.parquet")
    assert len(f)==6570 and not f.duplicated(["panel","origin"]).any()
    assert f.groupby("panel").stronger.sum().to_dict()=={"outer":2484,"transfer":701}
    cutoff=pd.read_csv(ISSUANCE/"thresholds.csv",float_precision="round_trip").query(
        "arm=='network' and target==50").cutoff.item()
    assert f.stronger.eq(f.confidence.ge(cutoff)).all()
    priced=f[f.status.eq("priced")]
    assert priced.entry_ms.gt(priced.origin+1000).all()
    assert priced.exit_ms.ge(priced.origin+FIVE).all() and priced.exit_ms.lt(CUTOFF).all()
    assert priced.groupby("panel").status.count().gt(0).all()
    if style=="tick":
        assert priced.entry_trade_id.ne("").all() and priced.exit_trade_id.ne("").all()
        assert priced.entry_ms.ge(priced.origin+2000).all()
    else:
        assert priced.entry_ms.eq(priced.origin+MIN).all()
    # Price the cash flows again from filled prices without using cash().
    amount=1000/priced.entry_fill
    settled=-priced.side*amount*priced.funding_rate_times_proxy
    pnl=priced.side*amount*(priced.exit_fill-priced.entry_fill)
    fees=(1000+amount*priced.exit_fill)*.00045
    np.testing.assert_allclose(priced.net,pnl+settled-fees,atol=1e-10)
    np.testing.assert_allclose(priced.funding,settled,atol=1e-10)
    assert f.loc[~f.status.eq("priced"),"net"].isna().all()
    summary=pd.read_csv(OUT/f"summary-{style}.csv").query("stage=='all'").set_index(["panel","policy"])
    for panel,g in priced.groupby("panel"):
        for name,p in (("all",g),("stronger_half",g[g.stronger]),("other_alerts",g[~g.stronger])):
            r=summary.loc[panel,name]
            assert r.valued==len(p)
            np.testing.assert_allclose(r.net,p.net.sum(),atol=1e-9)
        np.testing.assert_allclose(summary.loc[panel,"all"].net,
            summary.loc[panel,"stronger_half"].net+summary.loc[panel,"other_alerts"].net,atol=1e-9)
    print(style,"membership, price clocks, funding, cash reconciliation and nested totals passed.")


if __name__=="__main__":
    fixtures()
    for style in ("candle","tick"):
        actual(style)
