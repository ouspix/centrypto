"""Reprice the retrained alerts on strict native prints with the registered brackets."""
import json
import sys
from importlib.util import module_from_spec, spec_from_file_location
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import numpy as np
import pandas as pd

from range_data import ar, base, WORK, EVID
sys.path.insert(0,str(base.STUDY/"paired-trades"))
import windows
from windows import print_extract

# The historical source validators also import a different module named "replay".
spec=spec_from_file_location("original_paired_trades",base.STUDY/"paired-trades"/"replay.py")
prior_replay=module_from_spec(spec)
spec.loader.exec_module(prior_replay)
paired,prints,account=prior_replay.paired,prior_replay.prints,prior_replay.account


def width_for(frame, width):
    indices=(frame.origin.to_numpy()-ar.START)//ar.MIN
    coins=pd.Categorical(frame.symbol,categories=ar.COINS).codes
    assert (coins>=0).all()
    return width[indices,coins,0].astype(float)/5


def earlier_widths(old, width):
    old=old.assign(new_sigma=width_for(old,width))
    rows=[]
    for period,g in old.groupby("period"):
        for cutoff in (.2,.3):
            part=g[g.probability.astype(float)>=cutoff]
            use=part[part.new_sigma.notna()]
            mechanical={}
            for label,sigma in (("old",use.sigma),("new",use.new_sigma)):
                for bp in (2.5,5.):
                    drag=bp/10000
                    # Long and short stop triggers are computed from separate adverse entry fills.
                    crossed=((1+drag)*(1-sigma)>=1)&((1-drag)*(1+sigma)<=1)
                    mechanical[f"{label}_flat_print_stops_both_{int(bp*10)}_tenths_bp"]=int(crossed.sum())
            rows.append(dict(period=period,cutoff_pct=round(100*cutoff),alerts=len(part),comparable=len(use),
                previous_stop_pct=100*use.sigma.median(),new_stop_pct=100*use.new_sigma.median(),
                widened=int((use.new_sigma>use.sigma).sum()),old_below_flat_round_trip=int((use.sigma<.0014).sum()),
                new_below_flat_round_trip=int((use.new_sigma<.0014).sum()),**mechanical))
    pd.DataFrame(rows).to_csv(EVID/"same-warning-widths.csv",index=False)
    stamp=int(pd.Timestamp("2026-11-17 21:29:00Z").timestamp()*1000)
    example=old[(old.symbol=="LIT")&(old.origin==stamp)].iloc[0]
    return dict(origin=stamp,coin="LIT",old_stop_pct=100*example.sigma,new_stop_pct=100*example.new_sigma)


def recover(days, old_days):
    cache=WORK/"native-minutes"
    cache.mkdir(exist_ok=True)
    print_extract.CACHE=cache
    catalog=print_extract.read_catalog()
    def day(item):
        date,keys=item
        prior=windows.CACHE/(date+".parquet")
        # A superset is safe only when the old receipt proves exactly which keys were requested.
        if date in old_days and prior.is_file():
            earlier=old_days[date][["bucket","symbol"]]
            want=pd.MultiIndex.from_frame(keys[["bucket","symbol"]])
            if want.isin(pd.MultiIndex.from_frame(earlier)).all():
                rec=json.loads(prior.with_suffix(".json").read_text())
                assert rec["keys_sha256"]==sha256(earlier.to_csv(index=False).encode()).hexdigest()
                assert rec["raw_sha256"]==catalog[date]["lfs"]["oid"] and ar.digest(prior)==rec["cache_sha256"]
                for src in (prior,prior.with_suffix(".json")):
                    dest=cache/src.name
                    if dest.is_symlink(): assert dest.resolve()==src.resolve()
                    if not dest.exists(): dest.symlink_to(src)
                return date,"verified_parent_superset"
        # Remove only links created by this routine if a new request extends their keys.
        for dest in (cache/(date+".parquet"),cache/(date+".json")):
            if dest.is_symlink():
                assert dest.resolve().parent==windows.CACHE
                dest.unlink()
        return print_extract.extract_day((date,keys,catalog.get(date)))
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=[]
        for i,(date,status) in enumerate(pool.map(day,days.items()),1):
            rows.append(dict(date=date,buckets=len(days[date]),source=status))
            if i%20==0:print("Recovered",i,"of",len(days),"archive dates",flush=True)
    pd.DataFrame(rows,columns=["date","buckets","source"]).to_csv(EVID/"trade-archive.csv",index=False)
    return cache


def run():
    prior_replay.check()
    assert ar.digest(WORK/"alerts.parquet")==json.loads((EVID/"score.json").read_text())["alerts"]
    width=np.load(WORK/"width.npy",mmap_mode="r")
    old=windows.warnings()
    example=earlier_widths(old,width)
    data=pd.read_parquet(WORK/"alerts.parquet",filters=[("horizon","=",5)]).rename(columns={"coin":"symbol"})
    alerts=data[data.probability.astype(float)>=.2].sort_values(["origin","symbol"]).copy()
    alerts["sigma"]=width_for(alerts,width)
    np.testing.assert_allclose(alerts.sigma*500,alerts.width_pct,rtol=1e-6)
    assert not alerts.duplicated(["origin","symbol"]).any()
    example["new_probability"]=float(np.load(WORK/"historical-probabilities.npy",mmap_mode="r")[
        (example["origin"]-ar.DEV)//ar.MIN,ar.COINS.index("LIT"),0,0])
    example["new_alert_at_20"]=bool(((alerts.symbol=="LIT")&(alerts.origin==example["origin"])).any())
    ar.savej(EVID/"lit.json",example)
    print("New five-minute alerts at 20%:",len(alerts),flush=True)
    days=windows.days_for(alerts)
    prints.CACHE=recover(days,windows.days_for(old))
    legs=[]; sources={}
    if days:
        book=paired.prepare(int(alerts.origin.min())-60*ar.MIN,int(alerts.origin.max())+8*ar.MIN)
        arc=prints.Archive(days,book)
        for r in alerts.itertuples(index=False):
            for slip in (2.5,5.):
                legs.extend(paired.one(arc,r,"strict",slip,tp=4*r.sigma,sl=r.sigma,hold_minutes=5))
        sources=arc.digests
    records=legs
    legs=pd.DataFrame(records) if records else pd.DataFrame(columns=["period","origin","symbol","side","slip_bp","probability","status","net"])
    for k in ("entry_id","trigger_id","exit_id"):
        if k in legs: legs[k]=pd.array([row.get(k) for row in records],dtype="Int64")
    pairs=paired.aggregate(legs) if len(legs) else pd.DataFrame(columns=["period","origin","symbol","slip_bp","status","net","gross","fees","slippage","funding","exit_pattern"])
    pairs=pairs.merge(alerts[["origin","symbol","sigma","probability"]],on=["origin","symbol"],validate="many_to_one")
    assert len(legs)==4*len(alerts) and len(pairs)==2*len(alerts)
    rows=[]
    for period in ("early","late"):
        for cutoff in (20,30):
            for slip in (2.5,5.):
                z=pairs[(pairs.period==period)&(pairs.slip_bp==slip)&(pairs.probability.astype(float)>=cutoff/100)]
                priced=z[z.status=="priced"]
                l=legs[(legs.slip_bp==slip)&(legs.period==period)].merge(priced[["origin","symbol"]],on=["origin","symbol"],validate="many_to_one")
                if len(l):
                    cash=account(l)
                else:
                    cash=dict(taken=0,blocked=0,known_subset_net=0.,known_subset_return_pct=0.)
                unknown=int(z.status.eq("unknown").sum())
                assert len(z)==len(priced)+unknown+z.status.eq("cancelled").sum()
                rows.append(dict(period=period,cutoff_pct=cutoff,slip_bp=slip,alerts=len(z),priced=len(priced),
                    no_entry=z.status.eq("cancelled").sum(),unknown=unknown,positive=(priced.net>0).sum(),
                    both_stopped=priced.exit_pattern.eq("sl+sl").sum(),any_target=priced.exit_pattern.str.contains("tp").sum() if len(priced) else 0,
                    median_stop_pct=z.sigma.median()*100,**{k:priced[k].sum() for k in ["gross","fees","slippage","funding"]},
                    known_net=cash["known_subset_net"],known_return_pct=cash["known_subset_return_pct"],
                    blocked=cash["blocked"],full_return_pct=cash["known_subset_return_pct"] if not unknown else np.nan))
    pd.DataFrame(rows).to_csv(EVID/"trading.csv",index=False)
    for name,frame in (("legs",legs),("pairs",pairs)):
        frame.to_parquet(WORK/(name+".parquet"),index=False)
    ar.savej(EVID/"execution.json",dict(native=sources,cutoff=int(ar.END),code=ar.digest(base.STUDY.parent/"two-sided"/"paired_bracket_replay.py"),
             outputs={k:ar.digest(WORK/(k+".parquet")) for k in ("legs","pairs")}))
    print(pd.DataFrame(rows)[["period","cutoff_pct","slip_bp","alerts","priced","unknown","known_net"]].to_string(index=False),flush=True)


if __name__=="__main__":
    run()
