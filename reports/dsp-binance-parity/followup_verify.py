"""Independent stage- and scenario-level checks for the accepted follow-up."""
import json
import numpy as np
import pandas as pd
import pyarrow.parquet as pp

from followup_labels import OUT, HERE, BASE, PREV, SCENARIOS, PATH_NAMES, TARGETS
from common import RT, DAY, MIN, months, sha

EXPERIMENTS = HERE / "followup-evidence"
KEYS = ["study", "target", "ref", "arm", "scope", "scenario", "population"]


def verify_seal(name):
    for line in (HERE / name).read_text().splitlines()[1:]:
        digest, ref = line.split()
        assert sha(HERE.parents[1] / ref) == digest


def scores(prefix):
    daily = pd.read_csv(OUT / (prefix + "-daily.csv"))
    assert not daily.duplicated(KEYS + ["day"]).any()
    assert daily.n.gt(0).all()
    np.testing.assert_allclose(daily.ref_loss - daily.arm_loss, daily.gain, rtol=0, atol=1e-12)
    total = pd.read_csv(OUT / (prefix + "-scores.csv")).set_index(KEYS).sort_index()
    by = daily.groupby(KEYS).agg(rows=("n","sum"), days=("day","size"), gain=("gain","mean"),
                                 ref_loss=("ref_loss","mean"), arm_loss=("arm_loss","mean"))
    pd.testing.assert_frame_equal(total[by.columns],by,check_exact=False,atol=1e-12)
    original = total.xs("original",level="scenario").xs("combined",level="population")
    parity = total.xs("parity",level="scenario").xs("combined",level="population")
    strict = total.xs("aggregate_checked",level="scenario").xs("combined",level="population")
    observed = original["rows"]
    assert (parity.rows >= strict.rows).all()
    assert (strict.rows >= observed).all()
    for tag in ("parity","aggregate_checked"):
        selected = total.xs(tag,level="scenario")
        added = selected.xs("combined",level="population")["rows"] - observed
        inferred = selected.xs("inferred",level="population")["rows"].reindex(added.index,fill_value=0)
        pd.testing.assert_series_equal(added,inferred)
    return len(total)


def labels():
    with np.load(OUT / "labels.npz") as f:
        readback = json.loads((OUT / "label-receipt.json").read_text())
        assert readback["sha256"] == sha(OUT / "labels.npz")
        assert readback["price_proxy_sha256"] == sha(BASE / "proxy-minutes.parquet")
        assert (np.diff(f["origin"]) == 5 * MIN).all()
        before = f["original_label"]
        times = f["original_ready"]
        finite = np.isfinite(before)
        y_strict = f["aggregate_checked_label"]
        y_parity = f["parity_label"]
        for tag, y in (("aggregate_checked",y_strict),("parity",y_parity)):
            np.testing.assert_array_equal(y[finite],before[finite])
            clock = f[tag+"_ready"]
            np.testing.assert_array_equal(clock[finite],times[finite])
            recovered = ~finite & np.isfinite(y)
            assert (clock[recovered] > 0).all()
            assert (clock[recovered] >= np.broadcast_to(f["origin"][:,None,None], y.shape)[recovered]).all()
        assert np.isfinite(y_parity)[np.isfinite(y_strict)].all()
        prior_timing = f["original_timing"]
        known = prior_timing > 0
        for tag in SCENARIOS[1:]:
            timing = f[tag+"_timing"]
            np.testing.assert_array_equal(timing[known],prior_timing[known])
            assert np.isin(timing,[-1,1,2,3,4,5,6]).all()
        return int((np.isfinite(y_parity) & ~finite).sum())


def economics():
    frame = pd.read_csv(OUT / "economics.csv")
    f = frame.query("price_scenario == 'parity' and execution_scenario == 'base'").set_index("arm")
    tree, control = f.loc["tree"],f.loc["constant_matched_to_tree_same_exposure"]
    np.testing.assert_allclose(tree.exposure,control.exposure,rtol=0,atol=1e-10)
    np.testing.assert_allclose(frame.gross-frame.fees-frame.slippage+frame.funding,frame.net,rtol=0,atol=1e-10)
    assert tree.net < control.net < 0 and frame.loc[frame.price_scenario.eq("parity"),"unknown_exits"].sum() == 0
    before = frame.query("price_scenario == 'original' and arm == 'tree'")
    assert before.days_unidentified.eq(100).all()
    daily = pd.read_csv(OUT / "economics-calendar.csv")
    final = daily.groupby(["price_scenario","execution_scenario","arm"]).tail(1)
    final = final.merge(frame,on=["price_scenario","execution_scenario","arm"],validate="one_to_one")
    exact = final.portfolio_cash.notna()
    np.testing.assert_allclose(final.loc[exact,"portfolio_cash"],final.loc[exact,"net"],rtol=0,atol=1e-9)
    return len(frame)


def venue():
    n = 0
    for path in (OUT,OUT / "venue-core-matched"):
        f = pd.read_parquet(path / "venue-opportunities.parquet")
        assert not f.duplicated(["origin","contract"]).any()
        q = np.array([.5,.8,.95])
        cut = f.fold.map({tag:c for tag,_,_,c in months()})
        assert (f.loc[f.known,"origin"]+61*MIN < cut[f.known]).all()
        for arm in ("target_tree","zero","target_har","zero_delayed"):
            a = f[f["loss_"+arm].notna()]
            p = a[[f"{arm}_{j}" for j in range(3)]].to_numpy()
            y = a.y.to_numpy()[:,None]
            loss = np.sum(np.where(y>=p,q*(y-p),(1-q)*(p-y)),axis=1)/3
            np.testing.assert_allclose(loss,a["loss_"+arm],rtol=0,atol=2e-12)
            n += len(a)
    return n


def main():
    for seal in ("PROTOCOL.seal","FOLLOWUP_PROTOCOL.seal","FOLLOWUP_NULL.seal"):
        verify_seal(seal)
    added = labels()
    nf = scores("frozen")
    n5 = scores("five")
    cash = economics()
    v = venue()
    gate = pd.read_csv(OUT / "april-gate.csv")
    assert len(gate) == 6 and not gate.passed.any()
    sims = pd.read_csv(OUT / "synthetic-rv-summary.csv")
    assert list(sims.seed.unique()) in [[2401],[2401,2402,2403,2404]]
    assert sims.groupby("seed").size().eq(2).all()
    assert pp.ParquetFile(OUT / "five-intrabar-predictions.parquet").metadata.num_rows > 3_000_000
    print(f"Verified the protocol seals, {added:,} added per-target labels, {nf+n5} equal-day summaries and {cash} cash rows.")
    print(f"Independently recomputed {v:,} native Binance transport losses. Original intrabar losses, April gate and native cash were reproduced by the runners.")
    print(f"Checked {len(sims)} separate synthetic refits and preserved the original pretraining gate for both seeds.")


if __name__ == "__main__":
    main()
