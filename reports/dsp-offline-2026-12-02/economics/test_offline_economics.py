import unittest

import numpy as np
import pandas as pd

from adjudicate import CASES,OHLCV,OUT,RAW,candle,load_json,matches,native_five,ticks
from reprice import patch_rows


class HistoricalCorrection(unittest.TestCase):
    def test_patch_preserves_originals_order_and_unrelated_legs(self):
        x=pd.DataFrame(dict(origin=[3,1],coin=["Y","X"],entry=[2.,np.nan],exit=[3.,5.]))
        for field in ("mark1","mark2","mark3"):x[field]=np.nan
        x["side"]=[-1,1]
        evidence=pd.DataFrame([dict(origin=1,coin="X",entry=4.,exit=5.,mark1=4.2,mark2=np.nan,mark3=4.9)])
        out=patch_rows(x,evidence)
        pd.testing.assert_series_equal(out["side"],x["side"])
        self.assertEqual(list(out.entry),[2.,4.])
        self.assertTrue(np.isnan(out.mark2).all())
        self.assertTrue(pd.isna(x.entry.iloc[1]))
        with self.assertRaises(AssertionError):
            patch_rows(x,evidence.assign(exit=99))

    def test_conflicting_trade_count_volume_and_price_do_not_validate(self):
        fake=pd.DataFrame(dict(px=[2.,3.,1.,1.5],sz=[.01,.02,.03,.04]))
        original=candle(fake)
        self.assertTrue(matches(original,original))
        for k in ("open","high","low","close","volume","count"):
            self.assertFalse(matches(original,{**original,k:original[k]+.01}))

    def test_real_adjudication_reconciles_every_published_minute(self):
        result=pd.read_parquet(OUT/"minute-corrections.parquet")
        for row in CASES.itertuples():
            native,_=native_five(row)
            series=result.query("instrument_id==@row.coin and timestamp>=@row.origin and timestamp<@row.origin+300000")
            if not native:
                self.assertEqual(len(series),0)
                continue
            fills,meta,gaps=ticks(row.origin,row.sym)
            self.assertTrue(matches(candle(fills),native))
            self.assertEqual(gaps,0)
            self.assertEqual(len(series),5)
            for item in series.itertuples():
                observed=candle(fills[fills.minute==item.timestamp])
                self.assertTrue(all(getattr(item,k)==observed[k] for k in OHLCV))
                self.assertEqual(item.archival_retrieval_ms,meta["received_ms"])
                self.assertEqual(item.available_at,max(item.timestamp+60_000,
                                 item.matched_historical_receipt_ms if pd.notna(item.matched_historical_receipt_ms) else 0))
        out=pd.read_parquet(OUT/"outcomes.parquet")
        silent=out[out.coin.str.endswith(":TRUMP")].iloc[0]
        self.assertTrue(np.isnan(silent.exit) and np.isnan(silent.mark3))


if __name__=="__main__":
    unittest.main()
