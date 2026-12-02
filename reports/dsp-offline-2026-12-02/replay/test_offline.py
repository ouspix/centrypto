"""Synthetic fixtures, independent of historical performance."""
import sys
import unittest
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"direction"))
from history import target_chunk, asof_labels, validate_minutes, features, MIN
from walk import parameters, signed_design, side, months, fit_side
from linear import accepted, funding, Settlement, settled_events, HOUR, value


class TargetTests(unittest.TestCase):
    def data(self):
        return dict(open=np.full((60,1),100.),high=np.full((60,1),100.1),low=np.full((60,1),99.9),
                    available_at=np.arange(1,61)[:,None]*MIN)
    def label(self,a):
        return {k:v.item() for k,v in target_chunk(a,np.array([0]),np.ones((1,1))).items()}
    def test_sides_dual_and_neither(self):
        a=self.data()
        self.assertEqual(self.label(a)["raw_outcome"],2)
        a["low"][4]=99.
        self.assertEqual(self.label(a)["raw_outcome"],1)
        a["high"][4]=101.
        self.assertEqual(self.label(a)["raw_outcome"],3)
        a["high"][1]=101.
        r=self.label(a)
        self.assertEqual((r["raw_outcome"],r["resolution_minute"],r["prefix_ready"]),(0,2,2*MIN))
    def test_gap_order_and_delayed_delivery(self):
        a=self.data()
        a["high"][5]=101.
        a["available_at"][7]=0
        r=self.label(a)
        self.assertEqual((r["raw_outcome"],r["observed_minutes"],r["first_gap_minute"]),(0,59,8))
        a["available_at"][1]=0
        self.assertEqual(self.label(a)["raw_outcome"],5)
        a["open"][0]=np.nan
        self.assertEqual(self.label(a)["raw_outcome"],4)
        a=self.data()
        a["high"][8]=101.
        a["available_at"][1]=75*MIN
        r=self.label(a)
        self.assertEqual(r["prefix_ready"],75*MIN)
    def test_partition_maturity(self):
        label=asof_labels(np.array([0,2,0,3]),np.array([6,4,10,7]),np.array([10,8,7,9]),
                          np.array([True,True,True,False]),10)
        np.testing.assert_array_equal(label,[6,2,5,7])
    def test_reject_duplicate_and_unavailable_ohlc(self):
        f=pd.DataFrame(dict(instrument_id=["x"],timestamp=[0],available_at=[MIN],open=[1.],close=[2.],high=[2.],low=[.8]))
        with self.assertRaises(ValueError): validate_minutes(pd.concat([f,f]))
        self.assertTrue(validate_minutes(f)[0])
        f.loc[0,"high"]=1.99
        self.assertFalse(validate_minutes(f)[0])
    def test_causal_features_and_missing_history(self):
        x=np.ones((100,1,1),dtype="float32")*.001
        m=np.ones_like(x,dtype=bool)
        m[32]=False
        p=dict(observed=m,values=x,active=m[:,:,0].copy())
        s,v,r=features(p)
        self.assertEqual(r[34,0],3)
        x[66:]=20
        s2,v2,r2=features(p)
        for a,b in [(s,s2),(v,v2),(r,r2)]:np.testing.assert_array_equal(a[:66],b[:66])
    def test_split_fit_scaling_and_zero_nesting(self):
        folds=list(months())
        self.assertEqual(len(folds),7)
        for a,b in zip(folds,folds[1:]): self.assertEqual(a[3],b[2])
        x=np.arange(40.).reshape(20,2)
        mean,sd=parameters(x[:12]);x[12:]=1e8
        m,s=parameters(x[:12])
        np.testing.assert_array_equal(m,mean);np.testing.assert_array_equal(s,sd)
        X=signed_design(x,np.zeros(20,dtype=int),np.arange(20),mean[None,:],sd[None,:])
        self.assertTrue((abs(X)<=3).all())
        prior=np.array([.15,.85])
        np.testing.assert_array_equal(side(prior,np.array([1.,-1.]),0),prior)
        beta=fit_side(X[:12],np.arange(12)>5,np.zeros(12))
        self.assertTrue((abs(beta)<=.1).all())


class CashTests(unittest.TestCase):
    def test_prior_capacity_common_decision(self):
        self.assertTrue(accepted(100,100,100))
        self.assertFalse(accepted(99,100,100))
        self.assertFalse(accepted(100,101,100))
        self.assertFalse(accepted(None,None,100))
    def test_holding_funding_timeout_and_fee_symmetry(self):
        s=settled_events([Settlement(HOUR+50,.001,80.)])
        args=(100.,100.,5*MIN,65*MIN,105.,"timeout",s)
        long,short=value(1,*args),value(-1,*args)
        self.assertAlmostEqual(long["gross"],-short["gross"])
        self.assertAlmostEqual(long["entry_fees"],.045)
        self.assertAlmostEqual(long["exit_slippage"],105*.00025)
        self.assertAlmostEqual(long["funding"],-.08)
        self.assertAlmostEqual(short["funding"],.08)
        self.assertAlmostEqual(long["net"],5-.08-(100+105)*.0007)
        self.assertAlmostEqual(short["net"],-5+.08-(100+105)*.0007)
        self.assertEqual(funding(5*MIN,HOUR,1,s),0)
        self.assertAlmostEqual(funding(5*MIN,HOUR+50,1,s),-.08)
        self.assertEqual(funding(HOUR+50,HOUR+60,1,s),0)
    def test_unknowns_and_marks(self):
        self.assertIsNone(funding(5*MIN,HOUR+MIN,1,{}))
        self.assertIsNone(funding(5*MIN,HOUR+MIN,1,{HOUR:Settlement(HOUR+20,.001,None)}))
        self.assertEqual(value(1,100,100,MIN,2*MIN,101,"mark",{})["exit_fees"],0.)
        self.assertIsNone(value(1,100,None,MIN,2*MIN,100,"timeout",{})["net"])
        for state in ("ambiguous","missing_exit","gap"):
            self.assertIsNone(value(-1,100,100,MIN,2*MIN,100,state,{})["net"])
        with self.assertRaises(ValueError):
            settled_events([Settlement(HOUR,.001,100),Settlement(HOUR+5,.01,100)])


if __name__=="__main__":
    unittest.main()
