"""Verification of lead boundaries, feasible intervals and unchanged transfer clocks."""
import numpy as np
import pandas as pd

from inputs import KEY, OUT, PERIOD, frame
from lead import grade, native_truth
from transfer import lock

T = 100*PERIOD


def race(a,b,ahi=None,bhi=None):
    f = pd.DataFrame(dict(origin=[T,T],asset=[0,1],bucket0=[7,7],bucket1=[0,0]))
    r=[]
    for i,(l,h) in enumerate(((a,ahi if ahi is not None else a),(b,bhi if bhi is not None else b))):
        e=l==h
        r.append(dict(origin=T,asset=i,possible_episode_start=True,first_hit_mask=1<<(l//60000),
          exact_cross=e,first_trade_hit_ms=T+l if e else -1,side="up" if i==0 else "down",
          cross_lo=T+l,cross_hi=T+h,proved_episode_start=True,episode_start=True,episode=i+1))
    c,p=native_truth(f,pd.DataFrame(r))
    return grade(f[KEY].assign(pred_side=[1,0]),c,p)


def timing():
    # Decision is at +1s. A lead of 75s on coin 0 permanently eliminates its later rival.
    a=race(76000,131000)
    assert a.hit_60.tolist()==[True,False]
    assert not a.could_90.any() and not a.could_120.any()
    a=race(121000,181000)
    assert a.hit_120.tolist()==[True,False] and not a.could_180.any()
    a=race(120000,181000)
    assert a.hit_90.tolist()==[True,False] and not a.could_120.any()
    a=race(120000,181000,179999)
    assert a.hit_90.tolist()==[True,False] and not a.hit_120.any()
    assert a.could_120.tolist()==[True,False]
    a=race(121999,121999)
    assert not a.hit_60.any() and not a.could_60.any()
    a=race(61000,121999)
    assert a.hit_60.tolist()==[True,False]
    a=race(181000,250000)
    assert a.hit_180.tolist()==[True,False]
    print("Passing lead fixtures cover a later rival, interval ambiguity, exact boundaries and simultaneous first prints.")


def receipts():
    lock()
    a = pd.read_parquet(OUT/"transfer-keys.parquet")
    known=np.sort(frame("outer").origin.unique())
    t=np.sort(a.origin.unique())
    parent=t//PERIOD*PERIOD
    p=np.searchsorted(known+PERIOD,parent-PERIOD,side="right")
    assert ((p==len(known))|(known[np.minimum(p,len(known)-1)]+1000>=parent+2*PERIOD)).all()
    assert len(t)==1472 and (np.diff(t)>=PERIOD).all()
    for tag in ("outer","transfer"):
        g = pd.read_parquet(OUT/f"{tag}-clock-ledger.parquet")
        assert not g.duplicated(["arm","origin"]).any()
        assert (g.hit_180<=g.hit_120).all() and (g.hit_120<=g.hit_90).all() and (g.hit_90<=g.hit_60).all()
        assert (g.could_180<=g.could_120).all() and (g.could_120<=g.could_90).all() and (g.could_90<=g.could_60).all()
        s = pd.read_csv(OUT/f"{tag}-scorecard.csv")
        assert s.query("policy=='forced'").issued.eq(s.query("policy=='forced'").scheduled).all()
        for lead in (60,90,120,180):
            assert (s[f"{lead}_lower"]<=s[f"{lead}_upper"]).all()
            assert (s[f"{lead}_upper"]<=s.issued).all()
        assert s[["correct","empty","too_soon","wrong_coin","wrong_side","unresolved"]].sum(axis=1).eq(s.issued).all()
        got=s.query("target<100 and policy=='score'").set_index(["scope","arm","target"])
        hash_=s.query("policy=='matched_hash'").set_index(["scope","arm","target"])
        assert got.issued.reindex(hash_.index).eq(hash_.issued).all()
        p=pd.read_csv(OUT/f"{tag}-paired.csv")
        assert p.bound_lo.le(p.gain).all() and p.bound_hi.ge(p.gain).all()
    w=pd.read_parquet(OUT/"transfer-window-evidence.parquet")
    k=pd.read_parquet(OUT/"transfer-path-keys.parquet")
    assert not w.duplicated(KEY).any() and len(w)==len(k.drop_duplicates(KEY))
    assert k.warning.nunique()==1472
    print("Passing archive checks cover locked predictions and thresholds, no overlapping reference windows, paired gates and complete ledgers.")


if __name__=="__main__":
    timing()
    receipts()
