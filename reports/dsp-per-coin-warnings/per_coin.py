"""One three-outcome forecast per instrument, on the shared Centrypto encoder."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
RT=ROOT/".runtime/dsp-v3"
OUT=RT/"per-coin-warnings"
JOINT=RT/"movement-joint"
sys.path.insert(0,str(HERE.parent/"dsp-movement-joint"))
from models import WarningNet, encode
from dataset import groups

COINS=pd.read_csv(HERE.parent/"dsp-movement-joint/evidence/roster.csv").permanent_id.str.rsplit(":",n=1).str[-1].tolist()
CLASSES=["no_actionable_move","up","down"]
DAY=86400000
INPUTS={}
MANIFEST=json.loads((HERE.parent/"dsp-movement-joint/ARTIFACTS.json").read_text())["members"]

def checked(path, manifest=MANIFEST):
    key=str(path.relative_to(ROOT))
    with path.open("rb") as stream:
        actual=hashlib.file_digest(stream,"sha256").hexdigest()
    if key in manifest and actual!=manifest[key]["sha256"]:
        raise ValueError(f"Digest mismatch: {key}")
    INPUTS[key]=actual
    return path

class PerCoinNet(WarningNet):
    def __init__(self,n):
        super().__init__(n,128)
        del self.none
        self.per_coin=nn.Linear(128,2)
    def forward(self,x,mask):
        return self.per_coin(self.contract_features(x,mask)).unbind(-1)

def probabilities(movement,up):
    move=movement.sigmoid()
    side=up.sigmoid()
    return torch.stack((1-move,move*side,move*(1-side)),-1)

def predictions(net,xx,indices,device):
    net.eval()
    out=np.empty(((indices>=0).sum(),3),np.float32)
    with torch.inference_mode():
        for i in range(0,len(indices),512):
            idx=torch.as_tensor(indices[i:i+512],device=device)
            mask=idx>=0
            raw=net(xx[idx.clamp(min=0).long()],mask)
            p=probabilities(*raw[-2:])
            out[idx[mask].cpu().numpy()]=p[mask].cpu().numpy()
    return out

class RosterPredictor:
    """Load once; predict from one or more causal [clock, 14, 49] feature panels.

    The caller supplies the original roster order and a point-in-time eligibility mask.
    Columns of the returned probabilities are no actionable move, up and down.
    """
    def __init__(self, checkpoint=None, device="cpu"):
        self.device=torch.device(device)
        b=torch.load(checkpoint or HERE/"evidence/per-coin.pt",map_location="cpu",weights_only=True)
        if b["coins"]!=COINS or b["classes"]!=CLASSES:
            raise ValueError("Incompatible checkpoint roster or class order")
        self.coins=tuple(b["coins"])
        self.mean=b["mean"].numpy()
        self.sd=b["sd"].numpy()
        self.priors=b["priors"].numpy()
        self.thresholds=np.array(b["thresholds"])
        self.net=PerCoinNet(b["input_size"]).to(self.device)
        self.net.load_state_dict(b["state"])
        self.net.eval()

    def predict(self,features,eligible):
        raw=np.asarray(features,dtype="float32")
        mask=np.asarray(eligible)
        if raw.ndim!=3 or raw.shape[1:]!=(len(self.coins),len(self.mean)) or mask.shape!=raw.shape[:2] or mask.dtype!=np.bool_:
            raise ValueError("Expected feature panels [clocks,14,49] and matching boolean eligibility")
        result=np.broadcast_to(self.priors,(*mask.shape,3)).copy()
        if mask.any():
            clock,asset=np.nonzero(mask)
            ix=np.full(mask.shape,-1,dtype=np.int32)
            ix[clock,asset]=np.arange(len(clock))
            xx=encode(raw[mask],self.mean,self.sd,self.device)
            result[mask]=predictions(self.net,xx,ix,self.device)
        strength=result[:,:,1:].max(2)
        direction=np.sign(result[:,:,1]-result[:,:,2])
        warning=np.where(mask & (strength>=self.thresholds[None,:]),direction,0).astype("int8")
        return {"probabilities":result,"fresh":mask.copy(),"warning_side":warning}


def load_split(tag,mu,sd,device):
    f=pd.read_parquet(checked(RT/f"movement-scaling/{tag}.parquet"),columns=["origin","asset","target"])
    x=np.load(checked(JOINT/f"{tag}-x.npy"),mmap_mode="r")
    side=np.load(checked(JOINT/f"{tag}-side.npy"))
    assert np.array_equal(f.asset,x[:,0]) and np.array_equal(f.origin.to_numpy()//60000%5,x[:,1])
    assert len(side)==len(x)==len(f) and not f.duplicated(["origin","asset"]).any()
    assert not ((side>=0)&(f.target!=1)).any()
    _,_,ix=groups(f)
    return f,side,ix,encode(x,mu,sd,device)

def rowloss(p,y,s):
    known=y>=0
    side_known=(y==1)&(s>=0)
    observed=np.where(y==0,p[:,0],p[:,1]+p[:,2])
    observed[side_known]=p[np.flatnonzero(side_known),np.where(s[side_known]==1,1,2)]
    return np.where(known,-np.log(np.clip(observed,1e-12,1)),np.nan)

def device_setup():
    torch.manual_seed(7)
    torch.set_num_threads(5)
    torch.use_deterministic_algorithms(True)
    torch.set_float32_matmul_precision("high")
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")

def train():
    start=time.monotonic()
    device=device_setup()
    scale=np.load(checked(JOINT/"normalization.npz"))
    mu,sd=scale["mean"],scale["sd"]
    fit,side,ix,x=load_split("train",mu,sd,device)
    dev,ds,di,dx=load_split("tune",mu,sd,device)
    assert fit.origin.max()+300000<dev.origin.min() and dev.origin.max()+300000<pd.Timestamp("2026-05-01",tz="UTC").value//1000000
    prior=np.zeros((14,3))
    for a in range(14):
        keep=fit.asset.to_numpy()==a
        y=fit.target.to_numpy()[keep]; s=side[keep]
        m=((y==1).sum()+1)/((y>=0).sum()+2)
        u=((s==1).sum()+1)/((s>=0).sum()+2)
        prior[a]=[1-m,m*u,m*(1-u)]
    net=PerCoinNet(2*len(mu)).to(device)
    opt=torch.optim.AdamW(net.parameters(),lr=.001)
    rng=np.random.default_rng(7)
    iy=torch.as_tensor(ix,device=device)
    y=torch.as_tensor(fit.target.to_numpy(copy=True),device=device).float()
    s=torch.as_tensor(side,device=device).float()
    rows=[]; best=np.inf
    for epoch in range(1,7):
        order=rng.permutation(len(ix))
        net.train()
        for start_batch in range(0,len(ix),256):
            pos=iy[torch.as_tensor(order[start_batch:start_batch+256],device=device)]
            mask=pos>=0; keys=pos.clamp(min=0).long()
            move,up=net(x[keys],mask)
            target,sign=y[keys],s[keys]
            valid=mask&(target>=0)
            side_valid=valid&(target==1)&(sign>=0)
            loss=(F.binary_cross_entropy_with_logits(move,target.clamp_min(0),reduction="none")*valid+
                  F.binary_cross_entropy_with_logits(up,sign.clamp_min(0),reduction="none")*side_valid).sum()/valid.sum().clamp_min(1)
            opt.zero_grad(set_to_none=True);loss.backward();opt.step()
        prob=predictions(net,dx,di,device)
        val=pd.Series(rowloss(prob,dev.target.to_numpy(),ds)).groupby(dev.origin.to_numpy()//DAY).mean().mean()
        rows.append(dict(epoch=epoch,april_nll=val,elapsed_s=time.monotonic()-start))
        print(rows[-1],flush=True)
        if val<best:
            best=val
            thresholds=[float(np.quantile(prob[dev.asset.eq(a),1:].max(1),.9)) for a in range(14)]
            bundle=dict(state={k:v.detach().cpu() for k,v in net.state_dict().items()},input_size=2*len(mu),mean=torch.from_numpy(mu.copy()),
                        sd=torch.from_numpy(sd.copy()),priors=torch.tensor(prior,dtype=torch.float32),thresholds=thresholds,
                        classes=CLASSES,coins=COINS,epoch=epoch,protocol_sha256=INPUTS[str((HERE/"PROTOCOL.md").relative_to(ROOT))])
            torch.save(bundle,HERE/"evidence/per-coin.tmp")
            os.replace(HERE/"evidence/per-coin.tmp",HERE/"evidence/per-coin.pt")
    pd.DataFrame(rows).to_csv(HERE/"evidence/epochs.csv",index=False)
    summary=dict(epochs=6,selected_epoch=int(np.argmin([r["april_nll"] for r in rows])+1),parameters=sum(p.numel() for p in net.parameters()),
                 fit_rows=len(fit),known_moves_or_negatives=int((y>=0).sum()),known_sides=int((s>=0).sum()),fit_clocks=len(ix),
                 fit_first_ms=int(fit.origin.min()),fit_last_ms=int(fit.origin.max()),dev_rows=len(dev),dev_clocks=len(di),
                 seconds=time.monotonic()-start,device=str(device),gpu=torch.cuda.get_device_name() if device.type=="cuda" else "CPU")
    (HERE/"evidence/fit.json").write_text(json.dumps(summary,indent=2)+"\n")
    (HERE/"evidence/fit-inputs.json").write_text(json.dumps(INPUTS,indent=2)+"\n")

if __name__=="__main__":
    checked(HERE/"PROTOCOL.md")
    train()
