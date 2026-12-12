"""Freeze the clock grid; fit matched payoff trajectories and save every pass's proposals."""
import argparse
import gc
import json
import os
from pathlib import Path
import sys
import time

import numpy as np
import pandas as pd
import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"full-pretest"))
from dense_panel import ar, HORIZONS, OUT as PRIOR, EVID as PARENT, RANGE_EVID
from payoff_eval import causal
from payoff_net import Payoff, seed_net, setup, save, mean_masked, masked_bce
from panel import choose
from target_tools import digest, write_json

ROOT = ar.ROOT
RUN = PRIOR.parent / "payoff-hurdle-audit"
EVID = HERE / "evidence"
MIN = 60000
H = np.array(HORIZONS)
SEEDS = (17,29,43)
ARMS = ("J0","J1","P0")
SCHEDULES = (-1,*range(10))
REFERENCE = "0a0cf665e02ac8adb791f737e50ed4aea0c2f025"
PANEL = PRIOR/"submission-dense.npz"
TEACHER = RANGE_EVID/"historical.pt"

def ms(date):
    return int(pd.Timestamp(date,tz="UTC").value//10**6)

FOLDS = {
    "june": (ms("2026-06-01"),[("june",ms("2026-07-01"))]),
    "july-dev": (ms("2026-07-01"),[("july-dev",ms("2026-07-16"))]),
    "original": (ms("2026-07-16"),[("early",ms("2026-08-01")),("late",ar.END)])
}

def grid():
    start = FOLDS["june"][0]
    clocks = np.arange(start,ar.END,MIN)
    ii = ar.ix(clocks)
    from range_data import WORK
    width = np.load(WORK/"width.npy",mmap_mode="r")[ii[0]:ii[-1]+1]
    enabled = ar.read("active")[ii]
    mask = enabled[...,None] & np.isfinite(width) & (width>0)
    original, _ = choose()
    selected = np.isin(clocks,original)
    frames = []
    end = np.empty(len(clocks),np.int64)
    for fold,(lo,periods) in FOLDS.items():
        for period,hi in periods:
            use = (clocks>=lo)&(clocks<hi)
            end[use] = hi
            support = (mask & (clocks[:,None,None]+(H+1)*MIN<=hi)).any((1,2))
            full = support[use].reshape(-1,10).all(1).repeat(10)
            frames.append(pd.DataFrame(dict(origin=clocks[use],fold=fold,period=period,
                  offset=clocks[use]//MIN%10,original=selected[use],common_block=full,eligible=support[use])))
            lo = hi
    ledger = pd.concat(frames,ignore_index=True)
    mask &= clocks[:,None,None]+(H+1)*MIN<=end[:,None,None]
    return ledger, dict(idx=ii, width=width, mask=mask)

def seal():
    RUN.mkdir(exist_ok=True)
    EVID.mkdir(exist_ok=True)
    p = json.loads((PARENT/"submission-panel.json").read_text())
    t = json.loads((RANGE_EVID/"historical.json").read_text())
    assert digest(PANEL)==p["outputs"][str(PANEL.relative_to(ROOT))]
    assert digest(TEACHER)==t["checkpoint"]
    clock, _ = grid()
    clock.to_csv(RUN/"clock-grid.csv.gz",index=False,compression={"method":"gzip","mtime":0})
    clock.groupby(["fold","period","offset"])[["original","common_block","eligible"]].agg(
        ["size","sum"]).to_csv(EVID/"clock-coverage.csv")
    fixed = dict(reference=REFERENCE, protocol=digest(HERE/"PROTOCOL.md"),
        clock_grid=digest(RUN/"clock-grid.csv.gz"), panel=digest(PANEL),teacher=digest(TEACHER),
        folds=FOLDS,seeds=SEEDS,arms=ARMS,passes=(1,2))
    loc = EVID/"split.json"
    if loc.exists():assert json.loads(loc.read_text())==json.loads(json.dumps(fixed))
    write_json(loc,fixed)
    print("Frozen evaluation clock grid",len(clock),flush=True)

def loss_terms(net, batch, data, y, move, side, maturity, auxiliaries):
    v,m,s,eligible = net(*(a[batch] for a in data))
    admitted = eligible & maturity[batch]
    target = y[batch]
    identified = torch.isfinite(target) & admitted[...,None]
    error = ((v-torch.nan_to_num(target))/50)**2
    loss = mean_masked(error,identified)
    if auxiliaries:
        loss = loss + .1*masked_bce(m,move[batch].masked_fill(~admitted,-1))
        loss = loss + .025*masked_bce(s,side[batch].masked_fill(~admitted,-1))
    return loss,error.detach().masked_fill(~identified,0.).sum(dtype=torch.float64),identified.sum()

@torch.inference_mode()
def predict(net,data):
    net.eval()
    return np.concatenate([net(*(a[i:i+768].to(next(net.parameters()).device) for a in data))[0].cpu().numpy()
                           for i in range(0,len(data[0]),768)])

def fit(arm,seed,fold,train,dev,eval_data,train_data,cp,stamp,device):
    cut = FOLDS[fold][0]
    # The P0 routing matches J0. Random initialization and no auxiliary gradients
    # jointly remove movement pretraining and the auxiliary loss.
    if arm=="P0":
        torch.manual_seed(seed)
        net=Payoff("J0")
        pretrained=net.warning.encoder
        torch.manual_seed(seed)
        net.warning.encoder=type(pretrained)(pretrained.input.in_features)
        net.to(device)
    else:
        net=seed_net(arm,seed,cp,device,"base")
    opt=torch.optim.AdamW(net.parameters(),lr=.0003,weight_decay=.01)
    rng=np.random.default_rng(seed)
    phase = train["t"][:,None]+(H+1)*MIN<=cut
    admitted = train["mask"] & phase[:,None,:] & np.isfinite(train["target"][...,0])
    rows = np.flatnonzero(admitted.any((1,2)))
    y = torch.as_tensor(train["target"],device=device)
    move = torch.as_tensor(train["move"],device=device)
    side = torch.as_tensor(train["side"],device=device)
    maturity = torch.as_tensor(phase[:,None,:],device=device)
    for epoch in (1,2):
        tag = f"{fold}-{arm}-{seed}-{epoch}"
        checkpoint = RUN/(tag+".pt")
        predictions = RUN/(tag+".npy")
        receipt = RUN/(tag+".json")
        if receipt.exists():
            r=json.loads(receipt.read_text())
            assert r["stamp"]==stamp and r["device"]==str(device) and r["checkpoint"]==digest(checkpoint) and r["prediction"]==digest(predictions)
            state=torch.load(checkpoint,map_location=device,weights_only=True)
            net.load_state_dict(state["model"])
            opt.load_state_dict(state["optimizer"])
            rng.bit_generator.state=state["rng"]
            continue
        begun=time.monotonic()
        net.train()
        order=torch.as_tensor(rng.permutation(rows),device=device)
        sums=torch.zeros(2,dtype=torch.float64,device=device)
        for offset in range(0,len(order),128):
            batch=order[offset:offset+128]
            loss, sum_error, count=loss_terms(net,batch,train_data,y,move,side,maturity,arm!="P0")
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),5.)
            opt.step()
            sums+=torch.stack([sum_error,count])
            if offset in (128*63,128*511,128*1535):
                if device.type=="cuda":torch.cuda.synchronize()
                print(tag,"batch",offset//128+1,"seconds",round(time.monotonic()-begun,1),flush=True)
        error,count=sums.tolist()
        assert count==2*admitted.sum()
        scores=predict(net,eval_data)
        np.save(predictions,scores)
        save(checkpoint,dict(model=net.state_dict(),optimizer=opt.state_dict(),
                             rng=rng.bit_generator.state,stamp=stamp))
        result=dict(stamp=stamp,fold=fold,arm=arm,seed=seed,passes=epoch,fit_clocks=len(rows),
                    actions=int(count),updates=int(np.ceil(len(rows)/128))*epoch,fit_mse=2500*error/count,
                    checkpoint=digest(checkpoint),prediction=digest(predictions),
                    seconds=round(time.monotonic()-begun,2),torch=str(torch.__version__),device=str(device))
        if dev is not None:
            # Earlier cut than these labels. Diagnostic only.
            values=dev["target"].astype(float)
            known=dev["mask"] & np.isfinite(values[...,0])
            result["next_block_mse"]=float(np.square(scores[known]-values[known]).mean())
            result["next_block_known_signed"]=int(2*known.sum())
        write_json(receipt,result)
        print(tag,result["fit_mse"],result["seconds"],flush=True)

def train_all(names):
    split=json.loads((EVID/"split.json").read_text())
    assert split["protocol"]==digest(HERE/"PROTOCOL.md")
    assert split["panel"]==digest(PANEL) and split["teacher"]==digest(TEACHER)
    stamp=dict(split=digest(EVID/"split.json"),trainer=digest(HERE/"experiment.py"))
    clock, test = grid()
    device=setup()
    if os.environ.get("CENTRYPTO_HURDLE_DEVICE")=="cpu":
        device=torch.device("cpu")
    torch.set_num_threads(int(os.environ.get("CENTRYPTO_HURDLE_THREADS","4")))
    cp=torch.load(TEACHER,map_location="cpu",weights_only=True)
    assert cp["train_end_exclusive"] <= FOLDS["june"][0]
    from payoff_net import data_inputs
    with np.load(PANEL) as f:
        train={k:f[k] for k in ("t","idx","mask","width","target","move","side")}
    both_idx=np.union1d(train["idx"],test["idx"])
    terms=causal(both_idx)
    tr_terms=terms[np.searchsorted(both_idx,train["idx"])]
    ev_terms=terms[np.searchsorted(both_idx,test["idx"])]
    data=data_inputs(train,cp,device,tr_terms)
    del terms,tr_terms
    for fold in names:
        use=clock.fold.eq(fold).to_numpy()
        dtest={k:v[use] for k,v in test.items()}
        live=data_inputs(dtest,cp,torch.device("cpu"),ev_terms[use])
        dev=None
        if fold!="original":
            index=np.searchsorted(train["idx"],dtest["idx"])
            dev=dict(target=train["target"][index],mask=dtest["mask"])
        np.save(RUN/(fold+"-eligible.npy"),dtest["mask"])
        np.save(RUN/(fold+"-volatility.npy"),ev_terms[use,:,10])
        np.save(RUN/(fold+"-activity.npy"),ev_terms[use,:,8])
        for seed in SEEDS:
            for arm in ARMS:
                fit(arm,seed,fold,train,dev,live,data,cp,stamp,device)
        if not (RUN/(fold+"-ridge.npy")).exists():
            import simple
            simple.ridge(fold,train,data,dtest,live)
        del live,dev,dtest
        gc.collect()
        table=[json.loads(p.read_bytes()) for p in RUN.glob(f"{fold}-*-?.json")]
        pd.DataFrame(table).sort_values(["arm","seed","passes"]).to_csv(EVID/f"{fold}-training.csv",index=False)

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage",choices=("seal","train"))
    cli.add_argument("--folds",nargs="+",choices=FOLDS,default=["original","july-dev","june"])
    args=cli.parse_args()
    if args.stage=="seal":seal()
    else:train_all(args.folds)
