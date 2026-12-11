import sys
import numpy as np
import pandas as pd
from settings import HERE,RT,OUT,EVID,COINS,MAY,JUNE,END,N,MIN,digest,alloc,savej
sys.path.insert(0,str(HERE.parent/"dsp-per-coin-warnings"))
from forecast import capacity,one,reference,anchor_metadata,designs,key_of,fit_bundle

def run():
    norm=fit_bundle()
    mu,sd=norm["mean"].numpy(),norm["sd"].numpy()
    path=RT/"action-values/all-minutes"
    times=np.load(path/"origin.npy",mmap_mode="r")
    earliest=np.searchsorted(times,MAY); cutoff=np.searchsorted(times,JUNE)
    assert np.array_equal(times[earliest:cutoff],np.arange(MAY,JUNE,MIN))
    x=alloc("inputs",(N,14,len(mu)*2),"float32")
    valid=alloc("eligible",(N,14),"bool")
    size=cutoff-earliest
    x[:size]=np.load(path/"x.npy",mmap_mode="r")[earliest:cutoff]
    valid[:size]=np.load(path/"eligible.npy",mmap_mode="r")[earliest:cutoff]
    # Check every May fit/dev clock already frozen by the joint-return archive.
    old=RT/"joint-net-return"
    clocks=pd.read_parquet(old/"clocks.parquet")
    use=clocks.panel.isin(["fit","dev"])
    idx=(clocks.origin[use].to_numpy()-MAY)//MIN
    mask=np.load(old/"m.npy",mmap_mode="r")[use]
    np.testing.assert_array_equal(valid[idx],mask)
    np.testing.assert_allclose(x[idx][mask],np.load(old/"x.npy",mmap_mode="r")[use][mask],rtol=0,atol=0)
    raw=reference()
    ref=raw[raw.stage.isin(["confirmation","reserve"])]
    meta=anchor_metadata(raw)
    panel=capacity.load_panel()
    start,minutes,_=capacity.replay.tape(panel)
    native=one.native_features(start,minutes)
    last_tape=RT/"per-coin-warnings/minute-forecasts.parquet"
    for i in range(size,N,7*1440):
        t=np.arange(i,min(N,i+7*1440))*MIN+MAY
        frame=pd.read_parquet(last_tape,filters=[("origin",">=",int(t[0])),("origin","<=",int(t[-1]))],columns=["origin","asset","source"])
        np.testing.assert_array_equal(frame.origin.to_numpy().reshape(-1,14)[:,0],t)
        ok=frame.source.eq("network").to_numpy().reshape(-1,14)
        f=frame[frame.source.eq("network")][["origin","asset"]].reset_index(drop=True)
        f["offset"]=(f.origin//MIN%5).astype("int8")
        rawx=designs(f,meta,start,minutes,native)
        enc=np.column_stack([np.nan_to_num(np.clip((rawx-mu)/sd,-12,12)),~np.isfinite(rawx)])
        block=np.zeros((len(t),14,enc.shape[1]),np.float32)
        block[ok]=enc
        x[i:i+len(t)]=block;valid[i:i+len(t)]=ok
    x.flush();valid.flush()
    savej(EVID/"feature-provenance.json",dict(may_verified_clocks=int(len(idx)),may_eligible=int(valid[:size].sum()),
          outer_eligible=int(valid[size:].sum()),movement_checkpoint=digest(HERE.parent/"dsp-per-coin-warnings/evidence/per-coin.pt"),
          outer_tape_sha256=digest(last_tape),may_source_sha256=digest(path/"x.npy")))
    print("Causal feature grid complete",x.shape,flush=True)
if __name__=="__main__":run()
