"""Replay the two nested warning cutoffs using latency-aware native print fills."""
import argparse
import json
import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd

from windows import EVID, RUN, CACHE, STUDY, ar, warnings, days_for
import paired_bracket_replay as paired
import prints

sys.path.insert(0,str(STUDY.parents[1]/"two-sided"))
from audit import account
from check import Fixture, run as parent_checks


def check():
    parent_checks()
    alert = SimpleNamespace(symbol="TEST",origin=0,period="early",probability=.3,sigma=.001)
    def replay(ticks, sigma=alert.sigma):
        return paired.one(Fixture(ticks),alert,"strict",2.5,tp=4*sigma,sl=sigma,hold_minutes=5)
    ticks = [(2000,100.),(3500,100.16),(4100,100.44),(5500,100.12),(6200,100.40),
             (5*ar.MIN+4200,100.)]
    long,short = replay(ticks)
    assert (long["reason"],short["reason"])==("tp","sl")
    assert (long["trigger_ms"],short["trigger_ms"])==(4100,3500)
    assert (long["exit_ms"],short["exit_ms"])==(6200,5500)
    for r in (long,short):
        q=100/r["entry_fill"]
        np.testing.assert_allclose(r["net"],r["side"]*q*(r["exit_fill"]-r["entry_fill"])
                                   - .00045*q*(r["exit_fill"]+r["entry_fill"])+r["funding"])
    slower = replay(ticks,sigma=.005)
    assert all(r["reason"]=="timeout" and r["trigger_ms"]==5*ar.MIN+2000 for r in slower)
    print("Verified dynamic widths, timeout, latency and independent cost accounting.",flush=True)


def run(follow):
    check()
    alerts = warnings()
    days = days_for(alerts)
    prints.CACHE = CACHE
    book = paired.prepare(int(alerts.origin.min())-60*ar.MIN,int(alerts.origin.max())+8*ar.MIN)
    arc = prints.Archive(days,book,wait_for_extract=follow)
    records=[]
    for i,r in enumerate(alerts.itertuples(index=False),1):
        for mode in ("strict","archive_order"):
            arc.source_order = mode=="archive_order"
            for slip in (2.5,5.):
                legs = paired.one(arc,r,mode,slip,tp=4*r.sigma,sl=r.sigma,hold_minutes=5)
                records.extend(dict(row,sigma=r.sigma) for row in legs)
        if i%400==0: print("Replayed",i,"/",len(alerts),flush=True)
    legs = pd.DataFrame(records)
    for key in ("entry_id","trigger_id","exit_id"):
        legs[key] = pd.array([r.get(key) for r in records],dtype="Int64")
    pairs = paired.aggregate(legs).merge(alerts[["origin","symbol","sigma","probability"]],
                                          on=["origin","symbol"],validate="many_to_one")
    keys = ["slip_bp","origin","symbol"]
    net = pairs.pivot(index=keys,columns="mode",values="net")
    known=net.strict.notna()
    np.testing.assert_allclose(net.strict[known],net.archive_order[known],atol=1e-10)
    assert len(legs)==len(alerts)*8 and len(pairs)==len(alerts)*4
    score, statuses = [], []
    for (mode,slip,period),group in pairs.groupby(["mode","slip_bp","period"]):
        for cutoff in (20,30):
            use = group[group.probability.astype(float)>=cutoff/100]
            take = legs[(legs["mode"]==mode)&(legs.slip_bp==slip)&(legs.period==period)&
                        (legs.probability.astype(float)>=cutoff/100)]
            same = take.merge(use.loc[use.status=="priced",["origin","symbol"]],on=["origin","symbol"],
                              validate="many_to_one")
            row = paired.summarize(use)
            cash = account(same)
            assert row["alerts"]==row["fully_priced"]+row["no_entry"]+row["unknown"]
            if not cash["blocked"]:
                np.testing.assert_allclose(cash["known_subset_net"],row["net"],atol=1e-7)
            score.append(dict(period=period,cutoff_pct=cutoff,mode=mode,slip_bp=slip,
                              median_sigma_pct=100*use.sigma.median(),**row,**cash))
            for reason,n in take.groupby("status").size().items():
                statuses.append(dict(period=period,cutoff_pct=cutoff,mode=mode,slip_bp=slip,leg_status=reason,n=n))
    df=pd.DataFrame(score)
    df.to_csv(EVID/"scorecard.csv",index=False)
    pd.DataFrame(statuses).to_csv(EVID/"leg-status.csv",index=False)
    for key,table in (("legs",legs),("pairs",pairs)):
        table.to_parquet(RUN/(key+".parquet"),index=False)
    ar.savej(EVID/"sources.json",dict(protocol=ar.digest(STUDY/"PROTOCOL.md"),
            selection=ar.digest(STUDY/"windows.py"),replay=ar.digest(STUDY/"replay.py"),
            shared_replay=ar.digest(STUDY.parents[1]/"two-sided/paired_bracket_replay.py"),
            warning_ledger=ar.digest(RUN.parent/"alerts.parquet"),width=ar.digest(RUN.parent/"width.npy"),
            outputs={k:ar.digest(RUN/(k+".parquet")) for k in ("pairs","legs")},native_sources=arc.digests))
    print(df[["mode","period","cutoff_pct","slip_bp","alerts","fully_priced","unknown","net",
              "known_subset_return_pct","blocked"]].to_string(index=False),flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--follow",action="store_true",help="Wait for a parallel verified extraction.")
    cli.add_argument("--check-only",action="store_true")
    args=cli.parse_args()
    if args.check_only:
        check()
    else:
        run(args.follow)
