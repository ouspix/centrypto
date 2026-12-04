"""Development-only causal STFT synchrosqueezing and ridge revisions."""
import time
import numpy as np
import pandas as pd
from scipy.signal import get_window

from audit_common import OUT,DAY,MIN,RT,TABLE,pq,write_csv
from history import load_panel

WINDOW=64
SCALES=np.linspace(1/48,1/6,32)
OFFSETS=(0,4,12,24)


def transform(history,known):
    # The discrete phase advance over adjacent tapered windows estimates the
    # local frequency. Reassign each spectral coefficient's power to its
    # closest frequency cell. All timestamps below are window end times.
    taper=get_window("hann",WINDOW,fftbins=False)
    current=np.fft.fft(np.where(known[:,1:],history[:,1:],0.)*taper,n=128,axis=1)[:,:25]
    prior=np.fft.fft(np.where(known[:,:-1],history[:,:-1],0.)*taper,n=128,axis=1)[:,:25]
    hz=np.angle(current*np.conj(prior))/(2*np.pi)
    wanted=(hz>=SCALES[0])&(hz<=SCALES[-1])
    powers=np.abs(current)**2
    cell=np.searchsorted((SCALES[:-1]+SCALES[1:])/2,hz)
    energy=np.zeros((len(history),len(SCALES)))
    m,j=np.where(wanted)
    np.add.at(energy,(m,cell[m,j]),powers[m,j])
    strongest=energy.argmax(axis=1)
    peak=energy[np.arange(len(history)),strongest]
    total=energy.sum(axis=1)
    raw=powers[:,3:22].sum(axis=1)
    share=peak/np.maximum(total,1e-20)
    fit=(known.sum(axis=1)>=.90*known.shape[1])&(share>=.30)&(total>1e-10)
    return np.where(fit,SCALES[strongest],np.nan),share,raw


def estimates(x,m,indices):
    shape=(len(indices),x.shape[1])
    freqs=np.empty(shape)
    confidence=np.empty(shape)
    energy=np.empty(shape)
    for begin in range(0,len(indices),480):
        s=slice(begin,begin+480)
        ind=indices[s,None]+np.arange(-WINDOW,1)
        vals=x[ind].transpose(0,2,1).reshape(-1,WINDOW+1)
        masks=m[ind].transpose(0,2,1).reshape(-1,WINDOW+1)
        for out,z in zip((freqs,confidence,energy),transform(vals,masks)):
            out[s]=z.reshape(-1,x.shape[1])
    return freqs,confidence,energy


def wavelet_energy(x,m,indices):
    from dsp_frontends import band
    z=[]
    for period in (6,12,24,48):
        a,b=band(x,m,period)
        z.append(np.where(b[indices],a[indices]**2,np.nan))
    return z


def main():
    begin=time.monotonic()
    p=load_panel()
    origin=p["origin"]
    _,a,b,c=TABLE[0]
    x=p["values"][:,:,0]*10000
    m=p["observed"][:,:,0]
    warmup=256
    idx=np.flatnonzero((origin<b)&(np.arange(len(origin))>=warmup))
    rng=np.random.default_rng(552)
    surrogate=abs(x)*rng.choice([-1.,1.],size=x.shape)
    records=[]; summaries=[]; control=[]
    for kind,prices in [("native",x),("volatility_matched_sign_surrogate",surrogate)]:
        ref,_,_=estimates(prices,m,idx-12)
        older,_,_=estimates(prices,m,idx-24)
        wave=wavelet_energy(prices,m,idx)
        def band_id(indices):
            z=np.stack(wavelet_energy(prices,m,indices),axis=0)
            return np.where(np.isfinite(z).all(axis=0),np.nan_to_num(z,nan=-1.).argmax(axis=0),-1)
        w0,wprev,wwide=band_id(idx),band_id(idx-12),band_id(idx-24)
        wlater=band_id(idx+24)
        dev=((origin[idx]>=a)&(idx+24<np.searchsorted(origin,b)))[:,None]
        for delay in OFFSETS:
            w=band_id(idx+delay)
            have=(w>=0)&dev
            persistent=have&(w==w0)&(w==wprev)&(w==wwide)
            stable=have&(w==wlater)
            control.append(dict(scenario=kind,delay=delay,decisions=int(have.sum()),
                persistence=persistent.sum()/max(1,have.sum()),later_same_band=stable.sum()/max(1,have.sum())))
        ridge={i:estimates(prices,m,idx+i) for i in OFFSETS}
        # The comparison uses windows with different physical end times.
        # It measures frequency persistence across those windows.
        # Endpoints after the sealed development cutoff are censored.
        reference=ridge[24][0].copy()
        reference[(idx+24>=np.searchsorted(origin,b))]=np.nan
        for delay,(f,conf,en) in ridge.items():
            f=f.copy()
            f[(idx+delay>=np.searchsorted(origin,b))]=np.nan
            r=np.isfinite(f)
            persistent=r&np.isfinite(ref)&np.isfinite(older)&(abs(np.log(f/ref))<=np.log(1.2))&(abs(np.log(f/older))<=np.log(1.2))
            stable=r&np.isfinite(reference)&(abs(np.log(f/reference))<=np.log(1.2))
            window_ok=idx+24<np.searchsorted(origin,b)
            g=pd.DataFrame(dict(origin=np.repeat(origin[idx],x.shape[1]),asset=np.tile(np.arange(x.shape[1]),len(idx)),scenario=kind,
                 delay=delay,ridge_hz=f.ravel(),later_hz=reference.ravel(),confidence=conf.ravel(),stft_energy=en.ravel(),
                 persistent=persistent.ravel(),stable=stable.ravel(),
                 comparable=np.ravel(r&np.broadcast_to(window_ok[:,None],r.shape)),
                 **{f"wavelet_energy_{n}":v.ravel() for n,v in zip((6,12,24,48),wave)}))
            dev=g[g.origin>=a]
            present=dev.ridge_hz.notna()
            keep=dev.persistent
            summaries.append(dict(scenario=kind,delay=delay,decisions=len(dev),ridge_rows=int(present.sum()),
                                  persistent=int(keep.sum()),dates=dev[keep].origin.floordiv(DAY).nunique(),
                                  instruments=dev[keep].asset.nunique(),
                                  persistence=keep.sum()/max(1,present.sum()),
                                  stable_fraction=dev.stable.sum()/max(1,dev.comparable.sum())))
            records.append(g)
    f=pd.DataFrame(summaries)
    ref=f.query("scenario=='native' and delay==4").iloc[0]
    surrogate=f.query("scenario!='native' and delay==4").iloc[0]
    f["native_gate"]=bool(ref.dates>=30 and ref.instruments>=8 and ref.stable_fraction>=.70 and
                          (ref.persistence-surrogate.persistence)>=.10)
    f["estimand"]="frequency agreement across windows with different physical end times"
    f["reference_window_end_delay_bars"]=24
    f["total_seconds"]=time.monotonic()-begin
    write_csv("ridge-diagnostic",f)
    write_csv("ridge-wavelet-control",pd.DataFrame(control))
    pq(pd.concat(records,ignore_index=True),OUT/"ridge-prefix-estimates.parquet")


if __name__=="__main__":
    main()
