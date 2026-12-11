"""Regression checks for the native validation rule and the frozen account comparison."""
import unittest
import sys
import json
from pathlib import Path
import numpy as np
import pandas as pd
from target_windows import STUDY, ROOT, EVID, OUT, dataset, sha
from adjudicate_native import reconcile
sys.path.insert(0,str(STUDY))
import strict_dense as st

class NativeChecks(unittest.TestCase):
    def setUp(self):
        self.tape=pd.DataFrame(dict(event_ms=[1,1,2,3],price=[1.0,1.1,.8,1.2],size=[1.,2.,3.,4.],
                                    liquidation=[False,False,True,False]))
        self.bar=[1.1,1.2,1.0,1.2,10.]
    def test_flagged_extreme_keeps_volume_and_count(self):
        self.assertTrue(reconcile(self.tape,self.bar,4))
        self.assertFalse(reconcile(self.tape,self.bar,3))
        self.assertFalse(reconcile(self.tape,self.bar[:-1]+[7],4))
    def test_unflagged_discrepancy_fails(self):
        self.assertFalse(reconcile(self.tape.assign(liquidation=False),self.bar,4))
    def test_open_must_be_observed_at_first_ms(self):
        self.assertFalse(reconcile(self.tape,[1.05,*self.bar[1:]],4))

    def test_frozen_late_accounts_reproduced_before_overlay(self):
        old=dataset()
        ref=pd.read_csv(STUDY/"evidence/submission-strict-accounts.csv")
        for model in ("J0","J1"):
            g=old[(old.period=="late")&(old.seed==17)&(old.model==model)].sort_values("origin").copy()
            g["side"]=g.side.map({"long":0,"short":1})
            g["h"]=g.horizon.map({h:i for i,h in enumerate(st.HORIZONS)})
            for scenario in ("base","stress5"):
                for bound,panel in zip(("lower","upper"),st.corner_panels(g,scenario)):
                    a,trace=st.account(g,panel,"late",scenario,st.CUTS[4],st.CUTS[5])
                    base=ref[(ref.model==model)&(ref.seed==17)&(ref.period=="late")&
                             (ref.scenario==scenario)&(ref.bound==bound)&(ref.reservation=="period_end")].iloc[0]
                    self.assertListEqual(trace.status.to_list(),g.original_admission.to_list())
                    for key in ("net","gross","fees","slip","funding","unknown","blocked"):
                        self.assertAlmostEqual(a[key],base[key])
                    self.assertEqual(a["unknown"],5)

    def test_recovered_account_keys_and_cost_identity(self):
        x=pd.read_csv(EVID/"accounts.csv")
        self.assertEqual(len(x),48)
        self.assertTrue(x.unknown.eq(0).all())
        np.testing.assert_allclose(x.net,x.gross-x.fees-x.slip+x.funding,atol=1e-10)
        np.testing.assert_allclose(x.roi_pct,x.net/25)
        self.assertTrue(x[x.seed!=17].net.eq(0).all())
        path=OUT/"recovered-orders.parquet"
        manifest=json.loads((EVID/"manifest.json").read_bytes())["files"]
        self.assertEqual(sha(path),manifest[str(path.relative_to(ROOT))])
if __name__=="__main__":unittest.main(verbosity=2)
