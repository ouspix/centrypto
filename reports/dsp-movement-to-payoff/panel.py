"""Build a sampled candidate-wide panel against reconciled native endpoints."""
import json
import sys

import numpy as np
import pandas as pd

from shared import ROOT, ar, HORIZONS, grade, OUT, EVID, setup_dirs, hashes
from range_data import WORK as RANGE, EVID as RANGE_EVID

sys.path.insert(0,str(ROOT/"reports/dsp-warning-breakout"))
from bracket_path import prepare
from print_extract import read_catalog

MIN=ar.MIN
HOUR=60*MIN
CUTS=[ar.MAY,ar.JUNE,int(pd.Timestamp("2026-07-01",tz="UTC").value//10**6),
      int(pd.Timestamp("2026-07-16",tz="UTC").value//10**6),ar.PIVOT,ar.END]
PARTS=("may","fit","dev","early","late")
TERMS=("p0","t0","p2","t2","p10","t10","h","l","tie0","tie2","tie10","known")


def choose():
    rng=np.random.default_rng(1701)
    clocks=np.arange(ar.MAY,ar.END,10*MIN)
    clocks=clocks+rng.integers(10,size=len(clocks))*MIN
    valid=clocks<ar.END
    clocks=clocks[valid]
    return clocks, np.searchsorted(CUTS[1:],clocks,side="right")


def native(book):
    shapes=(ar.ix(ar.END)-ar.ix(ar.MAY),len(ar.COINS))
    result=np.full((*shapes,len(TERMS)),np.nan)
    catalog=read_catalog()
    sources={}
    folder=ar.RT/"joint-net-return/marks"
    for day in pd.date_range("2026-05-01","2026-12-01",tz="UTC"):
        day=day.strftime("%Y-%m-%d")
        f=folder/(day+".parquet")
        if not f.exists():continue
        meta=json.loads(f.with_suffix(".json").read_text())
        actual=ar.digest(f)
        assert meta["status"]=="verified" and actual==meta["marks_sha256"]
        assert meta["raw_sha256"]==catalog[day]["lfs"]["oid"]
        sources[str(f.relative_to(ROOT))]=actual
        table=pd.read_parquet(f)
        table=table[(table.minute>=ar.MAY)&(table.minute<ar.END)]
        for coin,g in table.groupby("coin"):
            j=ar.COINS.index(coin); times=g.minute.to_numpy()
            i=(times-ar.MAY)//MIN
            assert not g.minute.duplicated().any()
            observed=book.bars[coin].outcome[(times-book.start)//MIN]
            close=g[list("ohlcv")].to_numpy()
            ok=np.isclose(close,observed,rtol=np.array([0,0,0,0,1e-8]),atol=np.array([1e-10]*4+[1e-8])).all(1)
            ok&=((g.n==g.ids)&(g.invalid==0)&(g.n>0)).to_numpy()
            equal_all=(g.h==g.l)
            equal_after=(g.high2==g.low2)
            fields=[g.o,g.t0,g.p2,g.t2,g.p10,g.t10,g.h,g.l,equal_all,equal_after,equal_after,np.ones(len(g))]
            result[i[ok],j]=np.column_stack(fields)[ok]
    return dict(zip(TERMS,np.moveaxis(result,-1,0))),sources


def factors(book, coin, ent,ex):
    out=np.full(ent.shape,np.nan)
    known=np.isfinite(ent)&np.isfinite(ex)
    for i in np.flatnonzero(known):
        out[i]=book.funding_factor(coin,ent[i],ex[i])[0]
    return out


def payoff(raw_in,raw_out,factor,fee_bp=4.5,slip_bp=2.5):
    sides=np.array([1.,-1.])
    slip=slip_bp/1e4
    a=raw_in[...,None]*(1+sides*slip)
    b=raw_out[...,None]*(1-sides*slip)
    scale=1e4/a
    gross=sides*(raw_out-raw_in)[...,None]*scale
    fee=fee_bp/1e4*(a+b)*scale
    slip_cost=slip*(raw_in+raw_out)[...,None]*scale
    funding=-sides*factor[...,None]*scale
    return gross-fee-slip_cost+funding,gross,fee,slip_cost,funding


def prepare_panel():
    setup_dirs()
    book=prepare(ar.MAY,ar.END-MIN)
    t,s=choose(); idx=ar.ix(t); ref_idx=idx-ar.ix(ar.MAY)
    stamp=json.loads((RANGE_EVID/"sources.json").read_text())
    for name in ("width","outcome"):
        assert ar.digest(RANGE/(name+".npy"))==stamp["derived"][name]
    source=json.loads((ROOT/"reports/dsp-three-percent/full-history/scaled/evidence/sources.json").read_text())["inputs"]
    for name in ("active","x","recent","eligible"):
        p=ar.OUT/(name+".npy")
        assert ar.digest(p)==source[str(p.relative_to(ROOT))]
    mark,sources=native(book)
    snap=OUT/"native-marks.npz"
    np.savez_compressed(snap,**mark)
    print("Reconciled",int(np.isfinite(mark["p2"]).sum()),"native minute entry marks",flush=True)
    last=np.array(CUTS[1:])[s]
    horizon=np.asarray(HORIZONS)
    mature=t[:,None]+(horizon+1)*MIN<=last[:,None]
    width=np.load(RANGE/"width.npy",mmap_mode="r")[idx]
    active=ar.read("active")[idx]
    mask=active[...,None]&np.isfinite(width)
    touch=np.load(RANGE/"outcome.npy",mmap_mode="r")[idx]
    known=(touch>0)|(touch==-horizon)
    ymove=np.where(known&mature[:,None,:],touch>=3,-1).astype("int8")
    hi=ar.read("high",ar.LATER);lo=ar.read("low",ar.LATER);close=ar.read("close",ar.LATER)
    anchor=np.vstack([np.full(len(ar.COINS),np.nan),close[:-1]])[ref_idx]
    ys=np.full(touch.shape,-1,dtype="int8")
    for j,h in enumerate(HORIZONS):
        hit=(touch[...,j]>=3)&mature[:,j,None]
        a,b=np.nonzero(hit)
        pos=ref_idx[a]+touch[a,b,j]-1
        up=hi[pos,b]>=anchor[a,b]*(1+width[a,b,j])
        dn=lo[pos,b]<=anchor[a,b]*(1-width[a,b,j])
        ok=up^dn
        ys[a[ok],b[ok],j]=up[ok]
    exidx=np.minimum(ref_idx[:,None]+horizon,len(close)-1)
    p0=mark["p0"][exidx].transpose(0,2,1);t0=mark["t0"][exidx].transpose(0,2,1)
    price=np.where(mature[:,None,:],p0,np.nan);end=np.where(mature[:,None,:],t0,np.nan)
    base=mark["p2"][ref_idx];start=mark["t2"][ref_idx]
    delayed=mark["p10"][ref_idx]; delayed_start=mark["t10"][ref_idx]
    factor=np.empty(price.shape);factor10=np.empty_like(factor)
    for c,coin in enumerate(ar.COINS):
        for j in range(len(horizon)):
            factor[:,c,j]=factors(book,coin,start[:,c],end[:,c,j])
            factor10[:,c,j]=factors(book,coin,delayed_start[:,c],end[:,c,j])
    # Known empty entry window when a reconciled minute contains prints but none at/after +2s.
    cancel=np.isfinite(mark["known"][ref_idx]) & ~np.isfinite(base)
    strict=(mark["tie2"][ref_idx][...,None]==1)&(mark["tie0"][exidx].transpose(0,2,1)==1)
    got_y=payoff(base[...,None],price,factor)[0]
    np.savez_compressed(OUT/"panel.npz",t=t,section=s,idx=idx,width=width,mask=mask,mature=mature,
                        target=got_y,entry=base,entry_ms=start,exit=price,exit_ms=end,strict=strict,
                        slow=delayed,slow_ms=delayed_start,factor=factor,factor10=factor10,
                        move=ymove,side=ys,touch=touch,cancel=cancel)
    rows=[]
    for a,section in enumerate(PARTS):
        for j,h in enumerate(HORIZONS):
            for c,coin in enumerate(ar.COINS):
                block=(s==a)&mature[:,j]
                use=block&mask[:,c,j]
                good=use&np.isfinite(got_y[:,c,j,0])
                rows.append(dict(section=section,coin=coin,horizon=h,clocks=block.sum(),eligible=use.sum(),
                                 priced=good.sum(),strict_certifiable=(good&strict[:,c,j]).sum(),
                                 cancelled=(use&cancel[:,c]).sum(),unknown=(use&~good&~cancel[:,c]).sum()))
    pd.DataFrame(rows).to_csv(EVID/"panel-coverage.csv",index=False)
    ar.savej(EVID/"panel-manifest.json",dict(protocol=ar.digest(ROOT/"reports/dsp-movement-to-payoff/PROTOCOL.md"),
             timing="first verified minute print at/after 2s; archive order where tie unresolved; separate certifiable strict flag",
             upstream=source,widths=stamp["derived"],marks=sources,outputs=hashes([snap,OUT/"panel.npz"])))
    print(pd.DataFrame(rows).groupby("section")[["eligible","priced","strict_certifiable","cancelled","unknown"]].sum(),flush=True)


if __name__=="__main__":
    prepare_panel()
