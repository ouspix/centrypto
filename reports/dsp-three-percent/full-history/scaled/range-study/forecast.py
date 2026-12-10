"""Inspect a native historical minute with the selected volatility estimator and frozen fit."""
import argparse
import json

import numpy as np
import pandas as pd
import torch

from range_data import ar, WORK, EVID, HORIZONS
from network import Warning, setup, reference_logits


def forecast(stamp, coin, stage):
    t=pd.to_datetime(stamp,utc=True)
    ms=t.value//1_000_000
    if t.floor("min")!=t or not ar.START<=ms<ar.END or (stage=="historical" and ms<ar.DEV):
        raise ValueError("Choose a minute in the selected checkpoint's prediction range.")
    path=EVID/(stage+".pt")
    assert ar.digest(path)==json.loads((EVID/(stage+".json")).read_text())["checkpoint"]
    cp=torch.load(path,map_location="cpu",weights_only=True)
    device=setup();net=Warning().to(device);net.load_state_dict(cp["state"]);net.eval()
    i=ar.ix(ms);j=ar.COINS.index(coin);start=ar.ix(ar.DEV) if stage=="historical" else 0
    a=start+(i-start)//512*512;b=min(a+512,ar.ix(ar.END))
    w=np.load(WORK/"width.npy",mmap_mode="r")[a:b]
    ref=reference_logits(w,ar.read("recent")[a:b],cp["profile"])
    inputs=(ar.read("x")[a:b],ar.read("eligible")[a:b],np.log(np.where(np.isfinite(w),w,1)),ref)
    with torch.inference_mode():
        prob=net(*(torch.as_tensor(np.array(v),device=device) for v in inputs)).sigmoid()[i-a,j].cpu().numpy()
    estimates=[]
    for k,h in enumerate(HORIZONS):
        v=w[i-a,j,k]
        estimates.append(dict(horizon=h,sigma_pct=float(20*v) if np.isfinite(v) else None,
                         five_sigma_pct=float(100*v) if np.isfinite(v) else None,
                         timely_move_probability=float(prob[k]) if np.isfinite(v) else None))
    return dict(coin=coin,origin=str(t),stage=stage,within_fit=bool(ms<cp["train_end_exclusive"]),estimates=estimates)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("time");cli.add_argument("coin",choices=ar.COINS)
    cli.add_argument("--stage",choices=["historical","final"],default="historical")
    args=cli.parse_args()
    print(json.dumps(forecast(args.time,args.coin,args.stage),indent=2))
