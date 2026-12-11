"""Compare payoff models with the transparent round-trip-cost forecast."""
import json

import numpy as np
import pandas as pd

from shared import ar, OUT, EVID, setup_dirs
from panel import PARTS


def main():
    setup_dirs()
    p=np.load(OUT/"panel.npz")
    in_panel=p["section"]>=2
    phase=p["section"][in_panel]
    target=p["target"][in_panel]
    mask=p["mask"][in_panel]
    mature=p["mature"][in_panel,None,:]
    training=json.loads((EVID/"training.json").read_text())
    compare=["linear","small_tree",*(f"{arm}-{seed}-base" for arm in ("C2","J0","J1") for seed in (17,29,43))]
    rows=[]; tails=[]
    for k in (2,3,4):
        used=phase==k
        allowed=(mask&mature)[used]
        actual=target[used]
        observed=allowed[...,None]&np.isfinite(actual)
        errors=(actual[observed]+14.)**2
        cap=np.quantile(errors,.99)
        part=PARTS[k]
        tails.append(dict(period=part,n=len(errors),cost_only_mse=errors.mean(),
                          top_1_pct_loss_fraction=errors[errors>=cap].sum()/errors.sum(),
                          tails_abs_error_99_bp=cap**.5))
        for model in compare:
            v=np.load(OUT/(model+"-predictions.npy"),mmap_mode="r")[used]
            e=(v[observed]-actual[observed])**2
            gain=errors-e
            focal=np.where(allowed[...,None],v,-np.inf).reshape(len(v),-1)
            maximum=focal.max(1); ix=focal.argmax(1)
            eligible=np.isfinite(maximum)
            win=actual[np.arange(len(v)),ix//8,(ix//2)%4,ix%2]
            known=eligible&np.isfinite(win)
            take=eligible&(maximum>0)
            rows.append(dict(model=model,period=part,n=len(errors),mse_gain_vs_cost_only=gain.mean(),
                gain_below_99pct_cost_only_error=gain[errors<cap].mean(),gain_top_1pct=gain[errors>=cap].mean(),
                network_selected=take.sum(),top_available_sigma=np.std(maximum[eligible]),
                top_available_max=maximum[eligible].max(),top_available_known=known.sum(),
                top_available_net_mean=win[known].mean(),mean_predicted_top_available=maximum[eligible].mean(),
                top_actual_positive=(win[known]>0).sum()))
    pd.DataFrame(rows).to_csv(EVID/"forecast-vs-cost-only.csv",index=False)
    pd.DataFrame(tails).to_csv(EVID/"payoff-tails.csv",index=False)
    print(pd.DataFrame(tails).to_string(index=False),flush=True)


if __name__=="__main__":
    main()
