"""Two CPU representation modules with a common supervised temporal encoder."""
import json
import os
import time
import resource
import numpy as np
import pandas as pd
import torch
from torch import nn
import torch.nn.functional as F
from common import OUT,HERE,DAY,MIN,attempt,months,blocks,panel,pq
from cheap import pin

CFG=json.loads((HERE/"REPRESENTATION_CONFIG.json").read_text())
N=CFG["window_origins"]
ARMS=["raw","fixed","learned","summary","attention"]
NUM=[0,1,2,5,7]
Q=.8

def summarize(encoded,active):
    """Eligible peer context without the target's own vector."""
    n=active.sum(dim=1,keepdim=True)-active
    z=torch.where(active[...,None].bool(),encoded,0.)
    return (z.sum(dim=1,keepdim=True)-z)/n[...,None].clamp_min(1), n

def multirate(x,mask,k,weight):
    """Downsample true contiguous blocks, then upsample within the past context."""
    shape=(*x.shape[:2],N//k,k,x.shape[-1])
    raw=x.reshape(shape)
    ok=mask.reshape(shape).all(dim=3,keepdim=True)
    view=(raw*weight.view(1,1,1,k,-1)).sum(dim=3,keepdim=True)
    repeated=torch.where(ok,view,0.).repeat_interleave(k,dim=3).reshape(x.shape)
    valid=ok.repeat_interleave(k,dim=3).reshape(mask.shape)
    # The group only becomes observable after its last constituent. Left-pad until
    # then and hold the last completed group at intervening 5-minute steps.
    return (torch.cat((torch.zeros_like(x[:,:,:k-1]),repeated[:,:,:1-k]),dim=2),
            torch.cat((torch.zeros_like(mask[:,:,:k-1]),valid[:,:,:1-k]),dim=2))

class Encoder(nn.Module):
    def __init__(self,width,arm):
        super().__init__()
        self.arm=arm
        n=len(NUM)
        if arm=="learned":
            self.f2=nn.Parameter(torch.zeros(2,n))
            self.f4=nn.Parameter(torch.zeros(4,n))
        self.temporal=nn.GRU(n*6,width,batch_first=True)
        self.id=nn.Embedding(14,4)
        if arm=="attention":
            self.query=nn.Linear(width,width,bias=False)
            self.key=nn.Linear(width,width,bias=False)
            self.val=nn.Linear(width,width,bias=False)
        inputs=width+4+1
        if arm=="summary":
            inputs+=4
        if arm=="attention":
            inputs+=width
        self.head=nn.Sequential(nn.Linear(inputs,width),nn.SiLU(),nn.Linear(width,1))

    def forward(self,x,mask,coin,active,vol):
        x=torch.where(mask,x,0.)
        x2,x4,m2,m4=x,x,mask,mask
        if self.arm in ("fixed","learned"):
            w2=self.f2.softmax(dim=0) if self.arm=="learned" else x.new_full((2,len(NUM)),.5)
            w4=self.f4.softmax(dim=0) if self.arm=="learned" else x.new_full((4,len(NUM)),.25)
            x2,m2=multirate(x,mask,2,w2)
            x4,m4=multirate(x,mask,4,w4)
        seq=torch.cat((x,x2,x4,mask,m2,m4),dim=-1)
        _,last=self.temporal(seq.reshape(-1,N,seq.shape[-1]))
        local=last[0].reshape(x.shape[0],x.shape[1],-1)
        parts=[local,self.id(coin),torch.log1p(vol)[...,None]]
        if self.arm=="summary":
            eligible=active&mask[:,:,-1,0]
            vals=torch.stack((x[:,:,-1,0],x[:,:,-1,1],torch.log1p(vol)),dim=-1)
            peer,n=summarize(vals,eligible.to(torch.int32))
            parts+=[peer,(n/13.)[...,None]]
        if self.arm=="attention":
            eligible=active&mask[:,:,-1,0]
            score=(self.query(local)@self.key(local).transpose(-1,-2)) / local.shape[-1]**.5
            ok=eligible[:,None,:]&~torch.eye(local.shape[1],dtype=torch.bool,device=x.device)
            prob=score.masked_fill(~ok,-1e9).softmax(dim=-1)*ok
            parts+=[prob@self.val(local)]
        return F.softplus(self.head(torch.cat(parts,dim=-1)).squeeze(-1))

def normalize(values,observed,cut):
    train=values[:cut]
    valid=observed[:cut]
    mean=np.asarray([train[:,:,j][valid[:,:,j]].mean(dtype=np.float64) for j in range(len(NUM))],"float32")
    sd=np.asarray([train[:,:,j][valid[:,:,j]].std(dtype=np.float64) for j in range(len(NUM))],"float32")
    sd=np.where(sd>0,sd,1)
    z=np.where(observed,np.clip((values-mean)/sd,-6,6),0).astype("float32")
    return z,mean,sd

def predict(model,x,mask,ids,active,vol):
    model.eval()
    preds=[]
    with torch.inference_mode():
        for i in range(0,len(ids),CFG["inference_batch_origins"]):
            batch=ids[i:i+CFG["inference_batch_origins"]]
            source=batch[:,None]+np.arange(1-N,1)
            xx=torch.from_numpy(x[source]).transpose(1,2)
            mm=torch.from_numpy(mask[source]).transpose(1,2)
            coin=torch.arange(x.shape[1]).expand(len(batch),-1)
            v=torch.from_numpy(vol[batch])
            pr=model(xx,mm,coin,torch.from_numpy(active[batch]),v)*v
            preds.append(pr.numpy())
    return np.concatenate(preds)

def fit(arm,width,seed,x,mask,active,vol,y,train,tag):
    torch.manual_seed(seed)
    rng=np.random.default_rng(seed)
    net=Encoder(width,arm)
    optimizer=torch.optim.AdamW(net.parameters(),lr=CFG["learning_rate"],weight_decay=CFG["weight_decay"])
    t=time.monotonic()
    record=[]
    origin=np.flatnonzero(train.any(axis=1)&(np.arange(len(x))>=N-1))
    max_n=CFG["max_training_origins_per_epoch"]
    if not len(origin): raise ValueError(f"{tag}: no fit origins")
    for epoch in range(CFG["epochs"]):
        # Even spread in time; vary the within-stratum position by seed and epoch.
        edges=np.linspace(0,len(origin),min(max_n,len(origin))+1,dtype=int)
        sampled=origin[edges[:-1]+(rng.random(len(edges)-1)*np.diff(edges)).astype(int)]
        rng.shuffle(sampled)
        loss_sum,count=0.,0
        net.train()
        for i in range(0,len(sampled),CFG["batch_origins"]):
            ids=sampled[i:i+CFG["batch_origins"]]
            o=ids[:,None]+np.arange(1-N,1)
            xx=torch.from_numpy(x[o]).transpose(1,2)
            mm=torch.from_numpy(mask[o]).transpose(1,2)
            v=torch.from_numpy(vol[ids])
            good=torch.from_numpy(train[ids])
            coin=torch.arange(x.shape[1]).expand(len(ids),-1)
            pr=net(xx,mm,coin,torch.from_numpy(active[ids]),v)*v
            r=torch.from_numpy(np.where(train[ids],y[ids],0.))-pr
            losses=torch.maximum(Q*r,(Q-1)*r)[good]
            loss=losses.mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(),10.)
            optimizer.step()
            loss_sum+=losses.detach().sum().item()
            count+=len(losses)
        record.append(dict(fold=tag,arm=arm,width=width,seed=seed,epoch=epoch+1,rows=count,
            mean_pinball=loss_sum/count,elapsed_seconds=time.monotonic()-t))
    return net,record

def calibration(y,eligible,pred):
    a=y[eligible]-pred[eligible]
    if not len(a):raise RuntimeError("no development residuals")
    return float(np.quantile(a,Q))

def read():
    p=panel()
    v=np.load(OUT/"values.npy",mmap_mode="r")[:,:,NUM]
    mask=np.load(OUT/"observed.npy",mmap_mode="r")[:,:,NUM]
    y=np.load(OUT/"targets.npy",mmap_mode="r")[:,:,1].copy()
    clock=np.load(OUT/"ready.npy",mmap_mode="r")[:,:,1]
    return p,v,mask,y,clock

def run():
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    p,v,m,y,clock=read()
    origin=p["origin"];active=p["active"];vol=p["vol"].astype("float32")
    eligible=active&(np.arange(len(origin))[:,None]>=N-1)
    end=origin[:,None]+5*MIN
    dirname=OUT/"representation"
    dirname.mkdir(exist_ok=True)
    fits=[];curves=[]
    def label(c):
        return eligible&(end<c)&(clock>0)&(clock<c)&np.isfinite(y)
    def train_model(tag,arm,width,seed,features,fit_mask):
        with attempt("REPRESENTATION_FIT",arm=arm,width=width,seed=seed,fold=tag):
            net,curve=fit(arm,width,seed,features,m,active,vol,y,fit_mask,tag)
        curves.extend(curve)
        return net
    tag,a,b,c=next(months())
    x,_,_=normalize(v,m,np.searchsorted(origin,a))
    dev=np.flatnonzero((origin>=a)&(origin<b))
    cal=label(b)[dev]
    choices=[]
    for width in CFG["candidate_gru_widths"]:
        seed=CFG["capacity_development_seed"]
        net=train_model("capacity_dev","raw",width,seed,x,label(a))
        pr=predict(net,x,m,dev,active,vol)
        daily=pd.Series(pin(y[dev][cal],pr[cal],Q)).groupby(np.broadcast_to(origin[dev,None]//DAY,cal.shape)[cal]).mean()
        choices.append(dict(width=width,april_p80_pinball=float(daily.mean())))
    width=min(choices,key=lambda a:(a["april_p80_pinball"],a["width"]))["width"]
    pd.DataFrame(choices).to_csv(OUT/"representation-capacity.csv",index=False)
    for tag,a,b,c in months():
        x,mean,sd=normalize(v,m,np.searchsorted(origin,a))
        train=label(a)&(origin[:,None]<a)
        dev=np.flatnonzero((origin>=a)&(origin<b))
        test=np.flatnonzero((origin>=b)&(origin<c))
        cal=label(b)[dev]
        val=label(c)[test]
        assets=np.tile(np.arange(len(p["coins"])),len(test))
        ts=np.repeat(origin[test],len(p["coins"]))
        outer=[]
        for seed in CFG["seeds"]:
            for arm in ARMS:
                net=train_model(tag,arm,width,seed,x,train)
                offset=calibration(y[dev],cal,predict(net,x,m,dev,active,vol))
                pr=np.maximum(0,predict(net,x,m,test,active,vol)+offset)
                pr=np.where(eligible[test],pr,np.nan)
                loss=np.where(val,pin(y[test],pr,Q),np.nan)
                file=dirname/f"{tag}-{arm}-{seed}.pt"
                torch.save(dict(model=net.state_dict(),width=width,arm=arm,offset=offset,mean=mean,sd=sd,fit_cut=a,development_cut=b),file)
                fits.append(dict(fold=tag,arm=arm,width=width,seed=seed,offset_bp=offset,
                    parameters=sum(p.numel() for p in net.parameters()),fit_origins=int(train.any(axis=1).sum()),
                    fit_rows=int(train.sum()),development_rows=int(cal.sum()),scored=int(val.sum()),
                    elapsed_seconds=curves[-1]["elapsed_seconds"],peak_process_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
                outer.append(pd.DataFrame(dict(fold=tag,arm=arm,seed=seed,origin=ts,asset=assets,
                    eligible=eligible[test].ravel(),outcome_known=val.ravel(),y=np.where(val,y[test],np.nan).ravel(),
                    q80=pr.ravel(),loss=loss.ravel())))
        pq(pd.concat(outer,ignore_index=True),dirname/(tag+".parquet"))
        pd.DataFrame(fits).to_csv(OUT/"representation-fits.csv",index=False)
        pd.DataFrame(curves).to_csv(OUT/"representation-learning.csv",index=False)
        print("representation",tag,"finished",flush=True)
    score()

def score():
    dfs=[]
    seen=[]
    per=[]
    for tag,_,b,c in months():
        t=pd.read_parquet(OUT/"representation"/(tag+".parquet"))
        cheap=pd.read_parquet(OUT/"modalities"/(tag+".parquet"),filters=[("arm","in",["core","recent_volatility"])])
        data=t.pivot(index=["origin","asset"],columns=["seed","arm"],values="loss")
        core=cheap.pivot(index=["origin","asset"],columns="arm",values="loss").reindex(data.index)
        if data.index.has_duplicates or len(data)!=len(core):
            raise ValueError("representation comparison keys")
        for seed in CFG["seeds"]:
            sets=[("raw","fixed"),("fixed","learned"),("raw","learned"),("raw","summary"),("raw","attention"),("summary","attention")]
            sets += [(a,k) for a in ("core","recent_volatility") for k in ARMS]
            for ref,arm in sets:
                a=data[seed,ref] if ref in ARMS else core[ref]
                g=a-data[seed,arm]
                daily=g.groupby(g.index.get_level_values("origin")//DAY).mean()
                instrument=g.groupby(level="asset").mean()
                seen.append(dict(fold=tag,seed=seed,ref=ref,arm=arm,rows=int(g.count()),
                                 gain=daily.mean(),equal_instrument_gain=instrument.mean()))
                per.extend(dict(fold=tag,seed=seed,ref=ref,arm=arm,asset=i,gain=v) for i,v in instrument.items())
                dfs.extend(dict(fold=tag,seed=seed,ref=ref,arm=arm,day=d,gain=v) for d,v in daily.items())
    pd.DataFrame(seen).to_csv(OUT/"representation-folds.csv",index=False)
    pd.DataFrame(per).to_csv(OUT/"representation-coins.csv",index=False)
    d=pd.DataFrame(dfs)
    d.to_csv(OUT/"representation-daily.csv",index=False)
    report=[]
    for (seed,ref,arm),g in d.groupby(["seed","ref","arm"]):
        for s in blocks(g.sort_values("day").gain.to_numpy()):
            report.append(dict(seed=seed,ref=ref,arm=arm,gain=g.gain.mean(),**s))
    pd.DataFrame(report).to_csv(OUT/"representation-comparisons.csv",index=False)

if __name__=="__main__":
    with attempt("REPRESENTATION"):
        run()
