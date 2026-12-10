"""Fit the earlier-only and full-archive versions of the four-deadline warning."""
import json
import os
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from scaled_data import ar, STUDY, WORK, EVIDENCE, HORIZONS, grade
from model import setup, WEIGHTS, PerCoinNet


class Warning(nn.Module):
    def __init__(self):
        super().__init__()
        w = torch.load(WEIGHTS, map_location="cpu", weights_only=True)
        assert w["coins"] == ar.COINS
        self.encoder = PerCoinNet(w["input_size"])
        self.encoder.load_state_dict(w["state"])
        self.output = nn.Linear(130, len(HORIZONS))
        nn.init.zeros_(self.output.weight)
        nn.init.zeros_(self.output.bias)
        self.width_scale = nn.Parameter(torch.zeros(len(HORIZONS)))

    def forward(self, x, mask, width, reference):
        z = self.encoder.contract_features(x, mask)
        features = torch.cat((z, self.encoder.per_coin(z).sigmoid()), dim=-1)
        return reference + self.output(features) + self.width_scale * width


def ratios(width, recent, h):
    scale = recent * np.sqrt(h)
    return np.divide(width, scale, out=np.full_like(width,np.nan), where=scale > 0)


def fit_reference(width, recent, labels):
    profiles = []
    for coin in range(len(ar.COINS)):
        per_coin = []
        for j,h in enumerate(HORIZONS):
            y = labels[:,coin,j]
            ratio = ratios(width[:,coin,j],recent[:,coin],h)
            known = y >= 0
            rate = float((y[known].sum()+.5)/(known.sum()+1))
            k = known & np.isfinite(ratio)
            centers, rates = [], []
            if k.any():
                r, v = ratio[k], y[k]
                cuts = np.unique(np.quantile(r,np.arange(1,10)/10))
                bins = np.searchsorted(cuts,r)
                for b in np.unique(bins):
                    take = bins == b
                    centers.append(float(np.median(r[take])))
                    rates.append(float((v[take].sum()+200*rate)/(take.sum()+200)))
            per_coin.append(dict(base=rate, centers=centers, rates=rates))
        profiles.append(per_coin)
    return profiles


def reference_logits(width, recent, profiles):
    out = np.empty_like(width, dtype=np.float32)
    for coin,profile in enumerate(profiles):
        for j,(h,curve) in enumerate(zip(HORIZONS,profile)):
            r = ratios(width[:,coin,j],recent[:,coin],h)
            prob = np.full(len(r),curve["base"])
            k = np.isfinite(r)
            if curve["centers"]:
                prob[k] = np.interp(r[k],curve["centers"],curve["rates"])
            out[:,coin,j] = np.log(prob)-np.log1p(-prob)
    return out


def tensors(start, end, width, reference, device):
    # Invalid horizons have no label or issued forecast. Neutral width avoids NaN gradients.
    w = width[start:end]
    log_width = np.log(np.where(np.isfinite(w),w,1.0))
    data = [ar.read("x")[start:end],ar.read("eligible")[start:end],log_width,reference[start:end]]
    return [torch.as_tensor(np.array(v),device=device) for v in data]


def batch(net, data, y, idx):
    target = y[idx]
    logits = net(*(v[idx] for v in data))
    known = target >= 0
    loss = F.binary_cross_entropy_with_logits(logits,target.clamp_min(0).float(),reduction="none")
    return loss.masked_fill(~known,0).sum(), known.sum()


def save(path, record):
    tmp = path.with_suffix(".tmp")
    torch.save(record,tmp)
    os.replace(tmp,path)


def fit(stage):
    device = setup()
    historical = stage == "historical"
    width = np.load(WORK/"width.npy",mmap_mode="r")
    codes = np.load(WORK/"outcome.npy",mmap_mode="r")
    recent = ar.read("recent")
    stop = ar.ix(ar.DEV) if historical else len(width)
    last = ar.ix(ar.JUNE) if historical else stop
    passes = 4 if historical else json.loads((EVIDENCE/"historical.json").read_text())["selected"]
    label = grade(codes,0,stop)
    profile = fit_reference(width[:stop],recent[:stop],label)
    reference = reference_logits(width[:last],recent[:last],profile)
    inputs = tensors(0,stop,width,reference,device)
    usable = (label >= 0).any((1,2))
    y = torch.as_tensor(label,device=device)
    if historical:
        val = tensors(stop,last,width,reference,device)
        vy = torch.as_tensor(grade(codes,stop,last),device=device)
    model = Warning().to(device)
    opt = torch.optim.AdamW(model.parameters(),lr=.00015,weight_decay=.01)
    rng = np.random.default_rng(7)
    checkpoint = EVIDENCE/(stage+".pt")
    progress = WORK/(stage+"-progress.pt")
    stamp = dict(protocol=ar.digest(STUDY/"PROTOCOL.md"),source=ar.digest(EVIDENCE/"sources.json"),
                 code=ar.digest(STUDY/"scaled_net.py"),stage=stage,passes=passes)
    rows, steps, best = [], 0, np.inf
    if progress.exists():
        old = torch.load(progress,map_location=device,weights_only=True)
        assert old["stamp"] == stamp
        model.load_state_dict(old["state"])
        opt.load_state_dict(old["optimizer"])
        rng.bit_generator.state = old["rng"]
        rows,steps,best = old["rows"],old["steps"],old["best"]
    for epoch in range(len(rows)+1,passes+1):
        started = time.monotonic()
        model.train()
        totals = torch.zeros(2,dtype=torch.float64,device=device)
        order = rng.permutation(stop)
        for start in range(0,stop,128):
            block = order[start:start+128]
            if not usable[block].any():
                continue
            loss,n = batch(model,inputs,y,torch.as_tensor(block,device=device))
            opt.zero_grad(set_to_none=True)
            (loss/n).backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),5.)
            opt.step()
            totals += torch.stack((loss.detach().double(),n.double()))
            steps += 1
        s,n = totals.tolist()
        row = dict(epoch=epoch,updates=steps,train_pairs=int(n),train_loss=s/n)
        if historical:
            model.eval()
            totals.zero_()
            with torch.inference_mode():
                for i in range(0,len(vy),512):
                    loss,count = batch(model,val,vy,slice(i,i+512))
                    totals += torch.stack((loss.double(),count.double()))
            sv,nv = totals.tolist()
            row.update(dev_loss=sv/nv,dev_pairs=int(nv))
        row["seconds"] = round(time.monotonic()-started,2)
        rows.append(row)
        if not historical or row["dev_loss"] < best:
            if historical:
                best = row["dev_loss"]
            save(checkpoint,dict(state=model.state_dict(),profile=profile,stamp=stamp,coins=ar.COINS,
                                 horizons=list(HORIZONS),epoch=epoch,updates=steps,
                                 train_end_exclusive=int(ar.START+stop*ar.MIN)))
        save(progress,dict(state=model.state_dict(),optimizer=opt.state_dict(),steps=steps,rows=rows,
                           best=best,rng=rng.bit_generator.state,stamp=stamp))
        print(stage,row,flush=True)
    chosen = min(rows,key=lambda a:a["dev_loss"]) if historical else rows[-1]
    ar.savej(EVIDENCE/(stage+".json"),dict(selected=chosen["epoch"],epochs=rows,device=str(device),
             checkpoint=ar.digest(checkpoint),unique_coin_minutes=int((label>=0).any(-1).sum())))


if __name__ == "__main__":
    for stage_name in ("historical","final"):
        fit(stage_name)
