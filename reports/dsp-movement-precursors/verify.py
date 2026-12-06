"""Regression tests for the audit, clocks and the matched historical replay."""
import unittest

import numpy as np
import pandas as pd

from study_common import MIN, PERIOD, OUT, PRIOR, SCOPE_CODES, capacity, feasibility, audit
from missed_moves import hindsight
from pattern_features import history_state
from pattern_score import schedule


class Regression(unittest.TestCase):
    def test_decision_second_and_window_end(self):
        time=np.array([999,1000,60_999,61_000,299_999,300_000])
        present,early,short=feasibility(time,time,1000,300_000)
        np.testing.assert_array_equal(present,[False,True,True,True,True,False])
        np.testing.assert_array_equal(early,[False,False,False,True,True,False])
        np.testing.assert_array_equal(short,[False,True,True,False,False,False])
        present,early,short=feasibility(np.array([60_000]),np.array([119_999]),1000,300_000)
        assert bool(present[0]&early[0]&short[0])

    def test_missing_bucket_and_out_of_scope_bucket(self):
        stage="confirmation"
        b=capacity.CUT[stage]["start_ms"]//PERIOD*PERIOD
        p={"origin":np.array([b,b+PERIOD]),"active":np.ones((2,14),bool)}
        f=pd.DataFrame(dict(origin=[b,b+MIN],asset=0))
        ref=pd.DataFrame(dict(origin=[b],asset=0, status="clear",first_hit_mask=32,conflict=False,
                              exact_cross=False,first_trade_hit_ms=-1,cross_lo=-1,cross_hi=-1,
                              episode=0,episode_start=False,proved_episode_start=False,
                              possible_episode_start=False))
        v=audit(f,ref,p,stage)
        self.assertEqual([SCOPE_CODES[k] for k in v.bucket1],["outside_window","missing_bucket"])
        self.assertEqual(v.no_crossing.tolist(),[True,False])
        self.assertEqual(v.target.tolist(),[0,-1])
        p["active"][1,0]=False
        v=audit(f,ref,p,stage)
        self.assertEqual(SCOPE_CODES[v.bucket1.iloc[1]],"inactive")
        self.assertTrue(v.no_crossing.iloc[1])

    def test_causal_three_state_path(self):
        source=dict(available_at=np.array([[60_000],[120_000],[181_001],[240_000],[300_000]]),
                    high=np.array([[100.1],[101.1],[100.1],[112.],[113.]]),
                    low=np.full((5,1),99.9))
        # Two complete observed minutes prove the threshold. A later receipt
        # can never retroactively prove the same crossing on an earlier clock.
        r=history_state(source,np.zeros(4,int),np.zeros(4,int),
                        np.array([61_000,119_999,121_000,181_000]),np.full(4,100.),
                        np.full(4,100.),np.array([1,2,2,3]))
        np.testing.assert_array_equal(r,[1,0,2,2])

    def test_hindsight_respects_both_caps(self):
        links=pd.DataFrame(dict(origin=[0,0,60_000],episode=[1,2,2]))
        free,capped=hindsight(links,pd.DataFrame(dict(origin=[0])))
        self.assertEqual(free,{1,2})
        self.assertEqual(len(capped),1)


def archive():
    a=pd.read_csv(OUT/"reference-reproduction.csv")
    v=a[(a.scope=="all")&a.rate.eq(.1)].set_index("arm")
    assert v.loc["minute","published_catches"]==1864 and v.loc["five_minute","published_catches"]==977
    near=a[(a.scope=="all")&(a.arm=="minute")&a.rate.eq(.05)].iloc[0]
    assert near.published_catches==1027
    z=pd.read_parquet(OUT/"reference-alert-audit.parquet")
    assert len(z)==62735
    e=pd.read_parquet(OUT/"miss-ledger.parquet")
    assert len(e)==2*145186 and not e.duplicated(["cadence","episode"]).any()
    assert e.groupby("cadence").caught.sum().tolist()==[1864,977]
    g=pd.read_parquet(OUT/"alert-ledger.parquet")
    assert not g.duplicated(["origin","arm","policy"]).any()
    catch=g[g.status.eq("catch")]
    assert not catch.duplicated(["episode","arm","policy"]).any()
    assert ((catch.cross_lo-catch.origin)>=61_000).all()
    assert ((catch.cross_hi-catch.origin)<PERIOD).all()
    fixed=g[g.policy.eq("matched_clocks")]
    common=fixed.groupby("arm").origin.agg(tuple)
    assert len(set(common))==1 and len(common.iloc[0])==5098
    for t in common.iloc[0]:
        assert t in planned
    print(f"Verified {len(z):,} archived alerts, {len(e):,} episode/cadence paths "
          f"and {len(g):,} new policy alerts.")


if __name__=="__main__":
    planned=schedule(pd.read_parquet(PRIOR/"predictions-confirmation.parquet",columns=["origin"]
                       ).origin//86_400_000)|schedule(
                       pd.read_parquet(PRIOR/"predictions-reserve.parquet",columns=["origin"]).origin//86_400_000)
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Regression))
    if not r.wasSuccessful():
        raise SystemExit(1)
    archive()
