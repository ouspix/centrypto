"""Regression checks for receipt-time inputs, mark exits and funding."""
import json
import sqlite3
import zlib
import unittest

import numpy as np

from sources import candles, causal_inputs, SYMBOLS, MINUTE, HOUR, DAY, ms
from shadow_market import ForwardMarket
from autonomous_replay import minute
from settings import MODES


class ForwardChecks(unittest.TestCase):
    def test_candle_revisions_stop_at_five_second_deadline(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE observation(source,symbol,event_ms,received_ms,payload)")
        start = ms("2026-12-01T00:00:00Z")
        deadline = start+5*MINUTE+5000
        for book,received,v in (("candle_asof",deadline-1,1),("candle_asof",deadline,2),
                                ("candle_asof",deadline+1,3),("candle_observed",deadline+1,3)):
            blob = zlib.compress(json.dumps(dict(t=start,s="BTC",o=v,h=v,l=v,c=v,v=0)).encode())
            db.execute("INSERT INTO observation VALUES(?, 'BTC', ?, ?, ?)",(book,start,received,blob))
        asof,observations,truth = candles(db,"BTC",start,start+5*MINUTE)
        self.assertEqual(asof[0,0],2)
        self.assertEqual(observations[0],deadline)
        self.assertEqual(truth[0,0],3)

    def test_publication_first_visibility(self):
        stamp = ms("2026-12-01T00:00:00Z")
        shape = (len(SYMBOLS), (DAY+HOUR)//MINUTE, 5)
        tape = np.full(shape,np.nan)
        for symbol in ("BTC","ETH"):
            level = 100+np.arange(shape[1])*.01
            tape[SYMBOLS.index(symbol)] = np.column_stack([level,level+.1,level,level+.05,np.ones(len(level))])
        start = stamp+DAY
        before = start+5*MINUTE+5000
        later = start+10*MINUTE+5000
        from sources import iso
        stories = [dict(publication_utc=iso(before-60_000),available_utc=iso(before+1),
                        expiry_utc=iso(before+HOUR),asset_symbols=["BTC"])]
        decisions,x,history,_ = causal_inputs(tape,stamp,start,start+HOUR,stories,
                                               np.arange(start-4*HOUR,start+HOUR,5*MINUTE))
        btc = decisions["asset"]==SYMBOLS.index("BTC")
        rows = {r["at"]:i for i,r in enumerate(decisions) if btc[i]}
        self.assertFalse(x[rows[before],-3])
        self.assertTrue(x[rows[later],-3])
        self.assertTrue(history[rows[later],-1,-3])
        self.assertFalse(history[rows[later],-2,-3])

    def test_first_sampled_mark_determines_exit_and_oracle_prices_funding(self):
        begin = ms("2026-12-02T00:00:00Z")
        tape = np.full((1,121,5),100.,dtype=float)
        marks = np.zeros((1,121*6,3))
        t = begin+np.arange(121*6)*10_000+2000
        marks[0,:,0],marks[0,:,1],marks[0,:,2] = t,100.,90.
        # Stop and target occur inside the same minute. The target is observed first.
        idx = 6*64+1
        marks[0,idx:idx+2,1] = [94.,104.]
        tape[0,65,:4]=97.
        rates={0:{begin+HOUR:.001}}
        spec={"oracle_max_delay_seconds":15,"mark_max_gap_seconds":20}
        market=ForwardMarket(tape,begin,marks,rates,True,spec)
        start=minute(begin)
        trade=market.execute(0,-1,begin+5000,start+120,"base",100.,150.,95.,103.5,None,True)
        self.assertEqual((trade["entry"],trade["end"]),(start+1,start+65))
        self.assertEqual(trade["trigger_receipt_ms"],int(t[idx]))
        self.assertEqual(trade["reason"],2)
        self.assertAlmostEqual(trade["sold"],97.*(1+MODES["base"][1]))
        self.assertAlmostEqual(trade["funding"],.135)
        self.assertTrue(market.path_status(trade)["fully_priced"])
        valuation = market.valuation([trade],begin,begin+120*MINUTE,close_book=True)[0]
        self.assertAlmostEqual(valuation[-1]-valuation[0],trade["net"])


if __name__ == "__main__":
    unittest.main()
