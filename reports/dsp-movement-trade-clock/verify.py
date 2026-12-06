"""Crossing boundary and trade-validation regression checks."""
import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd

from exact_replay import validate
from paired_bounds import interval_gain
from warning_data import MIN


class TestClock(unittest.TestCase):
    def test_inclusive_minute_lead_exclusive_end(self):
        for crossing, expected in ((60_999, 0), (61_000, 1), (299_999, 1), (300_000, 0)):
            self.assertEqual(interval_gain(2, ([], [0]), [(crossing, crossing)], True), (expected, expected))

    def test_shared_possible_crossing_is_not_two_independent_outcomes(self):
        self.assertEqual(interval_gain(2, ([0], [0]), [(60_000, 119_999)], False), (0, 0))
        self.assertEqual(interval_gain(2, ([], [0]), [(60_000, 119_999)], True), (0, 1))

    def test_matched_trade_clock_and_duplicate_rejection(self):
        r = SimpleNamespace(symbol="BTC", origin=0, anchor_price=100, band_bp=50, first_hit_mask=2)
        d = pd.DataFrame(dict(coin="BTC", dex="hyperliquid", asset_class="perp", quote_symbol="USDC",
                              trade_id=np.arange(5), seq=np.arange(5), event_ms=np.arange(5)*MIN+999,
                              size=1., price=[100, 101, 100, 100, 101]))
        px = np.array(d.price)
        bars = np.column_stack((px, px, px, px, np.ones(5)))
        status, data = validate(r, d, bars, None)
        self.assertEqual(status, "five_native_ohlcv_minutes")
        self.assertEqual(data["exact_ms"], 60_999)
        d.loc[4, "trade_id"] = 3
        self.assertEqual(validate(r, d, bars, None)[0], "invalid_trade_identity_or_values")

    def test_singleton_minute_only_reuses_frozen_first_hit_proof(self):
        r = SimpleNamespace(symbol="BTC", origin=0, anchor_price=100, band_bp=50, first_hit_mask=4)
        prices = np.array([100., 101.])
        ticks = pd.DataFrame(dict(coin="BTC", dex="hyperliquid", asset_class="perp", quote_symbol="USDC",
                                  trade_id=[1, 2], seq=[1, 2], event_ms=[120_010, 120_020],
                                  size=1., price=prices))
        bars = np.tile([100., 100., 100., 100., 1.], (5, 1))
        bars[2] = [100, 101, 100, 101, 2]
        status, outcome = validate(r, ticks, bars, None, only_minute=2)
        self.assertEqual(status, "native_ohlcv_for_frozen_first_hit_minute")
        self.assertEqual(outcome["exact_ms"], 120_020)
        r.first_hit_mask = 6
        self.assertEqual(validate(r, ticks, bars, None, only_minute=2)[0],
                         "singleton_minute_not_verified")

    def test_withhold_first_touch_on_missing_prefix(self):
        r = SimpleNamespace(symbol="BTC", origin=0, anchor_price=100, band_bp=50, first_hit_mask=7)
        px = np.array([100, 100, 101, 100, 100], dtype=float)
        d = pd.DataFrame(dict(coin="BTC", dex="hyperliquid", asset_class="perp", quote_symbol="USDC",
                              trade_id=np.arange(5), seq=np.arange(5), event_ms=np.arange(5)*MIN+1,
                              size=1., price=px))
        bars = np.column_stack((px, px, px, px, np.ones(5)))
        bars[0] = np.nan
        self.assertEqual(validate(r, d, bars, None)[0], "insufficient_native_completeness")
        r.first_hit_mask = 4
        self.assertEqual(validate(r, d, bars, None)[0], "native_ohlcv_for_frozen_first_hit_minute")


if __name__ == "__main__":
    unittest.main(verbosity=2)
