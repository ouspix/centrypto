"""Reconcile frozen economic intentions. All input databases are opened read-only."""
import argparse
import hashlib
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from sources import ARCH, ARMS, HERE, OUT, PIN, ROOT, RUN, Z, history, prospective, read
from curves import calculate


def compare_archive():
    db=duckdb.connect(str(ARCH/"execution/account-v2.duckdb"),read_only=True)
    groups=["stage","scenario","model","lag","cost","nominal","shifted"]
    df=db.execute("""
        SELECT stage,scenario,model,lag,cost,nominal,shifted,count(*) scheduled,
          count_if(active) active, count_if(signal) signal_before_outcomes,
          count_if(signal AND entry_price IS NULL) missing_entry_among_signals,
          count_if(signal AND exit_price IS NULL) missing_exit_among_signals,
          count_if(reason='inactive_or_missing_origin') inactive,
          count_if(reason='no_signal') no_signal,
          count_if(reason='legacy_future_path_or_funding_exclusion') legacy_future_or_funding_screen,
          count_if(reason='legacy_post_entry_volume_cap') legacy_post_entry_volume_screen,
          count_if(reason='missing_predecision_capacity') missing_predecision_capacity,
          count_if(reason='predecision_participation_cap') predecision_capacity_screen,
          count_if(reason='scheduled_funding_boundary') scheduled_funding_screen,
          count_if(common_submit) common_submitted,
          count_if(reason IN ('scored','missing_exit_after_entry','missing_entry')) admitted_after_screens,
          count_if(reason='missing_entry') missing_entry, count_if(reason='missing_exit_after_entry') missing_exit,
          count_if(reason='scored') scored,
          sum(CASE WHEN reason='scored' THEN side*nominal*(exit_price/entry_price-1) END) gross_usd,
          sum(CASE WHEN reason='scored' THEN nominal*(1+exit_price/entry_price)*.00045 END) fees_usd,
          sum(CASE WHEN reason='scored' THEN nominal*(1+exit_price/entry_price)*(cost/2.-4.5)*.0001 END) slippage_usd,
          coalesce(sum(CASE WHEN reason='scored' THEN nominal*(side*(exit_price/entry_price-1)
            -(1+exit_price/entry_price)*cost*.00005)+funding END),0) summed_net_pnl_usd,
          sum(CASE WHEN reason='missing_exit_after_entry' THEN nominal END) unresolved_entry_notional
        FROM trade_ledger GROUP BY ALL ORDER BY ALL
    """).df()
    expected=pd.read_csv(PIN/"execution-v2.csv")
    merged=df.merge(expected,on=groups,validate="one_to_one",suffixes=("","_archive"))
    assert len(merged)==len(df)==len(expected)==124
    states=["inactive","no_signal","legacy_future_or_funding_screen","legacy_post_entry_volume_screen",
            "missing_predecision_capacity","predecision_capacity_screen","scheduled_funding_screen",
            "missing_entry","missing_exit","scored"]
    np.testing.assert_array_equal(df[states].sum(axis=1),df.scheduled)
    for col in ("scheduled","active","signal_before_outcomes","common_submitted","scored","missing_entry","missing_exit",
                "gross_usd","fees_usd","slippage_usd","summed_net_pnl_usd"):
        np.testing.assert_allclose(merged[col],merged[col+"_archive"],rtol=1e-10,atol=1e-7,equal_nan=True)
    df['funding_usd_accounted']=0.
    df.to_csv(HERE/"scenario-waterfall.csv",index=False)
    t=pd.read_csv(PIN/"reconciled-141-trades.csv")
    turn=t.quantity*(t.entry_price+t.exit_price)
    gross=t.side*t.quantity*(t.exit_price-t.entry_price)
    fees=turn*.00045
    slip=turn*.00095
    net=gross-fees-slip+t.funding
    np.testing.assert_allclose(net,t.net_pnl,rtol=0,atol=1e-10)
    original=(t.entry_notional*np.expm1(t.side*np.log(t.exit_price/t.entry_price)-.0028)).sum()
    bridge=read(PIN/"cash-bridge.json")
    np.testing.assert_allclose([gross.sum(),fees.sum(),slip.sum(),net.sum(),original],
        [bridge[k] for k in ("gross_linear_usd","fees_usd","slippage_usd","net_usd","old_exp_net_signed_log_dollars")],atol=1e-8)
    db.close()
    return dict(compared_scenarios=len(df),trades=len(t),old_signed_log=float(original),gross=float(gross.sum()),
        fees=float(fees.sum()),slippage=float(slip.sum()),funding=float(t.funding.sum()),net=float(net.sum()))


def write_reports(sources, compact, detail, archives=None):
    tallies=[];days=[];reductions=[];paths=[];unresolved=[]
    for scope,source in sources:
        for version,stage,t,calendar,ids in source:
            keys=dict(scope=scope,version=version,period=stage)
            for coin in ids:
                s=t[t.coin==coin]
                complete=s.entry.notna()&s.exit.notna()
                reductions.append(dict(**keys,coin=coin,submitted=len(s),reduced=int((s.candidate==50).sum()),
                    scored=int(complete.sum()),scored_reduced=int(((s.candidate==50)&complete).sum())))
            exposures={k:float(t.loc[t.entry.notna()&t.exit.notna(),k].sum()) for k in ARMS}
            for arm in ARMS:
                target=exposures["candidate"]
                factor=target/exposures[arm] if exposures[arm]>0 else None
                for normalization,mult in [("frozen",1.),("matched",factor)]:
                    if mult is None:
                        continue
                    s,d,p,legs=calculate(t,calendar,arm,mult)
                    combined=dict(**keys,normalization="descriptive_fixed_half" if arm=="fixed_half_reference" and
                                  normalization=="frozen" else normalization,arm=arm)
                    if scope=="historical" and normalization=="frozen" and arm!="fixed_half_reference":
                        base=archives[version][stage]["arms"][arm]
                        for col in ("net_usd","entry_exposure","turnover"):
                            np.testing.assert_allclose(s[col],base[col],atol=1e-5,rtol=1e-9)
                        np.testing.assert_allclose(s["complete_risk_budget"],base["forecast_risk_budget_usd"],atol=3e-4,rtol=1e-7)
                        np.testing.assert_allclose(s["complete_peak_simultaneous_entry_notional"],base["peak_concurrent_notional"],atol=1e-5)
                    if scope=="prospective" and not s["days_with_mature"]:
                        for key in list(s):
                            if key.endswith("_usd") or key.startswith("complete_") or key in ("turnover","entry_exposure","entered_notional_all"):
                                s[key]=np.nan
                        s["terminal_carry_status"]="future_study"
                    tallies.append({**s,**combined})
                    days.append(d.assign(**combined).reset_index(names="day"))
                    paths.append(p.assign(**combined).reset_index(names="time"))
                    if normalization=="frozen":
                        bad=legs[legs.unknown_entry|legs.unknown_exit]
                        cols=["origin","coin","side","entry","exit","mark1","mark2","mark3","notional","entry_cash","unknown_entry","unknown_exit"]
                        unresolved.append(bad[cols].assign(**combined))
    scores=pd.DataFrame(tallies)
    for (scope,version,stage),g in scores.groupby(["scope","version","period"]):
        candidate=g[(g.arm=="candidate")&(g.normalization=="frozen")].iloc[0]
        scores.loc[g.index,"turnover_minus_candidate"]=g.turnover-candidate.turnover
        scores.loc[g.index,"net_minus_candidate"]=g.net_usd-candidate.net_usd
    scores.to_csv(compact/"risk-comparison.csv",index=False)
    reduction_frame=pd.DataFrame(reductions)
    reduction_frame["fraction_reduced_before_outcomes"]=reduction_frame.reduced/reduction_frame.submitted.replace(0,np.nan)
    reduction_frame["fraction_reduced_scored"]=reduction_frame.scored_reduced/reduction_frame.scored.replace(0,np.nan)
    reduction_frame.to_csv(compact/"reductions-by-contract.csv",index=False)
    all_days=pd.concat(days,ignore_index=True)
    all_days.to_csv(detail/"calendar.csv.gz",index=False,compression={"method":"gzip","mtime":0})
    all_days.query("arm=='candidate' and normalization=='frozen'").to_csv(compact/"candidate-calendar.csv",index=False)
    pd.concat(paths,ignore_index=True).to_parquet(detail/"event-curves.parquet",index=False)
    nonempty=[frame for frame in unresolved if len(frame)]
    pd.concat(nonempty or unresolved[:1],ignore_index=True).to_csv(compact/"unresolved.csv",index=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot",type=Path,required=True)
    parser.add_argument("--as-of",required=True)
    args=parser.parse_args()
    as_of=int(pd.Timestamp(args.as_of).timestamp()*1000)
    OUT.mkdir(exist_ok=True,parents=True)
    bridge=compare_archive()
    archives={v:read(PIN/name) for v,name in (("v1","risk-policy-historical.json"),("v2","risk-v2-historical.json"))}
    write_reports((("historical",history()),("prospective",prospective(args.snapshot,as_of))),HERE,OUT,archives)
    summary= dict(bridge=bridge, as_of_utc=args.as_of,snapshot=str(args.snapshot),histories_reconciled=2,
                  versions=["v1","v2"], registration_snapshot="14e4d1af7c870079e6a66d3b4c75abc592a57088")
    (HERE/"reconciliation.json").write_text(json.dumps(summary,indent=2)+"\n")
    inputs=[ARCH/"execution/account-v2.duckdb",ARCH/"execution/minutes.parquet",ARCH/"frozen/calibration.npz",
        *[Z/"panel"/name for name in ("panel.json","active.npy","times.npy")], RUN/"five-minute-14/indices.npz",
        *[Z/"predictions"/arm/(period+".npz") for arm in ("current","recent-volatility","stack-filtered-gru")
          for period in ("discovery","confirmation","reserve")],
        *[PIN/name for name in ("reconciled-141-trades.csv","cash-bridge.json","execution-v2.csv","risk-v2-calibration.json",
               "risk-policy-historical.json","risk-v2-historical.json","commitment.json")],
        args.snapshot/"shadow.sqlite3",args.snapshot/"risk-v2.sqlite3"]
    inventory=[]
    for path in inputs:
        with path.open("rb") as stream:
            inventory.append(dict(path=str(path.resolve().relative_to(ROOT)),bytes=path.stat().st_size,
                                  sha256=hashlib.file_digest(stream,"sha256").hexdigest()))
    (HERE/"inputs.json").write_text(json.dumps(inventory,indent=2)+"\n")
    print(summary)


if __name__=="__main__":
    main()
