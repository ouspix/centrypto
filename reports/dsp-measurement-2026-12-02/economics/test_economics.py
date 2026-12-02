import unittest
import numpy as np
import pandas as pd

from curves import calculate
from sources import DAY, MIN, ARMS


class EconomicReporting(unittest.TestCase):
    def fixtures(self):
        day=["2026-07-12","2026-07-13","2026-07-14"]
        start=int(pd.Timestamp(day[0],tz="UTC").timestamp()*1000)+5*MIN
        rows=[]
        for i in range(2):
            rows.append(dict(coin=f"c{i}",day=day[0],origin=start,side=[1,-1][i],entry=100.,
                exit=[103.,97.][i],capacity=100.,base_q80=40.,mark1=99.,mark2=105.,
                mark3=102.,**dict.fromkeys(ARMS,100.)))
        t=pd.DataFrame(rows)
        t["cash"]=0.
        c=pd.DataFrame(dict(scheduled=[4,4,4],active=4,signals=[2,0,0],
              submitted=[2,0,0],abstained=[2,4,4],uncertain_intentions=0),
              index=pd.Index(day,name="day"))
        return t,c

    def test_symmetric_price_pnl_cost_timing_and_scaled_paths(self):
        t,c=self.fixtures()
        a,day,path,_=calculate(t,c,"candidate",1.)
        b,_,scaled,_=calculate(t,c,"candidate",.67)
        self.assertAlmostEqual(a["net_usd"],6.-.28)
        self.assertAlmostEqual(path.iloc[0].complete_cash,-.14)
        self.assertAlmostEqual(path.iloc[0].gross_exposure,200.)
        self.assertAlmostEqual(path.iloc[0].net_exposure,0.)
        np.testing.assert_allclose(scaled.complete_cash,path.complete_cash*.67)
        np.testing.assert_allclose(scaled.complete_mtm,path.complete_mtm*.67)
        for k in ("complete_cash_drawdown","complete_peak_observed_gross","complete_mtm_exact_drawdown",
                  "complete_peak_abs_observed_net","complete_risk_budget","complete_calendar_downside_rms"):
            self.assertAlmostEqual(b[k],a[k]*.67)
        self.assertEqual(list(day.state),["accounted","zero_intentions","zero_intentions"])
        self.assertEqual(calculate(t,c,"candidate",1.01)[0]["insufficient_participation"],2)

    def test_missing_entries_exits_marks_and_pending_dates(self):
        t,c=self.fixtures()
        t.loc[0,"exit"]=np.nan
        t.loc[1,"entry"]=np.nan
        a,day,path,_=calculate(t,c,"candidate",1.)
        self.assertEqual((a["unknown_entries"],a["unknown_exits"],a["scored_positions"]),(1,1,0))
        self.assertAlmostEqual(a["known_unresolved_entry_cost"],.07)
        self.assertTrue(day.portfolio_cash_close.isna().all())
        self.assertTrue(np.allclose(day.known_cash_components_close,-.07))
        self.assertTrue(path.portfolio_mtm.isna().all())
        self.assertEqual(calculate(t,c,"cash",1.)[0]["terminal_carry_status"],"flat_for_acknowledged_intentions")
        t,c=self.fixtures()
        t.loc[0,"mark2"]=np.nan
        a,_,path,_=calculate(t,c,"candidate",1.)
        self.assertTrue(np.isnan(a["complete_mtm_exact_drawdown"]))
        self.assertEqual(a["missing_position_marks"],1)
        self.assertTrue(np.isnan(path.iloc[2].portfolio_mtm))
        c["mature"]=[4,4,0];c["future_or_immature"]=[0,0,4]
        c.loc[c.index[1],"uncertain_intentions"]=1
        _,day,_,_=calculate(t,c,"candidate",1.)
        self.assertEqual(day.state.tolist(),["accounted","unknown_portfolio","pending"])
        self.assertTrue(np.isnan(day.iloc[-1].complete_cash_flow))
        self.assertTrue(np.isfinite(day.iloc[1].acknowledged_book_close))


if __name__=="__main__":
    unittest.main()
