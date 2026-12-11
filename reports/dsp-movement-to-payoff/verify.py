"""Verify output contracts and package a standalone inference checkpoint."""
import json

import numpy as np
import pandas as pd
import torch
from torch import nn

from shared import ROOT, HERE, ar, OUT, EVID, HORIZONS, setup_dirs, hashes
from payoff_net import Payoff, setup
from payoff_eval import account, causal, freeze
from panel import MIN, payoff, choose


class Portable(nn.Module):
    """Network with original raw feature normalization, reference profiles and causal terms."""
    def __init__(self, core, payload):
        super().__init__()
        self.net=core
        self.register_buffer("loc",payload["normalization"]["mean"])
        self.register_buffer("scale",payload["normalization"]["sd"])
        self.register_buffer("horizon",torch.tensor(HORIZONS).sqrt())
        profiles=payload["profile"]
        counts=torch.tensor([[len(p["centers"]) for p in per] for per in profiles])
        knots=torch.full((14,4,10),1e20)
        rate=torch.full_like(knots,.5)
        base=torch.empty((14,4))
        for i,per in enumerate(profiles):
            for j,p in enumerate(per):
                n=counts[i,j]
                base[i,j]=p["base"]
                if n:
                    knots[i,j,:n]=torch.tensor(p["centers"])
                    rate[i,j,:n]=torch.tensor(p["rates"])
        self.register_buffer("knots",knots)
        self.register_buffer("rates",rate)
        self.register_buffer("n",counts)
        self.register_buffer("base",base)

    def forward(self,raw,eligible,width,recent,context,action):
        x=torch.cat((torch.nan_to_num(((raw-self.loc)/self.scale).clamp(-12,12),nan=0),
                     (~torch.isfinite(raw)).float()),dim=-1)
        log_width=torch.where(torch.isfinite(width),width,torch.ones_like(width)).log()
        ratio=width/(recent.unsqueeze(-1)*self.horizon)
        r=ratio.unsqueeze(-1)
        j=(r>=self.knots).sum(-1)
        high=j.minimum((self.n-1).clamp_min(0));low=(j-1).clamp_min(0).minimum(high)
        knots=self.knots.expand(raw.shape[0],-1,-1,-1)
        rates=self.rates.expand(raw.shape[0],-1,-1,-1)
        a=torch.gather(knots,-1,low.unsqueeze(-1)).squeeze(-1)
        b=torch.gather(knots,-1,high.unsqueeze(-1)).squeeze(-1)
        p=torch.gather(rates,-1,low.unsqueeze(-1)).squeeze(-1)
        q=torch.gather(rates,-1,high.unsqueeze(-1)).squeeze(-1)
        w=((ratio-a)/(b-a).clamp_min(1e-8)).clamp(0,1)
        baseline=torch.where(torch.isfinite(ratio)&(self.n>0),p+w*(q-p),self.base)
        ref=torch.log(baseline)-torch.log1p(-baseline)
        log_recent=torch.nan_to_num(torch.where(recent>0,recent.log(),torch.nan),nan=-12)
        terms=torch.cat((log_width.clamp(-12,-1), log_recent.unsqueeze(-1),
                         torch.nan_to_num(context,nan=0).clamp(-250,250)/100),dim=-1)
        extra=torch.zeros((raw.shape[0],raw.shape[1],6),device=raw.device)
        value,move,side,mask=self.net(x,eligible,log_width,ref,terms,extra,action)
        prob=move.sigmoid()
        # Soft side probabilities refer to first touch after minute two, not terminal price direction.
        score=value.masked_fill(~mask.unsqueeze(-1),-torch.inf).flatten(1)
        confidence, index=score.max(dim=1)
        selected=torch.where(confidence>0,index,-1)
        return value,prob,side.sigmoid(),mask,selected


def fixtures():
    v,g,f,s,fu=payoff(np.array(100.),np.array(101.),np.array(.02),4.5,2.5)
    np.testing.assert_allclose(v,g-f-s+fu)
    v0=payoff(np.array(100.),np.array(101.),np.array(0.),0,0)[0]
    np.testing.assert_allclose(v0,[100,-100])
    assert fu[0]<0 and fu[1]>0
    c,_=choose()
    np.testing.assert_array_equal(c,choose()[0])
    assert (np.diff(c)>0).all() and c[-1]<ar.END
    t=np.array([ar.JUNE,ar.JUNE+10*MIN])
    mask=np.ones((len(t),14,4),bool)
    score=np.full((*mask.shape,2),-1.)
    score[:,1,0,0]=2;score[:,2,0,0]=1
    order=freeze(t,np.ones(len(t),bool),mask,score,"fixture","all",0.)
    assert order.coin.tolist()==[1,1]
    panel=dict(t=t,entry=np.full((2,14),100.),entry_ms=np.broadcast_to(t[:,None]+2000,(2,14)),
               exit=np.full((2,14,4),101.),exit_ms=np.broadcast_to(t[:,None,None]+5*MIN,(2,14,4)),
               factor=np.zeros((2,14,4)),cancel=np.zeros((2,14),bool))
    panel["exit"][0,1,0]=np.nan
    sc,r=account(order,panel,"fixture","base",ar.JUNE,ar.JUNE+30*MIN)
    assert sc["priced"]==0 and sc["unknown"]==1 and sc["blocked"]==1 and r.coin.tolist()==[1,1]


def package():
    setup_dirs()
    fixtures()
    range_dir=ar.RT/"range-volatility-retrain"
    range_evidence=ROOT/"reports/dsp-three-percent/full-history/scaled/range-study/evidence"
    published=json.loads((range_evidence/"score.json").read_text())
    assert ar.digest(range_dir/"alerts.parquet")==published["alerts"]
    alerts=pd.read_parquet(range_dir/"alerts.parquet",filters=[("horizon","=",5)])
    for period in ("early","late"):
        assert not alerts[(alerts.period==period)&(alerts.probability.astype(float)>=.20)].shape[0]
    setup()
    payload=torch.load(EVID/"movement-to-payoff.pt",map_location="cpu",weights_only=True)
    model=Payoff(payload["arm"]).eval()
    model.load_state_dict(payload["weights"])
    wrapper=Portable(model,payload).eval()
    panel=np.load(OUT/"panel.npz")
    mature=panel["mature"]
    assert not np.isfinite(panel["target"][~np.broadcast_to(mature[:,None,:,None],panel["target"].shape)]).any()
    assert (panel["move"][~np.broadcast_to(mature[:,None,:],panel["move"].shape)]==-1).all()
    pairs=pd.read_parquet(OUT/"paired-comparison.parquet")
    assert len(pairs)==2041*4
    assert not pairs.duplicated(["origin","symbol","mode","slip_bp"]).any()
    assert pairs.groupby(["mode","slip_bp"]).size().eq(2041).all()
    sample_idx=np.flatnonzero(panel["section"]==3)[:6]
    idx=panel["idx"][sample_idx];w=panel["width"][sample_idx]
    x=ar.read("x")[idx]
    n=x.shape[-1]//2
    mu=payload["normalization"]["mean"].numpy();sd=payload["normalization"]["sd"].numpy()
    raw=np.where(x[...,n:]>0,np.nan,x[...,:n]*sd+mu)
    context=causal(idx)[...,:8]
    source=(raw,ar.read("eligible")[idx],w,ar.read("recent")[idx].astype("float32"),context,panel["mask"][sample_idx])
    inp=tuple(torch.as_tensor(v) for v in source)
    out=EVID/"portable-inference.pt"
    with torch.inference_mode():
        traced=torch.jit.trace(wrapper,inp)
        traced.save(str(out))
        loaded=torch.jit.load(str(out),map_location="cpu").eval()
        expected=wrapper(*inp)
        for a,b in zip(expected,loaded(*inp)):torch.testing.assert_close(a,b,rtol=1e-6,atol=1e-6)
        for a,b in zip(expected,loaded(*(v[:1] for v in inp))):torch.testing.assert_close(a[:1],b,rtol=5e-5,atol=5e-5)
        saved=np.load(OUT/(f'{payload["arm"]}-{payload["seed"]}-base-predictions.npy'))
        outeridx=sample_idx-np.flatnonzero(panel["section"]>=2)[0]
        np.testing.assert_allclose(expected[0].numpy(),saved[outeridx],rtol=3e-4,atol=.003)
        pert=inp[0].clone();pert[-1]=0.
        for a,b in zip(expected,loaded(pert,*inp[1:])):torch.testing.assert_close(a[:-1],b[:-1])
        # The equivalent J0 head has zeroed soft-input derivatives; J1 propagates them.
    for arm,wanted in (("J0",False),("J1",True)):
        m=Payoff(arm)
        terms=torch.zeros(1,14,13);extra=torch.zeros(1,14,6)
        sample=tuple(x[:1] for x in inp)
        nn.init.ones_(m.regression[-1].weight)
        val,move,side,_=m(torch.as_tensor(x[:1]),sample[1],torch.zeros(1,14,4),torch.zeros(1,14,4),terms,extra,sample[-1])
        influence=torch.autograd.grad(val.sum(),move,allow_unused=True)[0]
        assert bool(influence is not None and influence.abs().sum()>0)==wanted
    np.savez_compressed(OUT/"export-example.npz",raw=source[0],eligible=source[1],width=source[2],recent=source[3],
                        context=source[4],action=source[5],values=expected[0].numpy())
    ar.savej(EVID/"verification.json",dict(fixtures="passed",direct_channels="J0 blocked; J1 differentiable",
             revised_confidence_policies="verified zero qualifying orders at 20% and 30% in both periods",
             portable_and_archive_prediction_parity="passed",cross_clock_perturbation="passed",
             paired_identity_and_label_purge="passed",paths=hashes([
                   out,OUT/"export-example.npz",OUT/"portfolio.parquet",
                   *sorted(EVID.glob("*.csv")),*sorted(HERE.glob("*.py"))])))
    print("Verified supplied account, portable-model parity, batches, future clock isolation and direct-channel gradient.",flush=True)


if __name__=="__main__":
    package()
