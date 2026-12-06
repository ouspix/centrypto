"""Verification of one-minute clock, independent target matching and alert decisions."""
import unittest

import numpy as np
import pandas as pd

from minute_study import attach_targets, native_features, OUT, PRIOR, MIN
from score_cadence import judge, derive, select


class Regression(unittest.TestCase):
    def test_exact_lead_and_upper_bound(self):
        ref=pd.DataFrame(dict(origin=[0,300000],asset=0,anchor_price=100,episode=[1,2],status="hit",
                              cross_lo=[61000,390000],cross_hi=[61000,449999],episode_start=True,
                              proved_episode_start=True,possible_episode_start=True))
        f=pd.DataFrame(dict(origin=[0,60000,120000],asset=0))
        got=attach_targets(f,ref,0)
        np.testing.assert_array_equal(got.episode,[1,0,0])
        self.assertEqual(got.possible1.iloc[2],14)
        self.assertEqual(got.target.iloc[2],-1)
        self.assertEqual(judge(got).status.tolist(),["catch","late","unresolved"])

    def test_future_and_late_minute_bars_do_not_change_features(self):
        c=np.arange(370,dtype=float)[:,None]+100
        time=(np.arange(370)[:,None]+1)*MIN
        source=dict(close=c.copy(),high=c+1,low=c-1,available_at=time.copy())
        source["available_at"][31,0]+=5000
        log,x,r=native_features(0,source)
        self.assertTrue(np.isnan(log[31,0]))
        source["close"][300:]*=2
        lt,xt,rt=native_features(0,source)
        np.testing.assert_array_equal(log[:300],lt[:300])
        for k in x:
            np.testing.assert_array_equal(x[k][:300],xt[k][:300])
        np.testing.assert_array_equal(r[:300],rt[:300])

    def test_alert_deduplication(self):
        f=pd.DataFrame(dict(episode=[7,7,0],origin=[0,MIN,2*MIN],asset=0,
                            cross_lo=[190000,190000,-1],cross_hi=[190000,190000,-1],
                            false=[False,False,True],proved=[True,True,False],
                            known_repeat=False,known_late=False))
        a=judge(f)
        self.assertEqual(a.status.tolist(),["catch","duplicate","false"])
        self.assertEqual(int(a.certified_lower.sum()),1)


def ledger():
    data=pd.read_parquet(OUT/"alerts.parquet")
    assert not data.duplicated(["arm","rate","origin"]).any()
    assert data.loc[data.arm.eq("five_minute"),"origin"].mod(5*MIN).eq(0).all()
    actual=data[data.status.eq("catch")]
    assert actual.lead_low_s.ge(60).all()
    assert not actual.duplicated(["arm","rate","episode"]).any()
    e=pd.read_parquet(OUT/"episode-warnings.parquet")
    assert len(e)==145186 and e.index.is_unique
    for arm in ("minute","five_minute","multiscale_minute","recent_minute"):
        assert int(e[arm+"_warning"].notna().sum())==len(actual[actual.arm.eq(arm)&actual.rate.eq(.1)])
    stage=pd.read_parquet(OUT/"predictions-tune.parquet")
    n=int(.1*stage.loc[stage.offset.eq(0),"origin"].nunique())
    for arm in ("minute","five_minute","multiscale_minute","recent_minute"):
        cut,tie=derive(stage,arm,n)
        assert len(select(stage,arm,cut,tie))==n==858
    print(f"Verified the matched April alert budgets, {len(e):,} common episodes and "
          f"{len(data):,} alert ledger rows.")


if __name__=="__main__":
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Regression))
    if not result.wasSuccessful():
        raise SystemExit(1)
    ledger()
