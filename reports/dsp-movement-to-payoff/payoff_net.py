"""Shared economic model, including an explicit movement-score connection and its control."""
import json
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from shared import ROOT, ar, OUT, EVID, HORIZONS, setup_dirs
from range_data import EVID as RANGE_EVID
from scaled_net import Warning, reference_logits, setup, save


class Payoff(nn.Module):
    def __init__(self, arm, optional="base"):
        super().__init__()
        self.arm=arm
        self.optional=optional
        self.warning=Warning()
        self.side=nn.Linear(128,4)
        self.asset=nn.Embedding(len(ar.COINS),8)
        self.regression=nn.Sequential(nn.Linear(128+8+13+8+6,64),nn.GELU(),nn.Linear(64,8))
        nn.init.zeros_(self.regression[-1].weight)
        nn.init.constant_(self.regression[-1].bias,-14.)

    def forward(self,x,eligible,width,reference,terms,extra,action):
        enc=self.warning.encoder
        raw=x
        if self.optional=="no_peer":
            # Last two normalized values and their missing flags are explicit peer inputs.
            raw=x.clone()
            n=raw.shape[-1]//2
            raw[...,n-2:n]=0
            raw[...,-2:]=1
            local=enc.local(enc.input(raw))
            latent=enc.shared(enc.mix(torch.cat([local,torch.zeros_like(local)],dim=-1)))
        else:
            latent=enc.contract_features(raw,eligible)
        inherited=enc.per_coin(latent).sigmoid()
        move=reference+self.warning.output(torch.cat((latent,inherited),-1))+self.warning.width_scale*width
        side=self.side(latent)
        direct=torch.cat((move.sigmoid(),side.sigmoid()),-1)
        if self.arm in ("C2","F2","J0"):
            direct=torch.zeros_like(direct)
        elif self.arm=="J1-det":
            direct=direct.detach()
        if self.arm=="F1":
            latent=torch.zeros_like(latent)
        coin=self.asset.weight.expand(x.shape[0],-1,-1)
        value=self.regression(torch.cat((latent,coin,terms,direct,extra),-1)).unflatten(-1,(4,2))
        return value,move,side,action


def mean_masked(a,mask):
    return a.masked_fill(~mask,0).sum()/mask.sum().clamp(min=1)


def masked_bce(logits,y):
    return mean_masked(F.binary_cross_entropy_with_logits(logits,y.clamp_min(0).float(),reduction="none"),y>=0)


def seed_net(arm,seed,checkpoint,device,optional):
    torch.manual_seed(seed)
    m=Payoff(arm,optional)
    m.warning.load_state_dict(checkpoint["state"])
    if arm.startswith("F"):
        m.warning.requires_grad_(False)
        m.side.requires_grad_(False)
    return m.to(device)


def data_inputs(panel, checkpoint, device, causal):
    idx=panel["idx"]
    width=panel["width"]
    last=ar.read("recent")[idx]
    log=np.log(np.where(np.isfinite(width),width,1))
    reference=reference_logits(width,last,checkpoint["profile"])
    raw=ar.read("x")
    # Loop across groups to keep temporary host copies smaller than the full feature tape.
    x=np.empty((len(idx),len(ar.COINS),raw.shape[-1]),np.float32)
    for i in range(0,len(idx),2048):
        x[i:i+2048]=raw[idx[i:i+2048]]
    causal_terms=np.nan_to_num(causal[...,:8],nan=0).clip(-250,250)/100
    terms=np.concatenate((log.clip(-12,-1), np.nan_to_num(np.log(np.where(last>0,last,np.nan)),nan=-12)[...,None],
                          causal_terms),axis=-1).astype("float32")
    return tuple(torch.as_tensor(v,device=device) for v in (x,ar.read("eligible")[idx],log,reference,terms,
                       np.zeros((*x.shape[:2],6),np.float32),panel["mask"]))


@torch.inference_mode()
def infer(model, data, indices):
    model.eval()
    parts=[]
    for batch in np.array_split(indices,max(1,(len(indices)+511)//512)):
        inputs=[t[batch] for t in data]
        v,m,s,_=model(*inputs)
        parts.append((v.cpu().numpy(),m.sigmoid().cpu().numpy(),s.sigmoid().cpu().numpy()))
    return tuple(np.concatenate(group) for group in zip(*parts))


def fit(arm,seed,cp,panel,data,optional="base"):
    started=time.monotonic()
    tag=f"{arm}-{seed}-{optional}"
    ckpt=OUT/(tag+".pt")
    rec=OUT/(tag+".json")
    receipt=ar.digest(EVID/"panel-manifest.json")
    source=ar.digest(ROOT/"reports/dsp-movement-to-payoff/payoff_net.py")
    if ckpt.exists() and rec.exists():
        old=json.loads(rec.read_text())
        assert old["panel"]==receipt and old["code"]==source and old["checkpoint"]==ar.digest(ckpt)
        return old
    dev=np.flatnonzero(panel["section"]==2)
    train=np.flatnonzero(panel["section"]==1)
    device=data[0].device
    model=seed_net(arm,seed,cp,device,optional)
    opt=torch.optim.AdamW((p for p in model.parameters() if p.requires_grad),lr=.0003,weight_decay=.01)
    rng=np.random.default_rng(seed)
    y=torch.as_tensor(panel["target"],device=device,dtype=torch.float32)
    ym=torch.as_tensor(panel["move"],device=device)
    ys=torch.as_tensor(panel["side"],device=device)
    if arm.startswith("F"):
        # Conditional side did not have these four target definitions in the teacher.
        # Constant side probabilities keep F1/F3 specific to the teacher's unsigned outputs.
        nn.init.zeros_(model.side.weight);nn.init.zeros_(model.side.bias)
    if device.type=="cuda":torch.cuda.reset_peak_memory_stats(device)
    recs=[];best=np.inf
    for epoch in range(1,5):
        model.train()
        for batch in np.array_split(rng.permutation(train),(len(train)+127)//128):
            v,m,s,action=model(*(t[batch] for t in data))
            target=y[batch]
            use=torch.isfinite(target)&action[...,None]
            loss=mean_masked(((v-torch.nan_to_num(target))/50)**2,use)
            if arm.startswith("J"):
                loss=loss+.1*masked_bce(m,ym[batch])+.025*masked_bce(s,ys[batch])
            opt.zero_grad(set_to_none=True);loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),5.)
            opt.step()
        pred,_,_=infer(model,data,dev)
        truth=panel["target"][dev]
        mask=np.isfinite(truth)&panel["mask"][dev,...,None]
        mse=float(np.mean((pred[mask]-truth[mask])**2,dtype=np.float64))
        recs.append(dict(epoch=epoch,dev_mse=mse))
        if mse<best:
            best=mse
            save(ckpt,dict(arm=arm,optional=optional,weights=model.state_dict(),profile=cp["profile"],
                       coins=ar.COINS,horizons=list(HORIZONS),epoch=epoch,seed=seed,
                       input_version="sealed-98-features-plus-causal-terms",contract="2s-entry/terminal-minute",
                       costs_bp=[4.5,2.5],safe_threshold=0.0,notional=100.,equity=2500.,
                       panel=receipt,code=source))
    row=dict(tag=tag,arm=arm,seed=seed,optional=optional,best=min(recs,key=lambda r:r["dev_mse"]),
             epochs=recs,seconds=time.monotonic()-started,
             peak_cuda_bytes=torch.cuda.max_memory_allocated(device) if device.type=="cuda" else 0,
             panel=receipt,code=source,checkpoint=ar.digest(ckpt))
    ar.savej(rec,row)
    print(row["tag"],row["best"],round(row["seconds"],1),flush=True)
    return row
