"""Per-coin competing-risk survival model, with the last hazard extending indefinitely."""
import json
import os
import sys
import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.nn import functional as F
from paths import HERE, EVID, WORK, PART, START, LIMITS, COINS, arr, digest, savej, exposure

sys.path.insert(0,str(HERE.parent/"dsp-per-coin-warnings"))
from per_coin import PerCoinNet

WEIGHTS=HERE.parent/"dsp-per-coin-warnings/evidence/per-coin.pt"
BANDS=len(START)


def setup():
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG",":4096:8")
    torch.manual_seed(7)
    torch.set_num_threads(4)
    torch.use_deterministic_algorithms(True)
    torch.set_float32_matmul_precision("high")
    return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def statistics(d,e,mask):
    v=d[mask]; event=e[mask]
    which=np.searchsorted(LIMITS,v)
    num=lambda k:np.bincount(which[k],minlength=BANDS)
    return np.stack((exposure(v).sum(0),num(event>0),num(event==1),num((event==1)|(event==2))),axis=-1)


def reference_rates(data):
    a,b=PART["fit"]
    d,e,k,r=[data[key][a:b] for key in ["duration","event","active","regime"]]
    all_stats=statistics(d,e,k)
    def smooth(stats,parent,minutes,sides):
        expo,events,up,known=stats.T
        return np.stack(((events+minutes*parent[:,0])/(expo+minutes),
                         (up+sides*parent[:,1])/(known+sides)),axis=-1)
    global_rates=smooth(all_stats,np.tile([.001,.5],(BANDS,1)),2,2)
    coin=np.empty((14,BANDS,2)); by_vol=np.empty((14,4,BANDS,2))
    for j in range(14):
        coin[j]=smooth(statistics(d[:,j],e[:,j],k[:,j]),global_rates,720,30)
        for level in range(4):
            keep=k[:,j]&(r[:,j]==level)
            by_vol[j,level]=smooth(statistics(d[:,j],e[:,j],keep),coin[j],1440,30)
    def logits(p):
        p=np.clip(p,1e-8,1-1e-8)
        return np.log(p/(1-p)).astype("float32")
    return logits(coin),logits(by_vol)


class SurvivalNet(nn.Module):
    def __init__(self,prior):
        super().__init__()
        w=torch.load(WEIGHTS,map_location="cpu",weights_only=True)
        assert w["coins"]==COINS
        self.encoder=PerCoinNet(w["input_size"])
        self.encoder.load_state_dict(w["state"])
        self.bands=prior.shape[-2]
        self.head=nn.Linear(130,self.bands*2)
        nn.init.zeros_(self.head.weight)
        nn.init.zeros_(self.head.bias)
        self.register_buffer("prior",torch.as_tensor(prior))
    def forward(self,x,valid,regime):
        z=self.encoder.contract_features(x,valid)
        z=torch.cat((z,self.encoder.per_coin(z).sigmoid()),dim=-1)
        offset=self.head(z).reshape(*z.shape[:2],self.bands,2)
        return self.prior[torch.arange(14,device=x.device),regime]+offset


def losses(raw,d,e):
    age=torch.tensor(START,device=d.device)
    lim=torch.tensor(LIMITS,device=d.device)
    minutes=(torch.minimum(d[...,None],lim)-age).clamp(min=0)
    final=(d[...,None]>age)&(d[...,None]<=lim)
    hit=final&(e[...,None]>0)
    h,side=raw.unbind(-1)
    # Exact discrete-time likelihood: each event replaces one survival term.
    timing=(minutes*F.softplus(h)-hit*h).sum(-1)
    signed=final&((e[...,None]==1)|(e[...,None]==2))
    direction=(signed*(F.softplus(side)-(e[...,None]==1)*side)).sum(-1)
    return timing+direction


def arrays(data,start,end,device):
    vals=[np.array(arr("inputs")[start:end]),np.array(arr("eligible")[start:end]),
          data["regime"][start:end].astype("int64"),data["duration"][start:end],data["event"][start:end],
          data["active"][start:end]]
    return [torch.as_tensor(v,device=device) for v in vals]


def tensor_loss(model,parts,idx):
    x,v,r,d,e,k=[p[idx] for p in parts]
    valid=k&(d>0)
    n=valid.sum()
    return losses(model(x,v,r),d,e).masked_select(valid).sum(),n


@torch.inference_mode()
def validation(model,parts):
    model.eval()
    score=0.;n=0
    for i in range(0,len(parts[0]),512):
        total,count=tensor_loss(model,parts,slice(i,i+512))
        score+=float(total);n+=int(count)
    return score/n


def cumulative(raw,h):
    """Return P(first touch up/down by elapsed bar h) for arbitrary finite h."""
    raw=np.asarray(raw,dtype=np.float64)
    hazard,side=np.moveaxis(raw,-1,0)
    log_stay=-np.logaddexp(0,hazard)
    widths=exposure(np.asarray(h))
    log_end=log_stay*widths
    log_start=np.cumsum(log_end,-1)-log_end
    first=np.exp(log_start)*-np.expm1(log_end)
    up=first*(1/(1+np.exp(-side)))
    return np.stack((up.sum(-1),(first-up).sum(-1)),-1)


def train():
    device=setup()
    assert digest(WORK/"labels.npz")==json.loads((EVID/"labels.json").read_text())["sha256"]
    data=dict(np.load(WORK/"labels.npz"))
    coin,vol=reference_rates(data)
    np.savez(WORK/"references.npz",coin=coin,regime=vol)
    model=SurvivalNet(vol).to(device)
    fit=arrays(data,*PART["fit"],device)
    dev=arrays(data,*PART["dev"],device)
    opt=torch.optim.AdamW(model.parameters(),lr=.00015,weight_decay=.01)
    rng=np.random.default_rng(7)
    best=float("inf");epochs=[];updates=0
    path=EVID/"survival.pt"
    base=validation(model,dev)
    for epoch in range(1,5):
        model.train()
        order=rng.permutation(len(fit[0]))
        train_sum=0.;count=0
        for i in range(0,len(order),128):
            idx=torch.as_tensor(order[i:i+128],device=device)
            v,n=tensor_loss(model,fit,idx)
            if int(n)==0: continue
            loss=v/n
            opt.zero_grad(set_to_none=True);loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),5.)
            opt.step()
            train_sum+=float(v.detach());count+=int(n);updates+=1
        score=validation(model,dev)
        epochs.append(dict(epoch=epoch,updates=updates,fit_nll=train_sum/count,
                           dev_nll=score,reference_dev_nll=base,fit_observed=count))
        if score<best:
            best=score
            tmp=path.with_suffix(".tmp")
            torch.save(dict(state=model.state_dict(),epoch=epoch,cuts=torch.tensor(data["cuts"]),
                            coins=COINS,edges=LIMITS.tolist(),protocol=digest(HERE/"PROTOCOL.md")),tmp)
            os.replace(tmp,path)
        print(epochs[-1],flush=True)
    pd.DataFrame(epochs).to_csv(EVID/"epochs.csv",index=False)
    sel=min(epochs,key=lambda e:e["dev_nll"])
    savej(EVID/"fit.json",dict(epoch=sel["epoch"],updates=updates,device=str(device),
        parameters=sum(p.numel() for p in model.parameters()),checkpoint=digest(path),
        references=digest(WORK/"references.npz")))
    model.load_state_dict(torch.load(path,weights_only=True,map_location=device)["state"])
    model.eval()
    x=arr("inputs");v=arr("eligible")
    logit=np.lib.format.open_memmap(WORK/"forecasts.npy",mode="w+",shape=(*v.shape,BANDS,2),dtype="float32")
    with torch.inference_mode():
        for i in range(0,len(x),512):
            j=min(len(x),i+512)
            inp=torch.tensor(np.array(x[i:j]),device=device)
            mask=torch.tensor(np.array(v[i:j]),device=device)
            regime=torch.tensor(data["regime"][i:j].astype("int64"),device=device)
            logit[i:j]=model(inp,mask,regime).cpu().numpy()
    logit.flush()
    a,b=PART["dev"];cut=np.empty(14)
    for j in range(14):
        q=logit[a:b,j][data["active"][a:b,j]]
        cut[j]=np.quantile(cumulative(q,60).sum(-1)-cumulative(q,2).sum(-1),.9)
    savej(EVID/"alerts.json",dict(coins=COINS,thresholds=cut.tolist(),checkpoint=digest(path),
                                  forecasts=digest(WORK/"forecasts.npy")))
    print("Frozen forecast tape and development alert cutoffs",flush=True)


if __name__=="__main__":
    train()
