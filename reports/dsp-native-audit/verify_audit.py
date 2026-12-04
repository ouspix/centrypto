"""Independent outcome aggregation and numerical/causal regressions."""
import json
import unittest
import numpy as np
import pandas as pd

from audit_common import OUT,HERE,DAY,Q,MIN,RT,TABLE,sha,write_csv,score_dates,avg_loss
from native import BoundTests
from dsp_frontends import scattering
from ridge_diagnostic import estimates


class IndependentChecks(unittest.TestCase):
    def test_scattering_signed_bypass_invariance_in_magnitudes(self):
        r=np.random.default_rng(42).standard_normal((300,2))
        m=np.ones_like(r,dtype=bool)
        for a,b in zip(scattering(r,m),scattering(-r,m)):
            np.testing.assert_allclose(a,b,rtol=0,atol=1e-12)

    def test_reassignment_tracks_a_known_sinusoid_causally(self):
        x=np.sin(2*np.pi*np.arange(360)/12)[:,None]
        m=np.ones_like(x,dtype=bool)
        indices=np.array([260,270,280])
        a=estimates(x,m,indices)[0]
        np.testing.assert_allclose(a,np.full(a.shape,1/12),atol=.009)
        x[281:]=100
        np.testing.assert_allclose(estimates(x,m,indices)[0],a,rtol=0,atol=0)


def independent_results():
    f=pd.read_parquet(OUT/"bounds-opportunities.parquet")
    for low,mid,high in [("nonnegative_low","native_floor_low","native_floor_high"),
                         ("native_floor_low","native_floor_high","nonnegative_high")]:
        assert (f[low]<=f[mid]+1e-10).all() and (f[mid]<=f[high]+1e-10).all()
    g=pd.read_csv(OUT/"bounds.csv").set_index("ref")
    new=f.groupby(["ref",f.origin//DAY])[g.columns].mean().groupby("ref").mean()
    pd.testing.assert_frame_equal(new,g,atol=1e-12)
    z=pd.read_parquet(OUT/"endpoint-opportunities.parquet",columns=["origin","horizon","fold","first_receipt_or_assumption","terminal_receipt_or_assumption","native_return","complete_path"])
    c=z.fold.map({tag:end for tag,_,_,end in TABLE})
    assert (z.origin+(1+z.horizon)*MIN<c).all()
    assert ((z.first_receipt_or_assumption<c)&(z.terminal_receipt_or_assumption<c)).all()
    assert np.isfinite(z.native_return).all()
    s=pd.read_csv(OUT/"endpoints.csv").query("fold=='all' and population=='union'").set_index("horizon")
    assert s.rows.eq(z.groupby("horizon").size()).all()
    assert s.flat.eq(z[z.native_return.eq(0)].groupby("horizon").size()).all()

    m=pd.read_parquet(OUT/"masked-opportunities.parquet",columns=["replicate","episode","origin","asset","target","ref","scenario","proxy_y","change","proxy_gain","native_gain"])
    assert not m.duplicated(["replicate","target","ref","origin","asset","scenario"]).any()
    assert m.change.notna().equals(m.proxy_y.notna())
    np.testing.assert_allclose(m.change,m.proxy_gain-m.native_gain,rtol=0,atol=1e-13,equal_nan=True)
    alert=pd.read_parquet(OUT/"risk-alert-opportunities.parquet")
    for _,v in alert.groupby("day"):
        assert v.incumbent_matched.sum()==v.timing_matched.sum()
    rec=[]
    for mode in ("alert","matched"):
        delta=alert["timing_"+mode].astype(int)-alert["incumbent_"+mode].astype(int)
        for delay in (0,1):
            known_gain=int((delta*alert.hit_minute.between(2+delay,5)).sum())
            unknown_delta=delta[~alert.verified]
            rec.append(dict(mode=mode,delay_minutes=delay,verified_catch_gain=known_gain,lower=known_gain+(unknown_delta<0).sum()*-1,
                            upper=known_gain+(unknown_delta>0).sum()))
    write_csv("risk-alert-missing-bounds",pd.DataFrame(rec))

    sc=pd.read_parquet(OUT/"scattering-predictions.parquet")
    for arm in "ABC":
        y=sc.y.to_numpy()
        pred=sc[[arm+"50",arm+"80",arm+"95"]].to_numpy()
        np.testing.assert_allclose(avg_loss(y,pred),sc[arm+"_loss"],atol=1e-12)
    mem=pd.read_parquet(OUT/"long-memory-predictions.parquet")
    groups=[]
    for ref in ("recent_hour","shuffled"):
        groups.append(score_dates(mem.assign(ref=ref,gain=mem[ref+"_loss"]-mem.ordered_loss),["ref"],["gain"]))
    write_csv("long-memory-blocks",pd.concat(groups))
    baseline=sc.assign(arm="A",ref="reference",gain=sc.reference_loss-sc.A_loss)
    write_csv("simple-multiscale-blocks",score_dates(baseline,["ref","arm"],["gain"]))
    z=pd.read_parquet(OUT/"chronos-scores-by-opportunity.parquet")
    assert not z.duplicated(["origin","asset"]).any()
    assert (z.origin%(30*MIN)==0).all()
    assert np.isfinite(z.filter(like="_loss")).all().all()
    print(f"Verified {len(f):,} bound rows, {len(m):,} masked comparison rows, {len(sc):,} scattering rows and {len(z):,} Chronos rows.")


if __name__=="__main__":
    seal=(HERE/"PROTOCOL.seal").read_text().splitlines()[1].split()
    assert sha(HERE.parents[1]/seal[1])==seal[0]
    suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(k) for k in (BoundTests,IndependentChecks)])
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise SystemExit(1)
    independent_results()
