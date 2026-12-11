"""Fit and refit the matched payoff arms at every labeled pre-test minute."""
import argparse
import gc
import json
import time

import numpy as np
import torch
from torch import nn

from dense_panel import HERE, ar, OUT, EVID, JUL, CUTOFF, RANGE_EVID, setup_dirs, hashes
from payoff_eval import causal
from payoff_net import setup, seed_net, data_inputs, mean_masked, masked_bce, save


@torch.inference_mode()
def validate(model, inputs, indices, target, maturity):
    model.eval()
    sums=torch.zeros(2,dtype=torch.float64,device=target.device)
    top=[]
    for first in range(0,len(indices),512):
        i=indices[first:first+512]
        p,_,_,action=model(*(a[i] for a in inputs))
        use=action & maturity[i]
        actual=target[i]
        observed=torch.isfinite(actual)&use[...,None]
        err=(p-torch.nan_to_num(actual))**2
        sums+=torch.stack((err.masked_fill(~observed,0.).sum(dtype=torch.float64),observed.sum()))
        score=p.masked_fill(~use.unsqueeze(-1),-torch.inf).flatten(1).max(dim=1).values
        top.append(score[torch.isfinite(score)].cpu().numpy())
    loss,n=sums.tolist()
    return loss/n,int(n),float(np.quantile(np.concatenate(top),.95))


def training_phase(mode, arm, seed, stage, epochs, cp, data, panel, selected=None):
    device=data[0].device
    tag=f"{mode}-{arm}-{seed}-{stage}"
    ck=OUT/(tag+".pt")
    progress=OUT/(tag+"-progress.pt")
    report=EVID/(tag+".json")
    stamp=dict(panel=ar.digest(EVID/(mode+"-panel.json")),trainer=ar.digest(HERE/"train.py"),
               arm=arm,seed=seed,stage=stage,epochs=epochs,teacher=ar.digest(RANGE_EVID/"historical.pt"))
    if report.is_file():
        old=json.loads(report.read_text())
        assert old["stamp"]==stamp and old["checkpoint"]==ar.digest(ck)
        return old
    model=seed_net(arm,seed,cp,device,"base")
    opt=torch.optim.AdamW(model.parameters(),lr=.0003,weight_decay=.01)
    rng=np.random.default_rng(seed)
    original=panel["target"]
    priced=np.isfinite(original[...,0])&panel["mask"]
    phase=panel["final_mature"] if stage=="refit" else panel["mature"]
    allowed=(panel["t"]<JUL) if stage=="select" else panel["t"]<CUTOFF
    train=np.flatnonzero(allowed&(priced&phase[:,None,:]).any((1,2)))
    assert len(train)>0 and panel["t"][train[-1]]<(JUL if stage=="select" else CUTOFF)
    dev=np.flatnonzero((panel["t"]>=JUL)&(panel["t"]<CUTOFF)) if stage=="select" else None
    target=torch.as_tensor(original,dtype=torch.float32,device=device)
    move=torch.as_tensor(panel["move"],device=device)
    side=torch.as_tensor(panel["side"],device=device)
    maturity=torch.as_tensor(phase[:,None,:],device=device)
    coverage=int((priced&phase[:,None,:]&allowed[:,None,None]).sum())
    rows=[];updates=0
    if progress.is_file():
        old=torch.load(progress,map_location=device,weights_only=True)
        assert old["stamp"]==stamp
        model.load_state_dict(old["state"]);opt.load_state_dict(old["optimizer"])
        rng.bit_generator.state=old["rng"]
        rows,updates=old["rows"],old["updates"]
    for epoch in range(len(rows)+1,epochs+1):
        begun=time.monotonic()
        model.train()
        agg=torch.zeros(2,dtype=torch.float64,device=device)
        order=rng.permutation(train)
        for offset in range(0,len(order),128):
            batch=order[offset:offset+128]
            v,m,s,action=model(*(a[batch] for a in data))
            y=target[batch]
            admitted=action&maturity[batch]
            ok=torch.isfinite(y)&admitted[...,None]
            movement=move[batch].masked_fill(~admitted,-1)
            direction=side[batch].masked_fill(~admitted,-1)
            e=((v-torch.nan_to_num(y))/50)**2
            loss=mean_masked(e,ok)+.1*masked_bce(m,movement)+.025*masked_bce(s,direction)
            opt.zero_grad(set_to_none=True);loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),5.)
            opt.step();updates+=1
            agg+=torch.stack((e.detach().masked_fill(~ok,0.).sum(dtype=torch.float64),ok.sum()))
        total,n=agg.tolist()
        assert n==2*coverage
        row=dict(epoch=epoch,updates=updates,fit_mse=total/n*2500)
        if stage=="select":
            mse,dev_n,quantile=validate(model,data,dev,target,maturity)
            row.update(dev_mse=mse,dev_actions=dev_n,dev_threshold=quantile)
        keep=stage=="refit" or all(row["dev_mse"]<r["dev_mse"] for r in rows)
        row["seconds"]=time.monotonic()-begun
        rows.append(row)
        if keep:
            save(ck,dict(arm=arm,optional="base",weights=model.state_dict(),profile=cp["profile"],
                         coins=ar.COINS,epoch=epoch,seed=seed,stamp=stamp,
                         contract="2s-entry/terminal-minute",costs_bp=[4.5,2.5],
                         selected_dev=selected))
        save(progress,dict(state=model.state_dict(),optimizer=opt.state_dict(),rng=rng.bit_generator.state,
                           rows=rows,updates=updates,stamp=stamp))
        print(tag,row,flush=True)
    best=min(rows,key=lambda a:a["dev_mse"]) if stage=="select" else rows[-1]
    answer=dict(tag=tag,stamp=stamp,best=best,epochs=rows,trained_clocks=len(train),
                known_coin_horizons=coverage,first_clock=int(panel["t"][train[0]]),
                last_clock=int(panel["t"][train[-1]]),checkpoint=ar.digest(ck))
    ar.savej(report,answer)
    return answer


def main(mode):
    setup_dirs()
    device=setup()
    if device.type=="cuda":
        torch.cuda.reset_peak_memory_stats(device)
    panel_file=OUT/(mode+"-dense.npz")
    panel_meta=json.loads((EVID/(mode+"-panel.json")).read_text())
    assert ar.digest(panel_file)==panel_meta["outputs"][str(panel_file.relative_to(ar.ROOT))]
    with np.load(panel_file) as table:
        panel={k:table[k] for k in table.files}
    path=RANGE_EVID/"historical.pt"
    assert ar.digest(path)==json.loads((RANGE_EVID/"historical.json").read_text())["checkpoint"]
    earlier=torch.load(path,map_location="cpu",weights_only=True)
    assert earlier["train_end_exclusive"]==ar.DEV<JUL
    terms=causal(panel["idx"])
    data=data_inputs(panel,earlier,device,terms)
    del terms
    gc.collect()
    fits=[]
    for seed in (17,29,43):
        for arm in ("J0","J1"):
            chosen=training_phase(mode,arm,seed,"select",4,earlier,data,panel)
            out=training_phase(mode,arm,seed,"refit",chosen["best"]["epoch"],earlier,data,panel,chosen["best"])
            fits.append(dict(model=arm,seed=seed,select=chosen,refit=out,weights=out["tag"]+".pt"))
    ar.savej(EVID/(mode+"-training.json"),dict(device=str(device),torch=torch.__version__,cuda=torch.version.cuda,fits=fits,
              peak_allocated_bytes=torch.cuda.max_memory_allocated() if device.type=="cuda" else None,
              panel=hashes([panel_file])))
    print("Completed dense fitting and refits for",len(fits),"models",flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode",choices=("full","available","proxy"),default="full")
    main(cli.parse_args().mode)
