"""Independent clock, fallback and native comparator checks."""
import unittest
import numpy as np
import pandas as pd
from desk_common import OUT,AUDIT,DAY,MIN,RT,TABLE,accepted,sha,ROOT,HERE
from capacity import possible_first,adjudicate,NO_HIT


class ContractChecks(unittest.TestCase):
    def test_partial_aggregate_keeps_all_feasible_first_minutes(self):
        hit=np.array([[False,True,True,False,False],[True,True,True,True,True]])
        clear=np.ones_like(hit,dtype=bool)
        x=possible_first(hit,clear,np.array([True,False]),np.array([False,True]))
        np.testing.assert_array_equal(x,[2|4,NO_HIT])

    def test_actual_lead_uses_decision_second_and_preserves_ambiguity(self):
        f=pd.DataFrame(dict(first_hit_mask=[2,2,2,4,NO_HIT],
                            exact_trade_window=[False,True,True,False,False],
                            first_trade_hit_ms=[-1,61000,60999,-1,-1],
                            decision_ms=[1000]*5))
        g=adjudicate(f,0)
        np.testing.assert_array_equal(g.catch_low,[False,True,False,True,False])
        np.testing.assert_array_equal(g.catch_high,[True,True,False,True,False])
        np.testing.assert_array_equal(g.definite_late,[False,False,True,False,False])
        h=adjudicate(f,1)
        np.testing.assert_array_equal(h.catch_low,[False]*5)
        np.testing.assert_array_equal(h.catch_high,[False,False,False,True,False])


def verify():
    receipt=(HERE/"PROTOCOL.seal").read_text().splitlines()[1].split()
    assert sha(ROOT/receipt[1])==receipt[0]
    f=pd.read_parquet(OUT/"multiscale-opportunities.parquet")
    assert len(f)==790781
    assert (f.support&f.known).sum()==555636 and (~f.support&f.known).sum()==64932
    assert np.isfinite(f.filter(regex=r"^combined_\d$").to_numpy()).all()
    g=f[~f.support]
    np.testing.assert_array_equal(g[["reference_0","reference_1","reference_2"]].to_numpy(),
                                  g[["combined_0","combined_1","combined_2"]].to_numpy())
    assert g[["bound_low","bound_high"]].eq(0).all().all()
    native=f.loc[f.known].copy()
    pd.testing.assert_series_equal(native.groupby(native.origin//DAY).gain.mean().rename("gain"),
       (native.reference_loss-native.combined_loss).groupby(native.origin//DAY).mean().rename("gain"))
    fit=pd.read_csv(OUT/"multiscale-fit.csv")
    assert fit.groupby("fold").training_key_sha256.nunique().eq(1).all()
    d=pd.read_parquet(OUT/"alert-fixed-decisions.parquet")
    a=pd.read_parquet(OUT/"alert-native-adjudication.parquet")
    key=["origin","asset"]
    assert not d.duplicated(key).any() and not a.duplicated(key).any()
    assert (a.decision_ms==a.origin+1000).all()
    for arm in ("incumbent","timing"):
        assert d.loc[d[arm+"_capacity"],"origin"].is_unique and d.loc[d[arm+"_capacity"],"capacity_mature"].all()
    s=pd.read_csv(OUT/"alert-catch-bounds.csv").set_index(["mode","scope","delay"])
    for mode in ("capacity","matched"):
        delta=a["timing_"+mode].astype(int)-a["incumbent_"+mode].astype(int)
        for delay in (0,1):
            lo=a[f"catch_low{delay}"].to_numpy(dtype=int)
            hi=a[f"catch_high{delay}"].to_numpy(dtype=int)
            left=np.where(delta>=0,lo,hi)*delta
            right=np.where(delta>=0,hi,lo)*delta
            assert np.array_equal(np.array([left.sum(),right.sum()]),s.loc[(mode,"all",delay),["lower","upper"]])
    chart=pd.read_csv(OUT/"sign15-fit.csv")
    fold_start={tag:b for tag,a,b,c in TABLE}
    assert (chart.latest_out_of_fold_origin<chart.fold.map(fold_start)).all()
    sign=pd.read_parquet(OUT/"sign15-opportunities.parquet")
    assert sign.loc[sign.native_return.eq(0),"gain"].isna().all()
    g=sign.loc[sign.native_return.ne(0)].copy()
    y=g.native_return.gt(0)
    np.testing.assert_allclose((g.prior-y)**2-(g.prior_sign-y)**2,g.gain,rtol=0,atol=1e-14)
    ep=pd.read_csv(OUT/"masked-estimands.csv").query("estimand=='episode_weighted' and block==7")
    prior=pd.read_csv(accepted("masked-summary.csv")).query("group=='all'")
    joined=ep.merge(prior,on=["target","ref","scenario"],validate="one_to_one")
    np.testing.assert_allclose(joined.value_x,joined.change,rtol=0,atol=1e-12)
    print(f"Verified {len(f):,} mature risk forecasts, {len(a):,} adjudicated alert keys and {len(sign):,} native endpoints.")


if __name__=="__main__":
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ContractChecks))
    if not result.wasSuccessful():
        raise SystemExit(1)
    verify()
