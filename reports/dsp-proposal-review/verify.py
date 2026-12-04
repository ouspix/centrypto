"""Verify archived predictions, chronological boundaries and proposal accounting."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import unittest

import numpy as np
import pandas as pd
import torch

from journal_audit import asset_code, classify
from learning_curve import HERE, PRIOR, ZIP, archive_net, mature, pin, sample_origins
from score_proposals import score, value


class Regression(unittest.TestCase):
    def test_journal_requires_exact_venue_terms(self):
        self.assertEqual(asset_code("mainnet:perp:kPEPE"), asset_code("hyperliquid:mainnet:perp:kPEPE"))
        self.assertIsNone(asset_code("hyperliquid:mainnet:spot:BTC"))
        plan = dict(status="candidate",decisionPlan=dict(action="pass",horizonHours=4),
                    legs=[dict(instrumentId="mainnet:perp:BTC",side="buy",entryPrice=100,quantity=None)],
                    setup=dict(stopPrice=90,targetPrice=120,holdHours=4,entryExpiresAt="2026-12-01T04:00:00Z",
                               strategyVersion="desk-discretionary-1"))
        t = datetime(2026,12,1,tzinfo=timezone.utc)
        self.assertEqual(classify(plan,t,{"btc"})[0],"missing_original_entry_or_quantity")
        plan["legs"][0]["quantity"] = 1
        self.assertEqual(classify(plan,t,{"btc"})[1],("desk-discretionary-1",4,"pass"))

    def test_proposal_common_unknown_and_delay(self):
        config = dict(blind_salt="fixture",blind_take_probability=.5)
        filled = dict(state="filled", entry_price=100,exit_price=102,entry_fee_bp=5,exit_fee_bp=5,
                      additional_cost_usdc=.1,settled_funding_cash_usdc=-.2)
        missing = dict(state="missing_exit")
        self.assertAlmostEqual(value(filled,"buy",2,100)[0],3.498)
        short = filled | dict(exit_price=98)
        self.assertAlmostEqual(value(short,"sell",2,100)[0],3.502)
        idea = dict(id="fixture-a",utc_date="2026-12-01",quantity=2,entry_limit=100,
                    side="buy",original=True,assisted=False,packet_ok=True,base=filled,delay=missing)
        equal = idea | dict(id="fixture-b",packet_ok=False,base=missing)
        result,_ = score([idea,equal],config)
        pair = result["base"]["assisted_minus"]["original"]
        self.assertEqual(pair["unresolved"],0)
        self.assertAlmostEqual(pair["profits_forgone"],3.498)
        self.assertEqual(result["delay"]["assisted_minus"]["original"]["unresolved"],1)
        self.assertIsNone(result["delay"]["assisted_minus"]["original"]["net_bp_per_opportunity"])
        with self.assertRaises(ValueError):
            score([idea,idea],config)

    def test_clock_and_fixed_training_budget(self):
        t = np.ones((3,1), dtype=bool)
        mask = mature(np.arange(3),(t,t,np.array([[1],[2],[3]]),np.ones((3,1))),2)
        np.testing.assert_array_equal(mask[:,0], [True,False,False])
        for n in (8000,16000,32000):
            sample = sample_origins(np.arange(n),6144,np.random.default_rng(7))
            self.assertEqual(len(set(sample)),6144)

    def test_future_feature_rows_not_consumed(self):
        torch.set_num_threads(2)
        x = [torch.randn(170,2,4) for _ in range(3)]
        active = torch.ones(170,2,dtype=torch.bool)
        Model = archive_net(torch.device("cpu"),x,active)
        model = Model(32,False,True,False).eval()
        with torch.no_grad():
            before = model(torch.tensor([150]),True)
            for values in x:
                values[151:] *= 10000
            active[151:] = False
            torch.testing.assert_close(before,model(torch.tensor([150]),True),rtol=0,atol=0)


def verify_tape(path):
    y = pd.read_parquet(path/"predictions.parquet")
    assert len(y) == 335834 and not y.duplicated(["origin","asset"]).any()
    assert (y.label_end > y.origin).all()
    scores = pd.read_csv(path/"scores.csv")
    fits = pd.read_csv(path/"fits.csv")
    assert len(fits) == 18 and fits.sampled_dates.min() == 29 and fits.sampled_dates.max() == 113
    bounds = pd.to_datetime(y.month+"-01", utc=True) + pd.offsets.MonthBegin(1)
    assert (y.label_end < bounds.astype("int64")//1_000_000).all()
    for arm in scores.arm.unique():
        q = y[[f"{arm}_q{i}" for i in (50,80,95)]].to_numpy()
        np.testing.assert_allclose(pin(y.actual.to_numpy(),q),y[arm+"_loss"],atol=1e-10)
    dates = y.origin // 86_400_000
    actual = (y.frozen_loss - y.blend112_loss).groupby(dates).mean().mean()
    row = scores.query("cohort=='all' and month=='pooled' and arm=='blend112' and comparator=='frozen'").iloc[0]
    np.testing.assert_allclose(actual,row.gain_bp,atol=1e-12)

    # Reproduce the older published 75/25 result independently of the refits.
    panel = ZIP/"panel"
    origin = np.load(panel/"times.npy")
    active = np.load(panel/"active.npy")
    mask = np.load(panel/"target_mask.npy")[...,0]
    ends = np.load(panel/"label_end.npy")[...,0]
    target = np.load(panel/"targets.npy")[...,0]
    ix = np.load(PRIOR/"indices.npz")
    import json
    splits = json.loads((PRIOR/"splits.json").read_text())["partitions"]
    published = pd.read_csv(HERE.parent/"dsp-five-minute-2026-12-01/forecast-comparisons.csv",header=0)
    prior = published[(published.iloc[:,0]=="risk")&(published.iloc[:,1]=="stack-filtered-gru")].iloc[0]
    for j, stage in enumerate(("confirmation","reserve")):
        rows = ix[stage]
        plausible = mature(rows,(active,mask,ends,target),splits[stage]["end_ms"])
        with np.load(ZIP/"predictions/current"/(stage+".npz")) as c, np.load(
             ZIP/"predictions/stack-filtered-gru"/(stage+".npz")) as b, np.load(
             ZIP/"predictions/gru-antialias"/(stage+".npz")) as raw:
            np.testing.assert_allclose(b["risk"], .75*c["risk"]+.25*raw["risk"], rtol=2e-7,atol=2e-6)
            obs = np.abs(target[rows][plausible])
            day = np.broadcast_to(origin[rows,None]//86_400_000,plausible.shape)[plausible]
            gain = pin(obs,c["risk"][plausible])-pin(obs,b["risk"][plausible])
            got = pd.Series(gain).groupby(day).mean().mean()
            np.testing.assert_allclose(got,float(prior.iloc[3+j]),atol=1e-10)
            print(f"Archived {stage} 75/25 gain reproduced: {got:+.8f} bp")
    print(f"Verified {len(y):,} common native rows, 18 fits, prediction losses and paired aggregation.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    arg = cli.parse_args()
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Regression))
    if not result.wasSuccessful():
        raise SystemExit(1)
    verify_tape(arg.out)
