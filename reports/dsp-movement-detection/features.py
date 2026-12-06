"""One fixed matched incremental test for causal multiscale energy and envelope."""
import numpy as np
import pandas as pd

from benchmark import OUT, ZIP, KEY, STAGES, fit_classifier, panel_and_labels, index_frame
from dsp_frontends import AVERAGE, SCALES, WINDOW, rolling, summarize


def summaries(signed, seen):
    windows={WINDOW,*(AVERAGE+4*s for s in SCALES),
             *(AVERAGE+4*(s+r) for s in SCALES for r in SCALES if r>s)}
    parts=[]
    for length in sorted(windows):
        for x in (signed*signed,abs(signed)):
            v,m=summarize(x,seen,length)
            parts.extend((v,m))
    gate=rolling(seen,WINDOW)>=.9*WINDOW
    return np.stack(parts,axis=2).astype("float32"),gate


def fit_and_predict():
    p,splits,y,known=panel_and_labels()
    width=np.load(ZIP/"vol.npy",mmap_mode="r")
    values=np.asarray(p["values"][:,:,[0,1,2,5,6,7,9]],dtype="float32")
    observed=p["observed"][:,:,[0,1,2,5,6,7,9]]&np.isfinite(values)
    signed=np.where(observed[:,:,0],values[:,:,0]*10000,0)
    extra,support=summaries(signed,observed[:,:,0])
    # Base control uses identical availability flags and recent 5-minute information.
    v=np.where(observed,values,0)
    history=[v,observed,np.log1p(width[...,None])]
    for k in (1,2,5):
        history += [np.roll(v[:,:,:2],k,axis=0),np.roll(observed[:,:,:2],k,axis=0)]
    base=np.concatenate(history,axis=2)
    assert np.isfinite(base).all()
    support[:WINDOW-1]=False
    j=splits["train"]
    train=known["train"]&support[j]
    controls=[]
    for arm in ("price_activity","multiscale"):
        x=base if arm=="price_activity" else np.concatenate((base,extra),axis=2)
        model=fit_classifier(x[j][train],y[j][train])
        out=[]
        for stage in ("tune",*STAGES):
            ix=splits[stage]
            use=p["active"][ix]&support[ix]
            f=index_frame(p,ix,use,stage)
            q=model.predict_proba(x[ix][use])
            f[arm]=q[:,1:5].sum(1)
            out.append(f[KEY+[arm]])
        controls.append(pd.concat(out,ignore_index=True))
    f=controls[0].merge(controls[1],on=KEY,validate="one_to_one")
    assert len(f)==len(controls[0])==len(controls[1])
    f.to_parquet(OUT/"matched-features.parquet",index=False,compression="zstd")
    print(f"Matched HGB fits used {train.sum():,} common training rows and {len(f):,} common forecast rows.",flush=True)


if __name__=="__main__":
    fit_and_predict()
