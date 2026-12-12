"""Software fixtures and parity against the attached, independently calculated accounts."""
import json
import unittest

import numpy as np
import pandas as pd

from experiment import ar,EVID,H,MIN,ROOT,RUN
from replay_account import admission,fetch_prices
from endpoints import pick
from summarize import contrast

class StudyChecks(unittest.TestCase):
    def test_exact_cutoff_and_tied_prints(self):
        minute=60_000
        tape=(np.array([61999,62000,62000,70000]),np.array([5.,6.,7.,8.]),np.arange(4))
        self.assertEqual(pick(tape,minute,2),("tied",62000,6.,7.))
        self.assertEqual(pick(tape,minute,10),("unique",70000,8.,8.))
        self.assertEqual(pick(tape,minute,59)[0],"empty")
        self.assertEqual(pick(None,minute,2)[0],"missing")

    def test_overlap_cancellation_and_unknown_reservation(self):
        x=pd.DataFrame(dict(origin=[0,MIN,2*MIN,6*MIN],coin=[0,0,1,1],h=[0,0,0,0],ticket=range(4)))
        q=dict(status=np.array(["priced","cancelled","unknown_exit","priced"]),
               entry=np.array([2000,MIN+2000,2*MIN+2000,6*MIN+2000]),
               exit=np.array([5*MIN,np.nan,np.nan,11*MIN]))
        q.update(lower=np.array([[1.],[np.nan],[np.nan],[1.]]),upper=np.array([[2.],[np.nan],[np.nan],[2.]]))
        status,lo,hi=admission(x,q,20*MIN,"period_end")
        self.assertEqual(status.tolist(),["priced","blocked","unknown_exit","blocked"])
        self.assertEqual((lo[-1],hi[-1]),(2501.,2502.))
        x.loc[3,"origin"]=9*MIN
        self.assertEqual(admission(x,q,20*MIN,"window")[0][-1],"priced")

    def test_common_trade_prices_cancel(self):
        cols=["origin","coin","h","side","status","lower","upper"]
        a=pd.DataFrame([(0,0,0,0,"priced",1.,4.),(1,0,0,0,"priced",3.,9.)],columns=cols)
        b=pd.DataFrame([(0,0,0,0,"priced",1.,4.),(2,0,0,0,"unknown_exit",np.nan,np.nan)],columns=cols)
        c=contrast(a,b,1.)
        self.assertEqual(c.bound_low.sum(),3.)
        self.assertEqual(c.bound_high.sum(),9.)
        self.assertEqual(c.unknown_equiv.sum(),1.)

    def test_published_replay_at_both_price_bounds(self):
        path=ROOT/"reports/dsp-movement-to-payoff/full-pretest/endpoint-recovery/evidence"
        reference=pd.read_csv(path/"accounts.csv")
        all_orders=pd.read_csv(path/"recovered-status.csv")
        orig=all_orders.assign(h=all_orders.horizon.map({n:i for i,n in enumerate(H)}),
                               side=all_orders.side.map({"long":0,"short":1}))
        endpoints=[]
        for r in all_orders.itertuples():
            for leg,t,offset in (("entry",r.origin,2),("exit",r.origin+r.horizon*MIN,0)):
                endpoints.append((t,r.symbol,offset,*[getattr(r,leg+"_"+k) for k in ("status","time","low","high")],"test"))
        p=pd.DataFrame(endpoints,columns=["minute","symbol","offset","status","time","low","high","source"])
        tenth=p[p.offset==2].copy()
        tenth["offset"]=10
        p=pd.concat([p,tenth]).drop_duplicates()
        q=orig[["origin","coin","h","side"]].drop_duplicates().reset_index(drop=True).reset_index(names="ticket")
        prices=fetch_prices(q,p,"original")
        for (arm,period),x in orig.groupby(["model","period"]):
            g=x.merge(q,on=["origin","coin","h","side"]).sort_values("origin")
            end=ar.PIVOT if period=="early" else ar.END
            for label,slip in (("base",2.5),("stress5",5.)):
                s,lo,hi=admission(g,prices[2,slip],end,"period_end")
                check=reference.query("model==@arm and period==@period and seed==17 and scenario==@label").set_index("bound")
                np.testing.assert_allclose([lo[-1]-2500,hi[-1]-2500],check.net.loc[["lower","upper"]],atol=1e-10)
                self.assertEqual(int((s=="priced").sum()),check.loc["lower","priced"])

    def test_completed_folds_preserve_model_pairing_and_accounts(self):
        for fold in ("june","july-dev","original"):
            training=pd.read_csv(EVID/f"{fold}-training.csv")
            self.assertEqual(len(training),18)
            self.assertEqual(set(training["passes"]),{1,2})
            self.assertTrue(training.groupby(["seed","arm"]).size().eq(2).all())
            self.assertTrue(training.groupby("passes").actions.nunique().eq(1).all())
            book=pd.read_csv(EVID/f"{fold}-accounts.csv",dtype={"schedule":str})
            original=book[book.schedule=="original"]
            self.assertTrue(original.unknown.eq(0).all())
            self.assertEqual(set(book.schedule),{"original","original-common",*[str(i) for i in range(10)]})
            np.testing.assert_allclose(book.net_low,book.gross_low-book.fees_at_low-book.slip_at_low+
                                       book.funding_at_low,atol=1e-8)
            np.testing.assert_allclose(book.net_high,book.gross_high-book.fees_at_high-book.slip_at_high+
                                       book.funding_at_high,atol=1e-8)

if __name__=="__main__":
    unittest.main(verbosity=2)
