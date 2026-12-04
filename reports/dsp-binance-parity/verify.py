"""Verify the frozen forecasts, coverage, scores and price anchors."""
import hashlib
import unittest
import numpy as np
import pandas as pd

from replay import BASE, HERE, OHLC, MAY, MIN, project, consistent, verify_direction

CLASSES = ("upper", "lower", "neither", "ambiguous")
DAY = 1440 * MIN


class PriceFixture(unittest.TestCase):
    def test_fill_uses_earlier_pair_and_never_uses_an_inferred_anchor(self):
        def series(values):
            return np.array(values, dtype=float).reshape(-1, 1)
        native = {k: series([np.nan, 200, np.nan, np.nan, 600]) for k in OHLC}
        native["available_at"] = np.array([0, MAY + 2 * MIN, 0, 0, MAY + 5 * MIN]).reshape(-1, 1)
        donor = {k: series([10, 100, 110, 125, 150]) for k in OHLC}
        result, use, anchor = project(MAY, native, donor)
        np.testing.assert_array_equal(use.ravel(), [False, False, True, True, False])
        np.testing.assert_array_equal(anchor[use], [1, 1])
        np.testing.assert_allclose(result["close"].ravel(), [np.nan, 200, 220, 250, 600])
        np.testing.assert_array_equal(result["available_at"][use], [MAY + 3 * MIN, MAY + 4 * MIN])

        agg = {k: np.array([[value]]) for k, value in zip(OHLC, (190, 600, 188, 600))}
        agg["official"] = np.array([[True]])
        _, rejected, checked, conflict = consistent(native, result, use, agg)
        self.assertEqual((checked, conflict), (1, 0))
        self.assertFalse(rejected.any())
        agg["low"][0, 0] = 100
        agg["high"][0, 0] = 550
        strict, rejected, checked, conflict = consistent(native, result, use, agg)
        self.assertEqual((checked, conflict), (1, 1))
        np.testing.assert_array_equal(rejected, use)
        np.testing.assert_array_equal(strict["close"], native["close"])

    def test_receipt_delayed_past_proxy_close_uses_previous_anchor(self):
        def series(values):
            return np.array(values, dtype=float).reshape(-1, 1)
        native = {k: series([20, 50, np.nan, np.nan]) for k in OHLC}
        native["available_at"] = np.array([MAY + MIN, MAY + 3 * MIN + 1, 0, 0]).reshape(-1, 1)
        donor = {k: series([10, 10, 12, 14]) for k in OHLC}
        result, use, anchor = project(MAY, native, donor)
        np.testing.assert_array_equal(anchor[use], [0, 1])
        np.testing.assert_allclose(result["close"][use], [24, 70])


def verify():
    protocol = HERE / "PROTOCOL.seal"
    for line in protocol.read_text().splitlines()[1:]:
        digest, name = line.split()
        assert hashlib.sha256((HERE.parents[1] / name).read_bytes()).hexdigest() == digest

    z = pd.read_parquet(BASE / "outcome-comparison.parquet")
    ref = pd.read_parquet(verify_direction(), columns=list(z.columns[:9]))
    ref = ref.loc[~ref.outcome.isin(["immature", "ineligible"])].reset_index(drop=True)
    pd.testing.assert_frame_equal(z[ref.columns], ref, check_dtype=True)
    assert not z.duplicated(["coin", "origin"]).any()
    assert z.original.astype(str).equals(z.outcome.astype(str))

    proxy = pd.read_parquet(BASE / "proxy-minutes.parquet")
    assert not proxy.duplicated(["coin", "minute"]).any()
    assert proxy.anchor_minute.lt(proxy.minute).all()
    assert proxy.anchor_available_at.le(proxy.minute + MIN).all()
    assert (proxy.minute % MIN == 0).all()
    assert np.isfinite(proxy[list(OHLC)]).all().all()
    assert proxy.low.le(proxy[["open", "close"]].min(axis=1)).all()
    assert proxy.high.ge(proxy[["open", "close"]].max(axis=1)).all()
    observed = z.outcome.isin(CLASSES)
    scenarios = ["original", "requested_parity", "only_aggregate_consistent"]
    for s in scenarios:
        assert np.array_equal(z.loc[observed, s], z.loc[observed, "outcome"])

    counts = pd.read_csv(BASE / "coverage.csv").set_index("scenario")
    for s in scenarios:
        known = z[s].isin(CLASSES)
        assert tuple(counts.loc[s]) == (len(z), observed.sum(), (known & ~observed).sum(), (~known).sum())

    scores = pd.read_csv(BASE / "scores.csv")
    compared = 0
    for s in scenarios:
        for metric, labels in [("conditional", CLASSES[:2]), ("four_class", CLASSES)]:
            use = z[s].isin(labels)
            for pop, rows in [("combined", use), ("observed", use & observed), ("inferred", use & ~observed)]:
                if not rows.any():
                    continue
                q = z.loc[rows]
                up = q[s].eq("upper").astype(float)
                published = scores.query("scenario == @s and metric == @metric and population == @pop").iloc[0]
                got = {}
                for arm, p in [("neutral", 0.5), ("prior", q.prior), ("adjusted", q.adjusted)]:
                    if metric == "conditional":
                        error = (up - p) ** 2
                    else:
                        error = (up - q.hit * p) ** 2
                        error += (q[s].eq("lower") - q.hit * (1 - p)) ** 2
                        error += (q[s].eq("neither") - q.neither_p) ** 2
                        error += (q[s].eq("ambiguous") - q.ambiguous_p) ** 2
                    daily = error.groupby(q.origin // DAY).mean()
                    assert len(daily) == published.days
                    got[arm] = daily.mean()
                    np.testing.assert_allclose(got[arm], published[f"loss_{arm}"], rtol=0, atol=1e-14)
                assert len(q) == published.n
                np.testing.assert_allclose(got["prior"] - got["adjusted"], published.gain, rtol=0, atol=1e-14)
                compared += 1
    assert compared == len(scores)
    print(f"Verified the protocol seal, {len(z):,} frozen predictions, {len(proxy):,} distinct causal proxy minutes, and {compared} independent daily-weighted score rows.")


if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PriceFixture))
    if not result.wasSuccessful():
        raise SystemExit(1)
    verify()
