"""Reconcile native marks and label every usable pre-test minute."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from shared import ROOT, ar, HORIZONS, OUT as PRIOR, EVID as PRIOR_EVID, hashes
from panel import CUTS, payoff, prepare, read_catalog
from range_data import bars, WORK as RANGE, EVID as RANGE_EVID

OUT=ar.RT/"movement-to-payoff-full-pretest"
EVID=HERE/"evidence"
MIN=ar.MIN
HOUR=60*MIN
JUL,CUTOFF=CUTS[2:4]
MARKS=("p0","t0","p2","t2","known")
FUNDING_VALUATION = "Archived settlement rate multiplied by the last positive-volume native candle close in the ten minutes before the hour."


def setup_dirs():
    assert ar.digest(HERE/"PROTOCOL.md")==(HERE/"PROTOCOL.sha256").read_text().strip()
    assert ar.digest(HERE/"REVIEW_PROTOCOL.md")==(HERE/"REVIEW_PROTOCOL.sha256").read_text().strip()
    OUT.mkdir(exist_ok=True)
    EVID.mkdir(exist_ok=True)


def endpoints(book):
    stop=ar.ix(CUTOFF)
    m={k:np.full((stop,len(ar.COINS)),np.nan) for k in MARKS}
    old_meta=json.loads((PRIOR_EVID/"panel-manifest.json").read_text())
    old=PRIOR/"native-marks.npz"
    assert ar.digest(old)==old_meta["outputs"][str(old.relative_to(ROOT))]
    may=ar.ix(ar.MAY)
    with np.load(old) as old_marks:
        for k in MARKS:
            m[k][may:]=old_marks[k][:stop-may]
    audit=[]
    sources={}
    catalog=read_catalog()
    directory=OUT/"earlier-archive/marks"
    for day in pd.date_range(pd.Timestamp(ar.START,unit="ms",tz="UTC").floor("D"),pd.Timestamp(ar.MAY-MIN,unit="ms",tz="UTC"),freq="D"):
        label=day.strftime("%Y-%m-%d")
        path=directory/(label+".parquet")
        receipt=path.with_suffix(".json")
        rec=json.loads(receipt.read_text()) if receipt.is_file() else {}
        if not path.is_file() or rec.get("status")!="verified":
            audit.append(dict(date=label,status=rec.get("status","unavailable"),marks=0,priced_entries=0,
                              reason=rec.get("error","missing receipt or marks"),sha256=None))
            continue
        sha=ar.digest(path)
        assert sha==rec["marks_sha256"] and rec["raw_sha256"]==catalog[label]["lfs"]["oid"]
        sources[str(path.relative_to(ROOT))]=sha
        f=pd.read_parquet(path)
        f=f[(f.minute>=ar.START)&(f.minute<ar.MAY)]
        matched=priced=0
        for coin,g in f.groupby("coin"):
            assert not g.minute.duplicated().any()
            j=ar.COINS.index(coin)
            time=g.minute.to_numpy()
            db=book.bars[coin].outcome[(time-book.start)//MIN]
            use=np.isclose(g[list("ohlcv")].to_numpy(),db,
                           rtol=np.array([0.,0.,0.,0.,1e-8]),atol=np.array([1e-10]*4+[1e-8])).all(1)
            use&=((g.n==g.ids)&(g.invalid==0)&(g.n>0)).to_numpy()
            i=ar.ix(time[use])
            for dest,src in (("p0","o"),("t0","t0"),("p2","p2"),("t2","t2")):
                m[dest][i,j]=g[src].to_numpy(dtype=float,na_value=np.nan)[use]
            m["known"][i,j]=1.
            matched+=int(use.sum())
            priced+=int(np.isfinite(m["p2"][i,j]).sum())
        audit.append(dict(date=label,status="verified",marks=matched,priced_entries=priced,
                          reason=None,sha256=sha))
    pd.DataFrame(audit).to_csv(EVID/"earlier-print-days.csv",index=False)
    print("Reconciled earlier minute entries:",int(np.isfinite(m["p2"][:may]).sum()),flush=True)
    return m,sources


def settlement_series(book,coin,first,last):
    """Known historical rate and timestamp, with a candle proxy for the settlement price."""
    hours=np.arange(first,last+HOUR,HOUR,dtype="int64")
    events=np.zeros(len(hours),dtype="int64")
    amount=np.full(len(hours),np.nan)
    known=np.zeros(len(hours),dtype=bool)
    for i,origin in enumerate(hours):
        row=book.funding.get((coin,origin))
        if row is None:
            continue
        tm,rate=row
        events[i]=tm
        known[i]=True
        for lag in range(1,11):
            bar=book.ohlcv(coin,origin-lag*MIN)
            if bar is not None and bar[4]>0:
                amount[i]=rate*bar[3]
                break
    return events,amount,known


def financing(book,coin,start,end):
    eligible=np.isfinite(start)&np.isfinite(end)
    out=np.full(np.broadcast_shapes(start.shape,end.shape),np.nan)
    if not eligible.any():
        return out
    a,b=np.broadcast_arrays(start,end)
    a=a[eligible].astype("int64");b=b[eligible].astype("int64")
    assert (b>=a).all() and (b-a< HOUR).all()
    first=a.min()//HOUR*HOUR
    last=b.max()//HOUR*HOUR+HOUR
    events,amount,known=settlement_series(book,coin,first,last)
    value=np.zeros(len(a))
    for j in (0,1):
        k=(a-first)//HOUR+j
        window=first+k*HOUR
        held=(a<window+MIN-1)&(b>window)
        paid=held&known[k]&(a<events[k])&(events[k]<b)
        value+=np.where(paid,amount[k],0.)
        value[held&~known[k]]=np.nan
    out[eligible]=value
    rng=np.random.default_rng(501)
    idx=rng.choice(len(a),min(192,len(a)),replace=False)
    hour=np.flatnonzero(a//HOUR!=b//HOUR)
    if len(hour):idx=np.r_[idx,rng.choice(hour,min(192,len(hour)),replace=False)]
    expected=[book.funding_factor(coin,a[i],b[i])[0] for i in idx]
    np.testing.assert_allclose(value[idx],expected,atol=1e-10,equal_nan=True)
    return out


def dense(mode):
    setup_dirs()
    full=mode!="available"
    begin=ar.START if full else ar.MAY
    stamp=json.loads((RANGE_EVID/"sources.json").read_text())
    for n in ("width","outcome"):
        assert ar.digest(RANGE/(n+".npy"))==stamp["derived"][n]
    old_source=json.loads((ROOT/"reports/dsp-three-percent/full-history/scaled/evidence/sources.json").read_text())["inputs"]
    for n in ("x","eligible","active","recent"):
        p=ar.OUT/(n+".npy")
        assert ar.digest(p)==old_source[str(p.relative_to(ROOT))]
    book=prepare(begin,CUTOFF-MIN)
    if full:
        mark,sources=endpoints(book)
    else:
        file=PRIOR/"native-marks.npz"
        with np.load(file) as raw:
            mark={k:raw[k][:ar.ix(CUTOFF)-ar.ix(ar.MAY)] for k in MARKS}
        sources=hashes([file])
    clock=np.arange(begin,CUTOFF,MIN,dtype="int64")
    ii=ar.ix(clock)
    old=np.load(RANGE/"width.npy",mmap_mode="r")
    width=np.asarray(old[ii[0]:ii[-1]+1])
    active=ar.read("active")[ii[0]:ii[-1]+1]
    mask=active[...,None]&np.isfinite(width)
    offsets=np.asarray(HORIZONS)
    split=np.where(clock<JUL,JUL,CUTOFF)
    mature=clock[:,None]+(offsets+1)*MIN<=split[:,None]
    # The refit uses all pre-test rows once they mature before July 16.
    final_mature=clock[:,None]+(offsets+1)*MIN<=CUTOFF
    t=np.minimum(np.arange(len(clock))[:,None]+offsets,len(clock)-1)
    end=np.where(final_mature[:,None,:],mark["t0"][t].transpose(0,2,1),np.nan)
    exit=np.where(final_mature[:,None,:],mark["p0"][t].transpose(0,2,1),np.nan)
    entry=mark["p2"]; start=mark["t2"]
    if mode=="proxy":
        # Older available only at minute boundaries. No assumption of intraminute execution.
        n=ar.ix(ar.MAY)-ii[0]
        for c,coin in enumerate(ar.COINS):
            pos=(clock[:n]-book.start)//MIN
            data=book.bars[coin].outcome
            e=data[pos+1]
            proxy_entry=np.where(e[:,4]>0,e[:,0],np.nan)
            for h,H in enumerate(HORIZONS):
                q=data[pos+H]
                terminal=np.where(q[:,4]>0,q[:,0],np.nan)
                exit[:n,c,h]=terminal
                end[:n,c,h]=np.where(np.isfinite(terminal),clock[:n]+H*MIN,np.nan)
            entry[:n,c]=proxy_entry
            start[:n,c]=np.where(np.isfinite(proxy_entry),clock[:n]+MIN,np.nan)
    fund=np.full(exit.shape,np.nan)
    for j,coin in enumerate(ar.COINS):
        fund[:,j]=financing(book,coin,start[:,j,None],end[:,j])
    y=payoff(entry[...,None],exit,fund)[0].astype("float32")
    y[~(mask&final_mature[:,None,:])]=np.nan
    tc=np.load(RANGE/"outcome.npy",mmap_mode="r")[ii[0]:ii[-1]+1]
    valid=((tc>0)|(tc==-offsets))&mask
    move=np.where(valid&final_mature[:,None,:],tc>=3,-1).astype("int8")
    side=np.full(tc.shape,-1,dtype="int8")
    for coin in range(len(ar.COINS)):
        c,hi,lo=bars(coin)
        for j,h in enumerate(HORIZONS):
            a=np.flatnonzero((move[:,coin,j]==1)&(ii>0))
            pos=ii[a]+tc[a,coin,j]-1
            anchor=c[ii[a]-1]
            up=hi[pos]>=anchor*(1+width[a,coin,j])
            dn=lo[pos]<=anchor*(1-width[a,coin,j])
            pure=up^dn
            side[a[pure],coin,j]=up[pure]
    cancelled=np.isfinite(mark["known"])&~np.isfinite(entry)
    yfile=OUT/(mode+"-dense.npz")
    np.savez(yfile,t=clock,idx=ii,width=width,mask=mask,target=y,move=move,side=side,mature=mature,final_mature=final_mature)
    rows=[]
    for section,lo,hi in (("pre-May",begin,ar.MAY),("May-June",ar.MAY,JUL),("July development",JUL,CUTOFF),
                           ("through June fit",begin,JUL),("all pre-test refit",begin,CUTOFF)):
        segment=(clock>=lo)&(clock<hi)
        rule=final_mature if section=="all pre-test refit" else mature
        ok=mask[segment]&rule[segment,None,:]
        priced=np.isfinite(y[segment,...,0])&ok
        for j,H in enumerate(HORIZONS):
            rows.append(dict(mode=mode,period=section,horizon=H,scheduled=int(segment.sum()),
                 usable_clocks=int(priced[:,:,j].any(1).sum()),eligible=int(ok[:,:,j].sum()),
                 priced=int(priced[:,:,j].sum()),cancellations=int((ok[:,:,j]&cancelled[segment]).sum())))
        rows.append(dict(mode=mode,period=section,horizon="all",scheduled=int(segment.sum()),
                usable_clocks=int(priced.any((1,2)).sum()),eligible=int(ok.sum()),priced=int(priced.sum()),
                cancellations=int((ok&cancelled[segment,...,None]).sum())))
    pd.DataFrame(rows).to_csv(EVID/(mode+"-coverage.csv"),index=False)
    ar.savej(EVID/(mode+"-panel.json"),dict(protocol=ar.digest(HERE/"PROTOCOL.md"),
             archive=sources,inputs=old_source,feature_versions=stamp["derived"],funding_vector_audit="passed",
             outputs=hashes([yfile]),study_mode=mode,first=int(begin),end=int(CUTOFF)))
    print(pd.DataFrame(rows).query("horizon=='all'").to_string(index=False),flush=True)


if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode",choices=("full","available","proxy"),default="full")
    dense(cli.parse_args().mode)
