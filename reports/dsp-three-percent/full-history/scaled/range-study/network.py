"""Fit the original four-output network and archive its retrospective forecasts."""
import json
import time
import numpy as np
import torch
from range_data import ar, base, WORK, EVID, HERE, HORIZONS, grade
from scaled_net import Warning, setup, fit_reference, reference_logits, tensors, batch, save


def fit(stage):
    dev=stage=="historical"
    device=setup()
    width=np.load(WORK/"width.npy",mmap_mode="r"); codes=np.load(WORK/"outcome.npy",mmap_mode="r")
    stop=ar.ix(ar.DEV) if dev else len(width)
    last=ar.ix(ar.JUNE) if dev else stop
    passes=4 if dev else json.loads((EVID/"historical.json").read_text())["epoch"]
    y=grade(codes,0,stop)
    valid=(y>=0)
    fit_n=int(valid.sum()); clocks=int(valid.any(-1).sum()); usable=valid.any((1,2))
    profile=fit_reference(width[:stop],ar.read("recent")[:stop],y)
    ref=reference_logits(width[:last],ar.read("recent")[:last],profile)
    xx=tensors(0,stop,width,ref,device); yy=torch.as_tensor(y,device=device)
    if dev:
        vx=tensors(stop,last,width,ref,device); vy=torch.as_tensor(grade(codes,stop,last),device=device)
    net=Warning().to(device)
    opt=torch.optim.AdamW(net.parameters(),lr=.00015,weight_decay=.01)
    rng=np.random.default_rng(7)
    rows=[]; steps=0
    stamp=dict(data=ar.digest(EVID/"sources.json"),code=ar.digest(HERE/"network.py"),
               shared=ar.digest(base.STUDY/"scaled_net.py"),protocol=ar.digest(HERE/"PROTOCOL.md"),
               stage=stage,passes=passes)
    progress=WORK/(stage+"-progress.pt")
    if progress.exists():
        old=torch.load(progress,map_location=device,weights_only=True)
        assert old["stamp"]==stamp
        rows,steps=old["epochs"],old["updates"]
        net.load_state_dict(old["state"]); opt.load_state_dict(old["optimizer"]);rng.bit_generator.state=old["rng"]
    for epoch in range(len(rows)+1,passes+1):
        then=time.monotonic(); order=rng.permutation(stop);net.train()
        totals=torch.zeros(2,dtype=torch.float64,device=device)
        for i in range(0,stop,128):
            part=order[i:i+128]
            if not usable[part].any(): continue
            loss,n=batch(net,xx,yy,torch.as_tensor(part,device=device))
            opt.zero_grad(set_to_none=True); (loss/n).backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),5.);opt.step()
            totals+=torch.stack((loss.detach().double(),n.double()));steps+=1
        loss,count=totals.tolist();assert count==fit_n
        record=dict(epoch=epoch,updates=steps,train_loss=loss/count,pairs=fit_n)
        keep=True
        if dev:
            net.eval();totals.zero_()
            with torch.inference_mode():
                for i in range(0,len(vy),512):
                    loss,n=batch(net,vx,vy,slice(i,i+512))
                    totals+=torch.stack((loss.double(),n.double()))
            loss,count=totals.tolist();record["dev_loss"]=loss/count
            keep=all(record["dev_loss"]<r["dev_loss"] for r in rows)
        record["seconds"]=round(time.monotonic()-then,2);rows.append(record)
        if keep:
            save(EVID/(stage+".pt"),dict(state=net.state_dict(),profile=profile,stamp=stamp,coins=ar.COINS,
                 train_end_exclusive=int(ar.START+stop*ar.MIN),epoch=epoch,updates=steps,horizons=list(HORIZONS)))
        save(progress,dict(state=net.state_dict(),optimizer=opt.state_dict(),rng=rng.bit_generator.state,
                           updates=steps,epochs=rows,stamp=stamp))
        print(stage,record,flush=True)
    chosen=min(rows,key=lambda r:r["dev_loss"]) if dev else rows[-1]
    ar.savej(EVID/(stage+".json"),dict(epoch=chosen["epoch"],updates=chosen["updates"],unique_coin_minutes=clocks,
             train_pairs=fit_n,epochs=rows,checkpoint=ar.digest(EVID/(stage+".pt")),device=str(device)))


@torch.inference_mode()
def predict():
    device=setup()
    cp=torch.load(EVID/"historical.pt",map_location="cpu",weights_only=True)
    assert cp["train_end_exclusive"]==ar.DEV
    net=Warning().to(device);net.load_state_dict(cp["state"]);net.eval()
    start=ar.ix(ar.DEV); w=np.load(WORK/"width.npy",mmap_mode="r")[start:]
    ref=reference_logits(w,ar.read("recent")[start:],cp["profile"])
    out=np.lib.format.open_memmap(WORK/"historical-probabilities.npy",mode="w+",shape=(*w.shape,2),dtype="float32")
    for i in range(0,len(w),512):
        j=min(len(w),i+512)
        inputs=[torch.as_tensor(np.array(v),device=device) for v in (ar.read("x")[start+i:start+j],
                ar.read("eligible")[start+i:start+j],np.log(np.where(np.isfinite(w[i:j]),w[i:j],1)),ref[i:j])]
        out[i:j,...,0]=net(*inputs).sigmoid().cpu().numpy();out[i:j,...,1]=inputs[-1].sigmoid().cpu().numpy()
        out[i:j][~np.isfinite(w[i:j])]=np.nan
    out.flush()
    ar.savej(EVID/"predictions.json",dict(sha256=ar.digest(WORK/"historical-probabilities.npy"),
             checkpoint=ar.digest(EVID/"historical.pt"),start=int(ar.DEV),arms=["network","volatility"]))


if __name__=="__main__":
    fit("historical")
    predict()
    fit("final")
