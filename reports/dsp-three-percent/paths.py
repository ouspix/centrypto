"""Historical labels for overlapping, fixed-anchor, first-touch forecasts."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"dsp-per-coin-return"))
from settings import MAY, DEV, JUNE, END, MIN, COINS, ROOT, RT, arr, digest, savej

EVID = HERE/"evidence"
WORK = RT/"three-percent"
WORK.mkdir(exist_ok=True)
PIVOT = pd.Timestamp("2026-08-01",tz="UTC").value//1000000
PART = {k:((s-MAY)//MIN,(e-MAY)//MIN) for k,s,e in [
    ("fit",MAY,DEV),("dev",DEV,JUNE),("early",JUNE,PIVOT),("late",PIVOT,END)]}
LIMITS = np.array([2,15,60,240,1440,2147483647],dtype=np.int64)
START = np.r_[0,LIMITS[:-1]]


def exposure(d):
    """Number of one-minute trials observed before or including the terminal bar."""
    elapsed=np.maximum(d[...,None]-START,0)
    elapsed[...,:-1]=np.minimum(elapsed[...,:-1],LIMITS[:-1]-START[:-1])
    return elapsed


def paths(anchor,high,low,posthigh,postlow):
    n=len(anchor)
    ok=np.isfinite(high)&np.isfinite(low)&(low>0)&(high>=low)
    maxima=[np.where(ok,high,np.inf)]
    minima=[np.where(ok,low,-np.inf)]
    half=1
    while 2*half<=n:
        maxima.append(np.maximum(maxima[-1][:-half],maxima[-1][half:]))
        minima.append(np.minimum(minima[-1][:-half],minima[-1][half:]))
        half*=2
    origin=np.arange(n)
    cursor=origin.copy()
    # Inclusive crossing allowing numerical roundoff in decimal market quotes.
    upper=anchor*1.03
    lower=anchor*.97
    upper-=np.spacing(upper)*2
    lower+=np.spacing(lower)*2
    for level in reversed(range(len(maxima))):
        length=1<<level
        idx=np.minimum(cursor,n-length)
        clear=(cursor+length<=n)&(maxima[level][idx]<upper)&(minima[level][idx]>lower)
        cursor+=length*clear
    at=np.minimum(cursor,n-1)
    touch=(cursor<n)&ok[at]&np.isfinite(anchor)&(anchor>0)
    up=high[at]>=upper
    down=low[at]<=lower
    first=cursor==origin
    confirmed_first=(posthigh>=upper)|(postlow<=lower)
    uncertain_first=touch&first&~confirmed_first
    touch &= ~uncertain_first
    event=np.where(~touch,0,np.where(up&down,3,np.where(up,1,2))).astype(np.int8)
    duration=(cursor-origin+touch.astype(int)).astype(np.int32)
    reason=np.where(touch,0,np.where(cursor==n,1,np.where(uncertain_first,3,2))).astype(np.int8)
    return duration,event,reason


def fixtures():
    h=np.array([100.,103.,100.,103.,103.,np.nan])
    l=np.array([100.,100.,97.,97.,100.,np.nan])
    a=np.full(len(h),100.)
    ph=h.copy();ph[4]=100.
    d,e,r=paths(a,h,l,ph,l)
    assert d.tolist()==[2,1,1,1,0,0] and e.tolist()==[1,1,2,3,0,0]
    assert r.tolist()==[0,0,0,0,3,2]
    d,e,r=paths(a[:3],np.full(3,100.),np.full(3,100.),a[:3],a[:3])
    assert d.tolist()==[3,2,1] and np.all(r==1) and not e.any()
    np.testing.assert_array_equal(exposure(np.array([2,3,1501])).sum(-1),[2,3,1501])


def prepare():
    fixtures()
    old=json.loads((HERE.parent/"dsp-per-coin-paired/evidence/input-digests.json").read_text())
    wanted=["inputs","eligible","high","low","close","posthigh","postlow"]
    files=[RT/"per-coin-return"/(x+".npy") for x in wanted]
    files+= [HERE.parent/"dsp-per-coin-warnings/evidence/per-coin.pt",RT/"joint-net-return/clocks.parquet"]
    digests={str(p.relative_to(ROOT)):digest(p) for p in files}
    assert all(old.get(k)==v for k,v in digests.items())
    assert digest(HERE/"PROTOCOL.md")== (HERE/"PROTOCOL.sha256").read_text().split()[0]
    savej(EVID/"inputs.json",digests)
    h,l,c,ph,pl=(arr(x) for x in ["high","low","close","posthigh","postlow"])
    anchor=np.roll(c,1,axis=0);anchor[0]=np.nan
    active=np.array(arr("eligible"))&np.isfinite(anchor)&(anchor>0)
    returns=np.log(pd.DataFrame(c)).diff().abs()
    recent=returns.rolling(60,min_periods=45).mean().shift(1).to_numpy()
    a,b=PART["fit"]
    cuts=np.nanquantile(np.where(active[a:b],recent[a:b],np.nan),[1/3,2/3],axis=0)
    regime=np.where(np.isfinite(recent), (recent>cuts[0]).astype(int)+(recent>cuts[1]).astype(int),3).astype(np.int8)
    obs=np.zeros(c.shape,np.int32);ev=np.zeros(c.shape,np.int8);rs=np.zeros(c.shape,np.int8)
    rng=np.random.default_rng(42)
    checks=0
    for stage,(a,b) in PART.items():
        for j in range(len(COINS)):
            col=(slice(a,b),j)
            obs[col],ev[col],rs[col]=paths(anchor[col],h[col],l[col],ph[col],pl[col])
            for i in rng.choice(np.flatnonzero(active[col]),size=12,replace=False):
                ii=a+i
                p=anchor[ii,j];up=np.nextafter(np.nextafter(p*1.03,-np.inf),-np.inf)
                dn=np.nextafter(np.nextafter(p*.97,np.inf),np.inf)
                count=kind=0
                for k in range(ii,b):
                    if not (np.isfinite(h[k,j]) and np.isfinite(l[k,j]) and h[k,j]>=l[k,j]>0): break
                    u=h[k,j]>=up;v=l[k,j]<=dn
                    if k==ii and (u or v) and not (ph[k,j]>=up or pl[k,j]<=dn): break
                    count+=1
                    if u or v:
                        kind=3 if u and v else (1 if u else 2)
                        break
                assert (count,kind)==(obs[ii,j],ev[ii,j])
                checks+=1
        assert np.all(obs[a:b] <= np.arange(b-a,0,-1)[:,None])
    np.savez_compressed(WORK/"labels.npz",duration=obs,event=ev,reason=rs,active=active,regime=regime,cuts=cuts)
    rows=[]
    for stage,(a,b) in PART.items():
        for j,coin in enumerate(COINS):
            k=active[a:b,j];events=ev[a:b,j][k];reason=rs[a:b,j][k];dur=obs[a:b,j][k]
            rows.append(dict(partition=stage,coin=coin,eligible=int(k.sum()),up=int((events==1).sum()),
                down=int((events==2).sum()),side_unknown=int((events==3).sum()),gap=int((reason==2).sum()),
                boundary=int((reason==1).sum()),decision_minute_uncertain=int((reason==3).sum()),
                observed_minutes=int(dur.sum())))
    pd.DataFrame(rows).to_csv(EVID/"coverage.csv",index=False)
    savej(EVID/"labels.json",dict(sha256=digest(WORK/"labels.npz"),direct_scans=checks,
          missing_reason_codes=["event","partition boundary","gap","uncertain decision minute"]))
    print("Archive label checks:",checks,flush=True)


if __name__=="__main__":
    prepare()
