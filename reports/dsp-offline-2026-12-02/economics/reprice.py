"""Revalue only stored historical submissions by applying field-level endpoint evidence."""
import json
import sys

import numpy as np
import pandas as pd

from capture import CASES,HERE,OUT,REPORT,R,digest,now,save

sys.path.insert(0,str(REPORT))
from economic_audit import write_reports
from sources import ARMS,history


def patch_rows(rows,evidence):
    corrected=rows.copy()
    keys=evidence.set_index(["origin","coin"])
    idx=pd.MultiIndex.from_frame(rows[["origin","coin"]])
    for field in ("entry","mark1","mark2","mark3","exit"):
        before=rows[field].to_numpy(dtype=float)
        patch=keys[field].reindex(idx).to_numpy(dtype=float)
        known=np.isfinite(before)&np.isfinite(patch)
        np.testing.assert_array_equal(before[known],patch[known])
        corrected[field]=np.where(np.isfinite(before),before,patch)
    return corrected


def run():
    evidence=pd.read_parquet(OUT/"outcomes.parquet")
    assert not evidence.duplicated(["origin","coin"]).any()
    assert set(zip(CASES.origin,CASES.coin))==set(zip(evidence.origin,evidence.coin))
    frozen=pd.read_csv(REPORT/"risk-comparison.csv").query("scope=='historical'")
    per_leg=[]
    def historical():
        for version,stage,rows,cal,ids in history():
            revised=patch_rows(rows,evidence)
            for entry in revised.merge(evidence[["origin","coin"]],on=["origin","coin"]).to_dict("records"):
                for arm in ARMS:
                    px=entry["entry"];end=entry["exit"];notional=entry[arm]
                    gross=entry["side"]*notional*(end-px)/px if notional else 0.
                    turnover=notional*(1.+end/px) if notional else 0.
                    per_leg.append(dict(version=version,period=stage,arm=arm,coin=entry["coin"],
                               origin=entry["origin"],side=entry["side"],notional=notional,entry=px,exit=end,
                               gross=gross,fees=turnover*.00045,slip=turnover*.00025,net=gross-turnover*.0007))
            yield version,stage,revised,cal,ids
    write_reports([("historical_offline_adjudicated",historical())],HERE,OUT)
    scored=pd.read_csv(HERE/"risk-comparison.csv")
    comparison=["net_usd","scored_positions","entry_exposure","turnover","unknown_entries","unknown_exits",
           "complete_cash_drawdown","complete_mtm_exact_drawdown","missing_position_marks",
           "complete_calendar_downside_rms","identified_portfolio_cash_drawdown","days_unidentified"]
    keys=["version","period","arm","normalization"]
    summary=frozen[keys+comparison].merge(scored[keys+comparison],on=keys,suffixes=("_before","_after"),validate="one_to_one")
    assert len(summary)==len(frozen)==len(scored)
    for col in comparison:
        summary[col+"_change"]=summary[col+"_after"]-summary[col+"_before"]
        mask=summary.period!="reserve"
        np.testing.assert_allclose(summary.loc[mask,col+"_before"],summary.loc[mask,col+"_after"],equal_nan=True)
    summary.to_csv(HERE/"before-after.csv",index=False)
    legs=pd.DataFrame(per_leg)
    legs.to_csv(HERE/"case-arms.csv",index=False)
    for (version,arm),changed in legs.groupby(["version","arm"]):
        baseline=summary[(summary.version==version)&(summary.arm==arm)&(summary.period=="reserve")
                         & (summary.normalization.isin(["frozen","descriptive_fixed_half"]))]
        assert len(baseline)==1
        np.testing.assert_allclose(baseline.iloc[0].net_usd_change,changed.net.sum(),atol=1e-8)
    days=pd.read_csv(HERE/"candidate-calendar.csv")
    prior=pd.read_csv(REPORT/"candidate-calendar.csv").query("scope=='historical'")
    key=["day","version","period"]
    fields=["scored","unknown_entry","unknown_exit","portfolio_identified","complete_cash_flow","complete_cash_close",
            "known_cash_components_close","portfolio_cash_close","portfolio_mtm_close"]
    joined=prior[key+fields].merge(days[key+fields],on=key,suffixes=("_before","_after"),validate="one_to_one")
    joined["newly_identified_portfolio"]=~joined.portfolio_identified_before & joined.portfolio_identified_after
    joined["newly_resolved_local_cash"]=(joined.unknown_entry_before+joined.unknown_exit_before>0)&(joined.unknown_entry_after+joined.unknown_exit_after==0)
    joined.to_csv(HERE/"date-identification.csv",index=False)
    artifacts=[OUT/"minute-corrections.parquet",OUT/"outcomes.parquet",OUT/"event-curves.parquet",OUT/"calendar.csv.gz",
               *sorted(HERE.glob("*.csv"))]
    audit=dict(generated_at_ms=now(),baseline_tape_sha256=digest(R/"continuation-20261202/execution/minutes.parquet"),
               scope="post-event valuation of fixed historical submissions",inputs_from_measured_audit=digest(REPORT/"inputs.json"),
               fields=["entry","mark1","mark2","mark3","exit"],cases=len(evidence),
               aggregate_by_arm_rows=len(scored),date_comparison_rows=len(joined),
               portfolio_dates_newly_identified=joined[joined.newly_identified_portfolio].day.unique().tolist(),
               local_dates_newly_resolved=joined[joined.newly_resolved_local_cash].day.unique().tolist(),
               artifacts={str(p.relative_to(HERE.parents[2])):digest(p) for p in artifacts},
               captured_inputs={p.name:digest(p) for p in sorted((OUT/"raw").glob("*")) if p.suffix not in (".temporary",) and "-page-" not in p.name})
    save(HERE/"manifest.json",audit)
    print(summary.query("version=='v2' and period=='reserve' and normalization=='frozen'")[["arm","net_usd_before","net_usd_after","unknown_entries_after","unknown_exits_after","days_unidentified_after"]].to_string(index=False))


if __name__=="__main__":
    run()
