"""Regression fixtures for the six review corrections. No market orders or downloads."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import retry_archive
from dense_panel import ar, FUNDING_VALUATION, settlement_series
from panel import payoff
from payoff_eval import account
from score_dense import development_threshold
from strict_dense import first_endpoint, endpoint_evidence, corner_panels, price_corners


class ReviewTests(unittest.TestCase):
    def test_exact_time_and_ties(self):
        tape=(np.array([1999,2000,2000,2001,60000]),np.array([1.,10.,11.,80.,90.]),np.arange(5))
        arc=SimpleNamespace(segment=lambda *args: tape)
        point=first_endpoint(arc, "BTC", 0, 2000, ar.MIN)
        self.assertEqual((point.status,point.time,point.low,point.high),("tied",2000,10.,11.))
        for seg,label in ((None,"missing"),("conflict","conflict"),((np.array([]),[],[]),"empty")):
            arc.segment=lambda *args: seg
            self.assertEqual(first_endpoint(arc,"BTC",0,2000,ar.MIN).status,label)
        self.assertEqual(first_endpoint(arc,"BTC",0,2000,2000).status,"immature")
        self.assertEqual(first_endpoint(arc,"BTC",0,2000,3000).status,"immature")

    def test_all_tied_prices_inside_bounds_after_costs(self):
        for side in (0,1):
            for slip in (2.5,5):
                row=SimpleNamespace(entry_low=99.,entry_high=101.,exit_low=102.,exit_high=104.,
                                    side=side,factor=.12)
                corners=price_corners(row,slip)
                def net(p,q):
                    return payoff(np.asarray(p),np.asarray(q),np.asarray(.12),4.5,slip)[0][...,side]
                grid=net(np.linspace(99,101,17)[:,None],np.linspace(102,104,17))
                np.testing.assert_allclose([net(*p) for p in corners],[grid.min(),grid.max()])

    def test_release_timed_positions_before_next_order(self):
        def replay(first_status):
            origins=np.array([0,5,6])*ar.MIN
            rows=pd.DataFrame(dict(origin=origins,coin=0,horizon=5,h=0,side=0,score=1.,
                                   status=[first_status,"unique","unique"],entry_time=origins+2000,
                                   exit_time=origins+5*ar.MIN,entry_low=100.,entry_high=[101.,100.,100.],
                                   exit_low=100.,exit_high=100.,factor=0.))
            if first_status=="unknown_funding":
                rows.loc[0,"factor"]=np.nan
            if first_status=="missing_exit":
                rows.loc[0,["exit_time","exit_low","exit_high"]]=np.nan
            for panel in corner_panels(rows,"base"):
                stats,trace=account(rows,panel,"early","base",0,20*ar.MIN)
                yield stats,trace
        for first,state in (("bounded","priced"),("unknown_funding","unknown")):
            for summary,trace in replay(first):
                self.assertEqual(trace.status.tolist(),[state,"priced","blocked"])
                self.assertEqual(summary["unknown"],int(first=="unknown_funding"))
        for summary,trace in replay("missing_exit"):
            self.assertEqual(trace.status.tolist(),["unknown","blocked","blocked"])
            self.assertTrue(np.isnan(summary["roi_pct"]))

    def test_verified_cancellation_has_no_trade(self):
        class Market:
            def segment(self, symbol, minute):
                return (np.array([],dtype=int),np.array([]),[]) if minute==0 else None
        row=SimpleNamespace(coin=0,origin=0,horizon=5,entry=np.nan,exit=np.nan)
        rec=endpoint_evidence(row,Market(),None,10*ar.MIN)
        self.assertEqual((rec["status"],rec["exit_status"]),("cancelled","missing"))

    def test_threshold_uses_one_maximum_per_eligible_clock(self):
        scores=np.array([[[[1.,2.],[100.,100.]]],[[[3.,4.],[5.,8.]]],[[[200.,200.],[200.,200.]]]])
        mask=np.array([[[1,0]],[[1,1]],[[0,0]]],dtype=bool)
        self.assertAlmostEqual(development_threshold(scores,mask),np.quantile([2.,8.],.95))
        self.assertEqual(development_threshold(scores,mask&False),np.inf)

    def test_funding_uses_pre_hour_nonempty_native_close(self):
        hour=60*ar.MIN
        book=SimpleNamespace(funding={("BTC",hour):(hour+1,.002)},
                             ohlcv=lambda symbol,t: (100,103,98,101.,1.) if t==hour-2*ar.MIN else None)
        times,value,known=settlement_series(book,"BTC",hour,hour)
        self.assertEqual(times[0],hour+1)
        self.assertTrue(known[0])
        self.assertAlmostEqual(value[0],.002*101.)
        self.assertIn("ten minutes",FUNDING_VALUATION)

    def test_fresh_recovery_fetch_and_idempotent_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            original=root/"new"/"study"/"earlier-archive"
            ssd=root/"ssd"/"nested"
            synthetic=root/"fixture.parquet"
            pd.DataFrame(dict(coin=["BTC"],crossed=[True],price=[100.],size=[1.],trade_id=[1],
                         timestamp=[pd.Timestamp("2025-11-18 00:00:02Z")],dex=["hyperliquid"],
                         quote_symbol=["USDC"],asset_class=["perp"])).to_parquet(synthetic,coerce_timestamps="us")
            date="2025-11-18"
            item=dict(path=f"raw/{date}.parquet",size=synthetic.stat().st_size,
                      lfs=dict(oid=retry_archive.archive.digest(synthetic)))
            catalog=root/"catalog.json"
            catalog.write_text(json.dumps([item]))
            def transfer(command,**kwargs):
                shutil.copyfile(synthetic,command[command.index("-o")+1])
                return SimpleNamespace(returncode=0,stderr="")
            with patch.object(retry_archive,"PREVIOUS",original),patch.object(retry_archive.archive,"OUT",original), \
                 patch.object(retry_archive.archive,"CAT",catalog),patch.object(sys,"argv",["retry","--fast-raw",str(ssd)]), \
                 patch.object(retry_archive.subprocess,"run",side_effect=transfer) as fetch,redirect_stdout(StringIO()):
                retry_archive.main()
                retry_archive.main()
            self.assertEqual(fetch.call_count,1)
            rec=json.loads((original/"marks"/(date+".json")).read_text())
            self.assertEqual(rec["status"],"verified")
            self.assertEqual(rec["raw_sha256"],item["lfs"]["oid"])
            self.assertEqual((ssd/(date+".parquet")).stat().st_size,item["size"])


if __name__=="__main__":
    unittest.main(verbosity=2)
