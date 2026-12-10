"""Inspect a historical coin and origin with either saved checkpoint."""
import argparse
import json

import numpy as np
import pandas as pd
import torch
from scaled_data import ar, WORK, EVIDENCE, HORIZONS
from scaled_net import Warning, reference_logits, setup


def forecast(time, coin, stage):
    t = pd.to_datetime(time,utc=True)
    ms = t.value//1_000_000
    if t.floor("min") != t or not ar.START<=ms<ar.END:
        raise ValueError("Choose a UTC minute in the study archive.")
    if stage=="historical" and ms<ar.DEV:
        raise ValueError("The evaluation weights may only be inspected from May 21 onward.")
    path = EVIDENCE/(stage+".pt")
    assert ar.digest(path) == json.loads((EVIDENCE/(stage+".json")).read_text())["checkpoint"]
    cp = torch.load(path,weights_only=True,map_location="cpu")
    device = setup()
    net = Warning().to(device)
    net.load_state_dict(cp["state"])
    net.eval()
    i,j = ar.ix(ms),ar.COINS.index(coin)
    # Match the archived CUDA batch geometry. Each timestamp has independent peer attention.
    start = ar.ix(ar.DEV) if stage=="historical" else 0
    a = start + (i-start)//512*512
    b = min(a+512,ar.ix(ar.END))
    w = np.load(WORK/"width.npy",mmap_mode="r")[a:b]
    ref = reference_logits(w,ar.read("recent")[a:b],cp["profile"])
    inputs = [torch.as_tensor(np.array(v),device=device) for v in (ar.read("x")[a:b],ar.read("eligible")[a:b],
              np.log(np.where(np.isfinite(w),w,1.)),ref)]
    with torch.inference_mode():
        p = net(*inputs).sigmoid()[i-a,j].cpu().numpy()
    rows = []
    for k,h in enumerate(HORIZONS):
        finite = np.isfinite(w[i-a,j,k])
        rows.append(dict(minutes=h,eligible=bool(finite),barrier_pct=float(100*w[i-a,j,k]) if finite else None,
                         timely_either_probability=float(p[k]) if finite else None))
    return dict(coin=coin,origin=str(t),stage=stage,within_fit=bool(ms<cp["train_end_exclusive"]),estimates=rows)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("time")
    cli.add_argument("coin",choices=ar.COINS)
    cli.add_argument("--stage",choices=("historical","final"),default="final")
    args = cli.parse_args()
    print(json.dumps(forecast(args.time,args.coin,args.stage),indent=2))
