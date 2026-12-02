import itertools
import unittest
import numpy as np
import pandas as pd
from bounds import bounds_per_day,calendar_bounds
from score import add_scores,all_bounds,calibration,calibration_fit,coverage,score_groups,uncertainty,validate


def frame(labels,coins=None,dates=None):
    n=len(labels)
    if coins is None:coins=["BTC"]*n
    if dates is None:dates=[1]*n
    times=[pd.Timestamp(2026,5,d,tz="UTC").value//1_000_000+i*300000 for i,d in enumerate(dates)]
    return pd.DataFrame(dict(origin=times,coin=coins,fold="2026-05",eligible=True,outcome=labels,
        full_hour=[i%2==0 for i in range(n)],neutral=.5,prior=.6,
        adjusted=np.linspace(.25,.75,n),hit=.6,neither_p=.3,ambiguous_p=.1,
        volatility=10.,high_vol=False))


class HistoricalScore(unittest.TestCase):
    def test_exact_complete_scores_and_time_weights(self):
        x=frame(["upper","upper","lower"],dates=[1,1,2])
        validate(x,strict=False)
        p=add_scores(x)
        vector=np.array([.6*.25,.6*.75,.3,.1])
        self.assertAlmostEqual(p.four_class_adjusted.iloc[0],np.sum((vector-[1,0,0,0])**2))
        out,daily,_=score_groups(p)
        key=(out.group=="all")&(out.subset=="available")&(out.score=="conditional")&(out.challenger=="adjusted")&(out.control=="prior")
        got=out[key].iloc[0]
        day1=(.16-.75**2 + .16-.5**2)/2
        day2=.36-.75**2
        self.assertAlmostEqual(got.gain,(day1+day2)/2)
        self.assertNotAlmostEqual(got.gain,(2*day1+day2)/3)
        np.testing.assert_array_equal(uncertainty(daily),uncertainty(daily))

    def test_bounds_sharp_over_membership_and_missing_calendar_days(self):
        original=np.array([0,-1,-1,2,-1])
        groups=[(0,np.array([0,1])),(1,np.array([2,3])),(2,np.array([4]))]
        n=len(original)
        prior=np.array([.40,.81,.76,.35,.08])
        adjusted=np.array([.47,.67,.40,.65,.25])
        h=np.array([.55,.9,.70,.50,.63])
        for kind in ("conditional","four_class"):
            result=calendar_bounds(bounds_per_day(groups,prior,adjusted,h,original,kind))
            gains=[]
            for assignment in itertools.product(range(4),repeat=3):
                cls=original.copy();cls[cls<0]=assignment
                vectors=[]
                for p in (prior,adjusted):
                    if kind=="conditional":
                        vectors.append(np.where(cls<2,(p-(cls==0))**2,np.nan))
                    else:
                        z=np.column_stack([h*p,h*(1-p),(1.-h)*.8,(1.-h)*.2])
                        vectors.append(((z-np.eye(4)[cls])**2).sum(axis=1))
                v=vectors[0]-vectors[1]
                d=[v[ix][np.isfinite(v[ix])].mean() for _,ix in groups if np.isfinite(v[ix]).any()]
                gains.append(np.mean(d))
            np.testing.assert_allclose([result["lower"],result["upper"]],[min(gains),max(gains)],atol=1e-12)
            self.assertEqual(result["optional_days"],2 if kind=="conditional" else 0)

    def test_administrative_and_pre_entry_missing_are_not_equivalent(self):
        p=add_scores(frame(["lower","missing_entry","gap","immature","ambiguous"]))
        bd,_=all_bounds(p)
        na=bd[(bd.score=="conditional")&(bd.challenger=="adjusted")&(bd.control=="prior")]
        self.assertEqual(dict(zip(na.population,na.unknown)),{"mature_eligible":2,"eligible_including_immature":3})
        c=coverage(p).iloc[0]
        self.assertEqual(c.scheduled,5)
        self.assertEqual(c.resolved_any,1)
        self.assertEqual(c.known_any,2)

    def test_calendar_coverage_only_has_observed_fold_date_pairs(self):
        x=frame(["upper","lower"],coins=["BTC","ETH"],dates=[1,2])
        x["fold"]=pd.Categorical(["2026-05","2026-06"])
        x["coin"]=x.coin.astype("category")
        observed=coverage(add_scores(x))
        self.assertEqual(len(observed),2)
        self.assertTrue(observed.scheduled.eq(1).all())

    def test_fixed_bin_edges_constant_prior_and_absent_classes(self):
        p=frame(["upper","lower","upper","lower"])
        p["adjusted"]=[.3,.5,.5,.7]
        sc,bins=calibration(add_scores(p))
        subset=(bins.group=="all")&(bins.subset=="available")&(bins.arm=="adjusted")
        self.assertEqual(bins[subset&(bins.lo==.3)].n.item(),1)
        self.assertEqual(bins[subset&(bins.lo==.5)].n.item(),2)
        self.assertEqual(bins[subset&(bins.lo==.7)].n.item(),1)
        self.assertEqual(sc[(sc.group=="all")&(sc.subset=="available")&(sc.arm=="neutral")].status.item(),
                         "constant_probability")
        result=calibration_fit(np.array([.1,.2,.3]),np.array([0,0,1]),np.ones(3))
        self.assertEqual(result["status"],"separation")

    def test_validation_rejects_duplicate_tapes_or_differing_opportunity_sets(self):
        p=frame(["lower","upper"])
        with self.assertRaisesRegex(ValueError,"Duplicated"):
            validate(pd.concat([p,p]),strict=False)
        p.loc[0,"eligible"]=False
        with self.assertRaisesRegex(ValueError,"eligibility"):
            validate(p,strict=False)


if __name__=="__main__":
    unittest.main(verbosity=2)
