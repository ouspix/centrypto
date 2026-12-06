"""Regression tests for matching, causal inputs and independent score reconstruction."""
import unittest

import numpy as np
import pandas as pd

from feature_tests import leave_one_out, volume_ratio
from legacy import attach_old
from ranking import make_groups
from scaling import nested_rows
from warning_data import FORECAST_KEYS, MIN, OUT, frame


class TestReplay(unittest.TestCase):
    def test_exact_budget_and_distinct_catches(self):
        ledger = pd.read_parquet(OUT / "alerts.parquet")
        official = pd.read_csv(OUT / "scorecard.csv").query("scope=='all'").set_index("arm")
        for arm, x in ledger.groupby("arm"):
            assert len(x) == x.origin.nunique() == 5098
            candidate = x[x.episode.gt(0)]
            earliest = candidate.sort_values(["origin", "asset"]).drop_duplicates("episode")
            self.assertEqual(len(earliest), official.loc[arm, "catches"])
            self.assertEqual(int(x.no_crossing.sum()), official.loc[arm, "false"])
            self.assertTrue(((earliest.cross_lo - earliest.origin) >= MIN + 1000).all())
            self.assertTrue(((earliest.cross_hi - earliest.origin) < 5 * MIN).all())
        by_budget = ledger.groupby("arm").origin.agg(tuple)
        self.assertTrue(all(v == by_budget.iloc[0] for v in by_budget))

    def test_nested_budgets_exclude_unknowns(self):
        x = frame("train")
        sizes = nested_rows(x)
        self.assertTrue(np.all(np.isin(sizes["180k"], sizes["600k"])))
        self.assertTrue(np.all(np.isin(sizes["600k"], sizes["all"])))
        self.assertTrue(x.iloc[sizes["all"]].target.ge(0).all())

    def test_volume_is_trailing_only(self):
        x = np.arange(70, dtype=float)[:, None] + 1
        z = volume_ratio(x)
        self.assertAlmostEqual(float(z[60, 0]), np.log1p(61) - np.log1p(np.mean(x[:60])), places=6)
        x[65:] = 9999
        np.testing.assert_array_equal(z[:65], volume_ratio(x)[:65])
        x[:13] = np.nan
        self.assertTrue(np.isnan(volume_ratio(x)[60, 0]))

    def test_legacy_has_delay_expiry_and_no_future_values(self):
        old = pd.DataFrame(dict(origin=[0, 5 * MIN, 10 * MIN], asset=[1, 1, 1],
                                **{k: [5.0, np.nan, 99.0] for k in FORECAST_KEYS}))
        q = pd.DataFrame(dict(origin=[MIN, 5 * MIN, 6 * MIN, 7 * MIN, 10 * MIN, 11 * MIN],
                              asset=[1] * 6))
        feature = attach_old(q, old, delay=1)
        np.testing.assert_array_equal(feature.legacy_timing, [5, 5, 5, np.nan, np.nan, 99])
        np.testing.assert_array_equal(feature.age_legacy_timing, [0, 4, 5, -1, -1, 0])
        old.loc[2, "legacy_timing"] = -111
        np.testing.assert_array_equal(attach_old(q, old, 1).legacy_timing[:5], feature.legacy_timing[:5])

    def test_peers_exclude_target_and_preserve_clock(self):
        q = pd.DataFrame(dict(origin=[0, 0, 0, MIN, MIN], asset=[0, 1, 2, 0, 1]))
        features = leave_one_out(q, np.array([4., 2., 6., 88., 99.]))
        np.testing.assert_array_equal(features, [4, 5, 3, np.nan, np.nan])
        features = leave_one_out(q, np.array([-1000., 2., 6., 88., 99.]))
        self.assertEqual(features[0], 4)

    def test_ranking_drops_clocks_with_unknown_rivals(self):
        f = pd.DataFrame(dict(origin=[0, 0, 1, 1, 2], asset=[0, 1, 0, 1, 0], target=[1, 0, 1, -1, 1]))
        groups = make_groups(f)
        self.assertEqual(len(groups), 1)
        np.testing.assert_array_equal(groups[0, :2], [0, 1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
