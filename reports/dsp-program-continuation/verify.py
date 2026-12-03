"""Causal feature, target, tipping and accounting regressions, plus archive identities."""
import itertools
import unittest
import numpy as np
import pandas as pd
import torch
from common import ROOT,RT,OUT,OLD,MIN,HERE,stage_mask,attempt,sha
from data import path_targets,delayed_sources,GROUPS
from direction import adverse_steps
from economic import short_bound
from representation import multirate,Encoder,N,NUM,read,predict,normalize
from har import history as har_features
from common import months

class TimingTests(unittest.TestCase):
    def test_exact_archived_units_and_masks(self):
        ref=np.load(RT/"zip-extension/panel/targets.npy",mmap_mode="r")[:,:,0]
        m=np.load(RT/"zip-extension/panel/target_mask.npy",mmap_mode="r")[:,:,0]
        new=np.load(OUT/"targets.npy",mmap_mode="r")
        np.testing.assert_array_equal(new[:,:,0][m],ref[m])
        np.testing.assert_array_equal(new[:,:,1][m],abs(ref[m]))
        self.assertTrue(np.isnan(new[:,:,0][~m]).all())

    def test_missing_path_never_prices_and_boundary_maturity(self):
        a={k:np.full((244,1),100.) for k in ("open","low","close")}
        a["available_at"]=(np.arange(244)+1)[:,None]*MIN
        a["open"][16]=101.
        target=path_targets(a,np.array([1]))
        self.assertAlmostEqual(target["endpoint15"][0].item(),1e4*np.log(1.01))
        self.assertEqual(target["rv60"][0].item(),0.)
        ready=target["endpoint15"][1].item()
        self.assertFalse(stage_mask(0,16*MIN,ready,0,ready))
        self.assertTrue(stage_mask(0,16*MIN,ready,0,ready+1))
        a["available_at"][11]=0
        target=path_targets(a,np.array([1]))
        self.assertTrue(np.isnan(target["endpoint15"][0].item()))
        self.assertTrue(np.isnan(target["rv60"][0].item()))

    def test_stress_past_and_expiration(self):
        shape=(8,2,35)
        v=np.broadcast_to(np.arange(8)[:,None,None],shape).copy()
        mask=np.ones(shape,bool)
        age=np.full(shape,115.)
        a,b,c=delayed_sources(v,mask,age,15)
        self.assertFalse(b[:,:,GROUPS["derivatives"]].any())
        self.assertFalse(b[:,:,GROUPS["books"]].any())
        self.assertEqual(a[6,0,15],3)
        v[7]=999
        d,_,_=delayed_sources(v,mask,age,15)
        np.testing.assert_array_equal(a[:7],d[:7])

    def test_filter_causal_from_first_token_and_encoder_mask(self):
        x=torch.arange(float(N)).reshape(1,1,N,1).expand(1,14,N,len(NUM))
        m=torch.ones_like(x,dtype=torch.bool)
        w=torch.ones((4,len(NUM)))/4
        z,k=multirate(x,m,4,w)
        self.assertFalse(k[:,:,0:3].any())
        self.assertEqual(z[0,0,3,0].item(),1.5)
        xx=x.clone();xx[:,:,4:]=999
        zz,_=multirate(xx,m,4,w)
        torch.testing.assert_close(zz[:,:,:4],z[:,:,:4],rtol=0,atol=0)
        for arm in ("raw","fixed","learned","summary","attention"):
            mdl=Encoder(16,arm)
            m[:,:,1,:]=False
            xx=x.clone();xx[:,:,1]=1e5
            coin=torch.arange(14)[None,:]
            act=torch.ones((1,14),dtype=torch.bool)
            vol=torch.ones((1,14))
            a=mdl(x,m,coin,act,vol)
            b=mdl(xx,m,coin,act,vol)
            torch.testing.assert_close(a,b,rtol=0,atol=0)

    def test_har_window_has_no_future_or_masked_values(self):
        x=np.arange(360.,dtype="float64").reshape(360,1)/10000
        m=np.ones_like(x,bool);m[89]=False
        f=har_features(x,m)
        changed=x.copy();changed[89]=888;changed[201:]=999
        g=har_features(changed,m)
        np.testing.assert_array_equal(f[:201],g[:201])

    def test_replay_one_final_representation_from_checkpoint(self):
        if not (OUT/"representation/2026-11-raw-17.pt").exists():
            self.skipTest("checkpoint absent before representation run")
        torch.set_num_threads(2)
        panel,v,m,_,_=read()
        netfile=OUT/"representation/2026-11-raw-17.pt"
        f=torch.load(netfile,weights_only=False,map_location="cpu")
        net=Encoder(f["width"],f["arm"]);net.load_state_dict(f["model"])
        last=list(months())[-1]
        cut=np.searchsorted(panel["origin"],last[1])
        x,mean,sd=normalize(v,m,cut)
        np.testing.assert_array_equal(f["mean"],mean)
        np.testing.assert_array_equal(f["sd"],sd)
        target=np.flatnonzero((panel["origin"]>=last[2])&(panel["origin"]<last[3]))[:256]
        p=np.maximum(0,predict(net,x,m,target,panel["active"],panel["vol"].astype("float32"))+f["offset"])
        old=pd.read_parquet(OUT/"representation/2026-11.parquet",filters=[("arm","==","raw"),("seed","==",17)])
        rows=old.loc[old.origin.isin(panel["origin"][target])]
        np.testing.assert_allclose(p.ravel()[rows.eligible.to_numpy()],rows.loc[rows.eligible,"q80"],rtol=0,atol=2e-6)

class AccountAndBoundsTests(unittest.TestCase):
    def test_tipping_matches_exhaustive_assignments(self):
        kd=np.array([0,0,1]);ku=np.array([.03,.03,.08])
        ud=np.array([0,0,0,1,1]); uu=np.array([-.02,-.04,.2,-.07,-.04])
        got=adverse_steps(kd,ku,ud,uu)
        for budget,g in enumerate(got):
            best=np.inf
            for n in range(budget+1):
                for sub in itertools.combinations(range(len(uu)),n):
                    mask=np.isin(np.arange(len(uu)),sub)
                    per=[np.r_[ku[kd==d],uu[mask&(ud==d)]].mean() for d in (0,1)]
                    best=min(best,np.mean(per))
            self.assertAlmostEqual(best,g,places=14)

    def test_short_bound_is_decreasing_at_exit_price(self):
        cap,slope=short_bound(50/2.5339,2.5339)
        self.assertAlmostEqual(cap,49.965)
        for exit in (.01,1,2.5339,10):
            actual=(50/2.5339)*(2.5339-exit)-.0007*(50+50/2.5339*exit)
            self.assertAlmostEqual(actual,cap-slope*exit)
        self.assertLess(cap-67.018256,0.)

    def test_prior_artifacts_content(self):
        import json
        m=json.loads((HERE/"CONTEXT.json").read_text())
        self.assertEqual(sum(len(x["changed"]) for x in m["reference_reports"].values()),0)
        self.assertEqual(sha(RT/"full-history/research-ledger.jsonl"),m["search_ledger_sha256"])

if __name__=="__main__":
    with attempt("REGRESSION_TESTS"):
        tests=unittest.defaultTestLoader.loadTestsFromModule(__import__("__main__"))
        if not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful():
            raise SystemExit(1)
