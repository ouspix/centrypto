"""Regression checks and independent ledger accounting."""
from itertools import product
import unittest

import numpy as np
import pandas as pd

from benchmark import OUT, MIN, ARMS
from catalog import episodes
from features import summaries
from dsp_frontends import scattering
from score_movement import confirmation_times, warn, thresholds, candidates


def timeline(statuses):
    n=len(statuses)
    return pd.DataFrame(dict(asset=0,origin=np.arange(n)*5*MIN,stage="confirmation",status=statuses,
                             cross_lo=np.arange(n)*5*MIN+120000,cross_hi=np.arange(n)*5*MIN+179999,
                             side="up",high_vol=False))


class Regression(unittest.TestCase):
    def test_episode_rearm_and_uncertain_gap(self):
        f,e=episodes(timeline(["hit","hit","unknown","hit","clear","hit"]))
        self.assertEqual(len(e),3)
        self.assertEqual(f.proved_episode_start.tolist(),[True,False,False,False,False,True])
        self.assertEqual(f.certain_event_block.sum(),2)
        for completion in product(("hit","clear"),repeat=1):
            possible=f.status.to_numpy().copy()
            possible[possible=="unknown"]=completion
            _,realized=episodes(timeline(possible))
            self.assertLessEqual(2,len(realized))
            self.assertLessEqual(len(realized),4)

    def test_warning_uses_entire_interval_and_60_second_boundary(self):
        f,e=episodes(timeline(["hit","clear","hit","clear","hit","hit"]))
        f["timing"]=.9
        f["decision_ms"]=f.origin+1000
        f["first_hit_mask"]=np.where(f.status.eq("clear"),32,4)
        f.loc[0,"cross_lo"]=61000
        f.loc[0,"cross_hi"]=61000
        f.loc[2,"cross_lo"]=f.loc[2,"origin"]+60000
        f.loc[2,"cross_hi"]=f.loc[2,"origin"]+119999
        f.loc[4,["cross_lo","cross_hi"]]=f.loc[4,"origin"]+60999
        rule=dict(rate=.1,threshold=.1,tie=0)
        a=warn(f,"timing",rule,0)
        self.assertEqual(a.warning_status.tolist(),
                         ["catch","false_no_crossing","ambiguous_lead","false_no_crossing","late","duplicate"])
        self.assertEqual(a.loc[0,"lead_low_s"],60)

    def test_confirmation_observes_receipts_and_expiry(self):
        f=pd.DataFrame(dict(origin=[0,0],ready0=[61_000,61_000],ready1=[190_000,350_000],
                            ready2=[181_000,375_000],ready3=[240_000,240_000],ready4=[300_000,300_000],
                            close0=[.5,.5],close1=[1.01,1.01],close2=[-1.05,-1.05],close3=[.6,.6],close4=[.4,.4]))
        np.testing.assert_array_equal(confirmation_times(f,1),[181_000,350_000])
        np.testing.assert_array_equal(confirmation_times(f,1,1),[241_000,-1])

    def test_energy_is_the_inherited_causal_feature(self):
        rng=np.random.default_rng(16)
        x=rng.normal(size=(330,2))
        m=rng.random(x.shape)>.04
        actual,gate=summaries(x,m)
        expected,*_,support=scattering(x,m)
        np.testing.assert_array_equal(actual,expected)
        np.testing.assert_array_equal(gate,support)
        x[280:]+=70
        later,g=summaries(x,m)
        np.testing.assert_array_equal(actual[:280],later[:280])
        np.testing.assert_array_equal(gate[:280],g[:280])


def ledger():
    events=pd.read_parquet(OUT/"event-opportunities.parquet")
    assert len(events)==785060 and not events.duplicated(["origin","asset"]).any()
    assert set(events.asset)==set(range(14))
    assert events.loc[events.status.eq("hit"),"cross_lo"].ge(
        events.loc[events.status.eq("hit"),"origin"]).all()
    assert events.loc[events.status.eq("hit"),"cross_hi"].lt(
        events.loc[events.status.eq("hit"),"origin"]+5*MIN).all()
    assert (events.proved_episode_start<=events.episode_start).all()
    dev=events[events.stage.eq("tune")].merge(pd.read_parquet(OUT/"forecasts-tune.parquet")[["origin","asset",*ARMS]],
                                             on=["origin","asset"],validate="one_to_one")
    for arm in ARMS:
        rule,=thresholds(dev,arm,(.10,))
        assert len(candidates(dev,arm,rule))==rule["dev_alerts"]==858
    w=pd.read_parquet(OUT/"warning-ledger.parquet")
    assert not w.duplicated(["arm","rate","delay","origin"]).any()
    assert w.loc[w.warning_status.eq("catch"),"lead_low_s"].ge(60).all()
    assert not w.loc[w.warning_status.eq("catch")].duplicated(["arm","rate","delay","episode"]).any()
    c=pd.read_parquet(OUT/"confirmation-ledger.parquet")
    h=c[c.status_confirmation.eq("catch")]
    assert not h.duplicated(["extra_receipt_minutes","episode"]).any() and h.delay_low_s.ge(0).all()
    score=pd.read_csv(OUT/"warning-scorecard.csv").query("scope=='all' and rate==0.10 and delay_minutes==0")
    for v in score.itertuples():
        k=w[w.arm.eq(v.arm)&w.rate.eq(.10)&w.delay.eq(0)]
        assert v.alerts==len(k) and v.catches==int(k.warning_status.eq("catch").sum())
        assert v.catches_lower <= v.catches <= v.catches_upper
        assert v.recall_lower <= v.recall <= v.recall_upper
    e=pd.read_parquet(OUT/"episode-warnings.parquet")
    assert len(e)==events.loc[events.stage.ne("tune"),"episode_start"].sum()
    assert e.episode.is_unique
    for v in score[score.comparison.eq("frozen")].itertuples():
        assert e[v.arm].eq("catch").sum()==v.catches
    print(f"Verified {len(events):,} contract-origins, {len(e):,} outer episodes, "
          f"{len(w):,} warning decisions and {len(c):,} confirmation attempts.")


if __name__=="__main__":
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Regression))
    if not result.wasSuccessful():
        raise SystemExit(1)
    ledger()
