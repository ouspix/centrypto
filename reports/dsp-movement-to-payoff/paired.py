"""Replay the same warnings at old and new widths, then trade after the first displacement."""
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd

from shared import ar, setup_dirs, EVID, OUT, block_interval, hashes
from economics import windows, prior_replay, paired, prints, account, width_for
from range_data import WORK as RANGE

DAY = 1440 * ar.MIN


def delayed(archive, row):
    symbol, origin = row.symbol, int(row.origin)
    boundary = ar.PIVOT if row.period == "early" else ar.END
    scan = lambda a, b, *args, **kw: paired.before_boundary(archive, symbol, a, b, boundary, *args, **kw)
    state, opening = scan(origin + 2000, origin + ar.MIN)
    out = dict(symbol=symbol, origin=origin, period=row.period, probability=row.probability)
    if state != "event":
        return out | dict(status="cancelled" if state == "none" else state+"_virtual_entry")
    start, ref, _, ix, _ = opening
    deadline = start + 5*ar.MIN
    slip = .00025
    vlong, vshort = ref*(1+slip), ref*(1-slip)
    down, up = vlong*(1-row.sigma), vshort*(1+row.sigma)
    if down >= up:
        return out | dict(status="overlapping_stops")
    state, event = scan(start, deadline, down, up, after_index=ix)
    if state != "event":
        return out | dict(status="no_trigger" if state == "none" else state+"_trigger")
    trigger, trigger_px, _, trigger_ix, side = event
    out.update(trigger_ms=trigger, trigger_px=trigger_px, side=side,
               pre_trigger_bp=1e4*side*(trigger_px/ref-1))
    low, high = ((down, vlong*(1+4*row.sigma)) if side == 1
                 else (vshort*(1-4*row.sigma), up))
    if not low < trigger_px < high:
        return out | dict(status="bracket_at_trigger")
    if trigger+2000 >= deadline:
        return out | dict(status="insufficient_time")
    state, entry = scan(trigger+2000, deadline)
    if state != "event":
        return out | dict(status="no_entry" if state == "none" else state+"_entry")
    et, ep, _, ei, _ = entry
    pending, _ = scan(trigger, et+1, low, high, after_index=trigger_ix)
    if pending != "none":
        return out | dict(status="pending_barrier" if pending == "event" else pending+"_pending")
    out.update(entry_ms=et,entry_px=ep,latency_bp=1e4*side*(ep/trigger_px-1))
    common, terminal = scan(deadline+2000, deadline+2000+ar.MIN+1)
    if common == "event":
        xt, xp, _, _, _ = terminal
        factor, _ = archive.book.funding_factor(symbol, et, xt)
        if np.isfinite(factor):
            out.update(status="priced", exit_ms=xt,exit_px=xp,post_entry_bp=1e4*side*(xp/ep-1))
            for name, sign in (("follow",side),("fade",-side)):
                profit=paired.price_ticket(ep,xp,sign,factor)
                out.update({f"{name}_{k}":profit[k]/10 for k in ("net","gross","fees","slippage","funding","net_stress")})
        else:
            out["status"]="unknown_funding"
    else:
        out["status"]=common+"_deadline_exit"
    samples=[]
    for minute in range(et//ar.MIN*ar.MIN, (deadline-1)//ar.MIN*ar.MIN+ar.MIN, ar.MIN):
        vals=archive.segment(symbol,minute)
        if vals is None or isinstance(vals,str):
            samples=[];break
        t,p,_=vals
        samples.extend(p[(t>=et)&(t<deadline)])
    if samples:
        path=1e4*side*(np.asarray(samples)/ep-1)
        out.update(favorable_bp=float(path.max()),adverse_bp=float(path.min()))
    state, hit = scan(et,deadline,low,high,after_index=ei)
    if state in ("event","none"):
        due = (int(hit[0]) if hit else deadline)+2000
        state, end = scan(due,due+ar.MIN+1)
        if state == "event":
            xt,xp,*_ = end
            fund,_ = archive.book.funding_factor(symbol,et,xt)
            if np.isfinite(fund):
                out.update(bracket_net=paired.price_ticket(ep,xp,side,fund)["net"]/10,
                           bracket_exit_ms=xt,bracket_status="priced")
    out.setdefault("bracket_status",state+"_bracket")
    return out


def main():
    setup_dirs()
    prior_replay.check()
    old_dir=windows.RUN
    evidence=windows.EVID
    stamp=json.loads((evidence/"sources.json").read_text())
    oldpath=old_dir/"pairs.parquet"
    assert ar.digest(oldpath)==stamp["outputs"]["pairs"]
    assert ar.digest(old_dir/"legs.parquet")==stamp["outputs"]["legs"]
    old=pd.read_parquet(oldpath)
    warnings=windows.warnings()
    width_path=RANGE/"width.npy"
    meta=json.loads((windows.STUDY.parent/"range-study/evidence/sources.json").read_text())
    assert ar.digest(width_path)==meta["derived"]["width"]
    warnings["old_sigma"]=warnings.sigma
    warnings["sigma"]=width_for(warnings,np.load(width_path,mmap_mode="r"))
    assert np.isfinite(warnings.sigma).all() and (warnings.sigma>warnings.old_sigma).all()
    for name in ("old_sigma","sigma"):
        slippage=.00025
        v=warnings[name]
        assert int((((1+slippage)*(1-v)>=1)&((1-slippage)*(1+v)<=1)).sum())==dict(old_sigma=922,sigma=170)[name]
    orig=old[(old["mode"]=="strict")&(old.slip_bp==2.5)]
    assert len(orig)==2041 and orig.status.value_counts().to_dict()==dict(priced=1236,unknown=802,cancelled=3)
    assert (orig.exit_pattern=="sl+sl").sum()==978 and (orig.net>0).sum()==36
    np.testing.assert_allclose(orig.net.sum(),-344.79,atol=.02)
    days=windows.days_for(warnings)
    prints.CACHE=windows.CACHE
    archive=prints.Archive(days,paired.prepare(int(warnings.origin.min())-60*ar.MIN,int(warnings.origin.max())+8*ar.MIN))
    records=[];late=[]
    for i,r in enumerate(warnings.itertuples(index=False),1):
        for mode in ("strict","archive_order"):
            archive.source_order=mode=="archive_order"
            for slip in (2.5,5.):
                records.extend(paired.one(archive,r,mode,slip,tp=4*r.sigma,sl=r.sigma,hold_minutes=5))
            if mode=="strict":
                late.append(delayed(archive,r))
        if i%400==0:print("Repriced warnings",i,"/",len(warnings),flush=True)
    legs=pd.DataFrame(records)
    for k in ("entry_id","exit_id","trigger_id"):
        legs[k]=pd.array([x.get(k) for x in records],dtype="Int64")
    new=paired.aggregate(legs).merge(warnings[["symbol","origin","probability","old_sigma","sigma"]],on=["symbol","origin"])
    keys=["mode","slip_bp","origin","symbol","period"]
    both=new.merge(old.drop(columns=["probability","sigma"]),on=keys,validate="one_to_one",suffixes=("_new","_old"))
    rows=[];cross=[];groups=[]
    for (period,mode,slip),g in both.groupby(["period","mode","slip_bp"]):
        for cut in (20,30):
            z=g[g.probability.astype(float)>=cut/100]
            row=dict(period=period,mode=mode,slip_bp=slip,cutoff_pct=cut,issued=len(z))
            for (a,b),n in z.groupby(["status_old","status_new"]).size().items():
                cross.append(row|dict(old=a,new=b,n=n))
            m=z[(z.status_new=="priced")&(z.status_old=="priced")]
            days=np.arange((ar.JUNE if period=="early" else ar.PIVOT)//DAY,((ar.PIVOT if period=="early" else ar.END)-1)//DAY+1)
            net=m.net_new-m.net_old
            daily=net.groupby(m.origin//DAY).sum().reindex(days,fill_value=0)
            lo,hi=block_interval(daily)
            for label in ("old","new"):
                p=z[z["status_"+label]=="priced"]
                row.update({f"{label}_{k}":p[k+"_"+label].sum() for k in ("net","gross","fees","slippage","funding")})
                ex=p["exit_pattern_"+label]
                row.update({f"{label}_priced":len(p),f"{label}_unknown":z["status_"+label].eq("unknown").sum(),
                            f"{label}_both_stop":ex.eq("sl+sl").sum(),f"{label}_tp":ex.str.contains("tp",na=False).sum(),
                            f"{label}_timeout":ex.str.contains("timeout",na=False).sum(),f"{label}_profitable":p["net_"+label].gt(0).sum()})
            selected=legs[(legs["mode"]==mode)&(legs.slip_bp==slip)].merge(z[z.status_new=="priced"][["origin","symbol"]],on=["origin","symbol"])
            cash=account(selected)
            row.update(new_account_net=cash["known_subset_net"],new_blocked=cash["blocked"])
            unknown=z.status_new.eq("unknown")|z.status_old.eq("unknown")
            row.update(paired=len(m),paired_gain=net.sum(),paired_gross=(m.gross_new-m.gross_old).sum(),
                       paired_cost=(m.fees_old+m.slippage_old-m.fees_new-m.slippage_new).sum(),
                       paired_gain_lo7=lo,paired_gain_hi7=hi,
                       eligible_unknown_displacement=unknown.sum(),
                       unknown_mean_to_offset=-(z.net_new.sum()-z.net_old.sum())/unknown.sum() if unknown.any() else np.nan,
                       improved=(net>0).sum(),worse=(net<0).sum(),median_diff=net.median())
            rows.append(row)
    continuations=pd.DataFrame(late)
    for period,g in continuations.groupby("period"):
        z=g[g.status=="priced"]
        row=dict(period=period,warnings=len(g),priced=len(z),follow=z.follow_net.sum(),fade=z.fade_net.sum(),
                 follow_gross=z.follow_gross.sum(),fade_gross=z.fade_gross.sum(),bracket=g.bracket_net.sum(),
                 bracket_priced=g.bracket_net.notna().sum(),
                 **{k:g[k].median() for k in ("pre_trigger_bp","latency_bp","post_entry_bp","favorable_bp","adverse_bp")})
        for col in ("follow","fade"):
            row[col+"_stress"]=z[col+"_net_stress"].sum()
        groups.append(row)
    pd.DataFrame(rows).to_csv(EVID/"paired-widths.csv",index=False)
    pd.DataFrame(cross).to_csv(EVID/"paired-status.csv",index=False)
    pd.DataFrame(groups).to_csv(EVID/"continuation.csv",index=False)
    continuations.groupby(["period","status"]).size().to_csv(EVID/"continuation-status.csv")
    for name,df in (("paired-legs",legs),("paired-comparison",both),("continuation",continuations)):
        df.to_parquet(OUT/(name+".parquet"),index=False)
    ar.savej(EVID/"paired-manifest.json",dict(inputs=hashes([oldpath,width_path]),archive=archive.digests,
             outputs=hashes([OUT/(n+".parquet") for n in ("paired-legs","paired-comparison","continuation")])))
    print(pd.DataFrame(rows).query("mode=='strict' and cutoff_pct==20")[["period","slip_bp","paired","paired_gain","old_net","new_net"]].to_string(index=False),flush=True)
    print(pd.DataFrame(groups).to_string(index=False),flush=True)


if __name__=="__main__":
    main()
