"""Sealed, one-shot prospective scoring after the last scheduled outcome."""
import argparse
import csv
from collections import defaultdict
from datetime import datetime,timezone
import json
import math
from pathlib import Path
import sqlite3

import numpy as np

from rules import CFG,COINS,DAY,SLOT,HOLD,DELAYS,LAG,epoch,proxy_net,path_outcome
from shadow import BASE,now,verify_seal

TESTS=("leadership","flow")
ARMS=("cash","always","simple","multiscale")
START,END=epoch("start_utc"),epoch("end_utc")


def dump(path,rows):
    if not rows:
        path.write_text("")
        return
    with path.open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def statistical(days, sums, counts, block):
    calendar=np.arange(START//DAY,END//DAY)
    lookup={d:i for i,d in enumerate(calendar)}
    gain=np.zeros(len(calendar))
    n=np.zeros(len(calendar))
    for d,s,c in zip(days,sums,counts):
        gain[lookup[d]]=s
        n[lookup[d]]=c
    center=gain.sum()/n.sum()
    rng=np.random.default_rng(CFG["resample_seed"]+block)
    samples=rng.integers(len(n),size=(CFG["resample_draws"],(len(n)+block-1)//block))
    grouped=((samples[:,:,None]+np.arange(block))%len(n)).reshape(len(samples),-1)[:,:len(n)]
    m=n[grouped].sum(axis=1)
    draw=gain[grouped].sum(axis=1)[m>0]/m[m>0]
    lower,upper=np.quantile(draw,[.025,.975])
    # Center at the no-increment null and report one-sided conditional bootstrap uncertainty.
    p=(1+np.count_nonzero(draw-center>=center))/(len(draw)+1)
    return dict(block=block,estimate=center,low=float(lower),high=float(upper),p_one_sided=float(p))


def holm(probs):
    out={}
    p0=0.
    for i,(name,p) in enumerate(sorted(probs.items(),key=lambda z:z[1])):
        p0=max(p0,min(1.,(len(probs)-i)*p))
        out[name]=p0
    return out


def valid_quote(q,due):
    if q is None:
        return None
    age=CFG["quote_max_age_seconds"]*1000
    return q if 0<=due-q["event"]<=age and q["received"]<=due else None


def collect_rows(slots,quotes):
    rows=[]
    previous={}
    for t,p in slots:
        for hypo,z in p.get("choices",{}).items():
            c=z["asset"]
            f=p["features"][c]
            context=f["context"]
            earlier=previous.get(c)
            earlier_oi=earlier.get("open_interest_native",0) if earlier else 0
            current_oi=context.get("open_interest_native",0) if context else 0
            oi_change=math.log(current_oi/earlier_oi) if current_oi>0 and earlier_oi>0 and t+LAG-earlier["received"]<=2*SLOT else None
            funding=context["indicative_funding"] if context else None
            assert p["clock"]==t+LAG and p["dispatch"]>=p["clock"]
            assert not z["multiscale"] or z["simple"]
            for delay in DELAYS:
                first=t+LAG+delay
                finish=first+HOLD
                assert first//3600000==finish//3600000
                tape=[valid_quote(quotes.get((due,c)),due) for due in range(first,finish+1,60000)]
                mids=[(q["bid"]+q["ask"])/2 if q is not None else None for q in tape]
                out=path_outcome(z["side"],mids)
                nets=[proxy_net(z["side"],tape[0],tape[-1],slip) for slip in CFG["extra_slippage_bps_per_leg"]]
                if out is None:
                    out=dict(regime=None,aligned_return_bps=None,path_activity_bps=None,efficiency=None)
                rows.append(dict(hypothesis=hypo,origin=t,day=t//DAY,asset=c,side=z["side"],
                      delay_seconds=delay//1000,always=True,simple=z["simple"],multiscale=z["multiscale"],
                      net_base=nets[0],net_stress=nets[1],aligned_drift=f["state"]["drift"]*z["side"]>0,
                      thin=f["liquidity"]["depth"]<CFG["depth_thin_usdc"],
                      indicative_funding=funding,oi_change_log=oi_change,**out))
        for c,x in p.get("features",{}).items():
            # Missing snapshots leave the last seen value with its own receipt.
            if x["context"] is not None:
                previous[c]=x["context"]
    return rows


def mechanism(rows):
    groups=defaultdict(list)
    for r in rows:
        if r["delay_seconds"]!=CFG["entry_seconds"][0]:
            continue
        band="multiscale" if r["multiscale"] else ("simple_only" if r["simple"] else "quiet_or_unconfirmed")
        groups[(r["hypothesis"],"energy",band)].append(r)
        direction="aligned" if r["aligned_drift"] else "opposed_or_flat"
        depth="thin" if r["thin"] else "thick"
        groups[(r["hypothesis"],"energy_by_directional_persistence",band+"/"+direction)].append(r)
        groups[(r["hypothesis"],"energy_by_quote_depth",band+"/"+depth)].append(r)
        if r["indicative_funding"] is not None:
            v=r["indicative_funding"]*r["side"]
            funding="crowded" if v>=.0001 else "other"
            groups[(r["hypothesis"],"energy_by_indicative_funding",band+"/"+funding)].append(r)
        if r["oi_change_log"] is not None:
            v=r["oi_change_log"]
            oi="falling" if v<=-.01 else "other"
            groups[(r["hypothesis"],"energy_by_measured_OI_change",band+"/"+oi)].append(r)
    outputs=[]
    for (name,dimension,band),g in groups.items():
        keep=[x for x in g if x["regime"] is not None]
        k=len(keep)
        priced=[x["net_base"] for x in g if x["net_base"] is not None]
        outcomes={label:sum(x["regime"]==label for x in keep) for label in ("aligned_expansion","opposed_expansion","chop","other")}
        outputs.append(dict(hypothesis=name,dimension=dimension,band=band,signal_slots=len(g),distinct_days=len({x["day"] for x in g}),
                            native_paths=k,missing_paths=len(g)-k,priced=len(priced),
                            mean_net_bps=float(np.mean(priced)) if priced else None,**outcomes))
    return outputs


def evaluate(rows,coverage):
    arms=[]
    pair=[]
    quality={}
    for hypo in TESTS:
        for latency in CFG["entry_seconds"]:
            cohort=[r for r in rows if r["hypothesis"]==hypo and r["delay_seconds"]==latency]
            if not cohort:
                pair.append(dict(hypothesis=hypo,delay_seconds=latency,cost="base",block=7,estimate=None,low=None,high=None,
                                 p_one_sided=1.,signals=0,priced_disagreements=0,missing_disagreements=0,stress_lower=None))
                quality[(hypo,latency)]=False
                continue
            for key in ("net_base","net_stress"):
                cost=key[4:]
                for arm in ARMS:
                    issued=[r for r in cohort if r.get(arm,False)]
                    known=[r[key] for r in issued if r[key] is not None]
                    arms.append(dict(hypothesis=hypo,delay_seconds=latency,cost=cost,arm=arm,common_slots=len(cohort),
                                     issued=len(issued),priced=len(known),unknown=len(issued)-len(known),
                                     priced_net_bps=sum(known),priced_net_usdc=sum(known)*CFG["fixed_notional_usdc"]/1e4,
                                     priced_wins=sum(v>0 for v in known),priced_net_bps_per_action=np.mean(known) if known else None))
                bins=defaultdict(lambda:[0.,0])
                nmiss=0
                ndiff=0
                for r in cohort:
                    d=int(r["multiscale"])-int(r["simple"])
                    if d:
                        ndiff+=1
                    if d and r[key] is None:
                        nmiss+=1
                        continue
                    a=bins[r["day"]]
                    a[0]+=0. if d==0 else d*r[key]
                    a[1]+=1
                days=list(bins)
                if not days:
                    pair.append(dict(hypothesis=hypo,delay_seconds=latency,cost=cost,block=7,estimate=None,low=None,high=None,
                      p_one_sided=1.,signals=len(cohort),priced_disagreements=0,missing_disagreements=nmiss,stress_lower=None))
                    quality[(hypo,latency)]=False
                    continue
                sums,counts=list(zip(*bins.values()))
                stress=(sum(sums)-nmiss*CFG["pessimistic_missing_delta_bps"])/len(cohort)
                for k in CFG["block_days"]:
                    z=statistical(days,sums,counts,k)
                    pair.append(dict(hypothesis=hypo,delay_seconds=latency,cost=cost,**z,signals=len(cohort),
                                     priced_disagreements=ndiff-nmiss,missing_disagreements=nmiss,stress_lower=stress))
                if key=="net_base":
                    quality[(hypo,latency)]=(coverage>=CFG["min_capture_fraction"] and len(days)>=CFG["min_opportunity_days"] and
                      ndiff-nmiss>=CFG["min_disagreements"] and (ndiff-nmiss)/max(1,ndiff)>=CFG["min_disagreement_priced_fraction"])
    primary=CFG["entry_seconds"][0]
    baselines={r["hypothesis"]:r for r in pair if r["delay_seconds"]==primary and r["cost"]=="base" and r["block"]==7}
    adj=holm({k:v["p_one_sided"] for k,v in baselines.items()})
    decisions=[]
    for name in TESTS:
        r=baselines[name]
        qualified=quality.get((name,primary),False)
        stressed=[z for z in pair if z["hypothesis"]==name and z["cost"]=="stress" and z["block"]==7]
        stress_positive=len(stressed)==len(DELAYS) and all(z["stress_lower"] is not None and z["stress_lower"]>0 for z in stressed)
        main=r["estimate"] is not None and r["estimate"]>=CFG["minimum_gain_bps_per_signal"] and r["low"]>0
        # The incremental screen is distinct from the absolute net value requirement.
        strong=[x for x in arms if x["hypothesis"]==name and x["arm"]=="multiscale" and x["cost"]=="stress"]
        absolute=len(strong)==len(DELAYS) and all(x["priced_net_bps"]>x["unknown"]*CFG["pessimistic_missing_delta_bps"] for x in strong)
        decisions.append(dict(hypothesis=name,qualified=qualified,holm_p=adj[name],absolute_stress_positive=absolute,
            disposition=("advance_to_independent_confirmation" if qualified and main and stress_positive and absolute and adj[name]<=CFG["alpha_familywise"]
                         else "unresolved_coverage" if not qualified else
                         "close_tested_policy" if r["high"] is not None and r["high"]<CFG["minimum_gain_bps_per_signal"]
                         else "unresolved_effect")))
    return arms,pair,decisions


def load(db):
    with sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True) as conn:
        conn.execute("PRAGMA query_only=ON")
        code=conn.execute("SELECT value FROM metadata WHERE key='seal_sha256'").fetchone()
        if code is None or code[0]!=verify_seal():
            raise ValueError("Archived predictions do not match the registered study")
        if not conn.execute("SELECT 1 FROM health WHERE state='end_reached'").fetchone():
            raise SystemExit("Recording has not closed. A gap at shutdown needs an explicit terminal capture receipt.")
        slots=[(t,json.loads(body)) for t,body in conn.execute(
            "SELECT origin,body FROM slots WHERE origin>=? AND origin<? ORDER BY origin",(START,END))]
        quotes={(t,c):json.loads(body) for t,c,body in conn.execute("SELECT due,coin,body FROM quotes WHERE due>=? AND due<?",(START,END))}
    return slots,quotes


def main():
    args=argparse.ArgumentParser()
    args.add_argument("--db",type=Path,default=BASE/"shadow.sqlite3")
    args.add_argument("--out",type=Path,default=BASE/"final-evaluation")
    options=args.parse_args()
    if now()<END:
        raise SystemExit("Prospective evaluation remains sealed until "+CFG["end_utc"])
    slots,quotes=load(options.db)
    rows=collect_rows(slots,quotes)
    total=(END-START)//SLOT
    captured=sum(p.get("status")=="captured" and any(v["eligible"] for v in p["features"].values()) for _,p in slots)
    coverage=captured/total
    arms,pairs,decision=evaluate(rows,coverage)
    options.out.mkdir(parents=True,exist_ok=False)
    dump(options.out/"common-signal-opportunities.csv",rows)
    dump(options.out/"mechanisms.csv",mechanism(rows))
    dump(options.out/"policy-values.csv",arms)
    dump(options.out/"paired-estimates.csv",pairs)
    dump(options.out/"decisions.csv",decision)
    (options.out/"summary.json").write_text(json.dumps(dict(scheduled=total,captured_valid=captured,
                                          captured_coverage=coverage,archive_rows=len(slots),completed_on_utc=datetime.now(timezone.utc).isoformat()),indent=2)+"\n")


if __name__=="__main__":
    main()
