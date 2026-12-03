"""Verify published counts, independent loss identities and fixed accounting; emit compact evidence."""
import json
import numpy as np
import pandas as pd
import pyarrow.parquet as pp
from common import OUT,HERE,OLD,RT,DAY,sha,months,dump,attempt
from data import TARGETS,GROUPS

REPORT=HERE/"evidence"
REPORT.mkdir(exist_ok=True)
Q={name:(.1,.5,.9) if name.startswith(("signed","endpoint")) else (.5,.8,.95) for name in TARGETS}

def market():
    checked=0
    opportunity=pd.read_parquet(OUT/"market-opportunities.parquet",columns=["target","origin","coin","value","outcome"])
    if opportunity.duplicated(["target","origin","coin"]).any():
        raise ValueError("duplicate market opportunity")
    assert len(opportunity)==862848*len(TARGETS)
    for mode in ("ladder","modalities","representation"):
        for tag,l,b,c in months():
            leaf=OUT/mode/(tag+".parquet")
            p=pd.read_parquet(leaf)
            keys=["target","arm","origin","asset"] if mode!="representation" else ["arm","seed","origin","asset"]
            assert not p.duplicated(keys).any()
            assert p.origin.min()==b and p.origin.max()==c-5*60_000
            size=(c-b)//(5*60_000)*14
            for key,trial in p.groupby(keys[:-2]):
                assert len(trial)==size
                valid=trial.loss.notna()
                if mode=="ladder":
                    levels=np.array(Q[key[0]])
                    pr=trial.loc[valid,["q0","q1","q2"]].to_numpy()
                    y=trial.loc[valid,"y"].to_numpy()
                    elig=trial.feature_eligible
                else:
                    levels=np.array([.8])
                    pr=trial.loc[valid,["q80" if mode=="representation" else "q0"]].to_numpy()
                    y=trial.loc[valid,"y"].to_numpy()
                    elig=trial.eligible if mode=="representation" else trial.feature_eligible
                np.testing.assert_array_equal(valid.to_numpy(),trial.outcome_known.to_numpy())
                assert (~valid|elig).all()
                assert np.isfinite(pr).all()
                residual=y[:,None]-pr
                loss=np.where(residual>=0,residual*levels,-residual*(1-levels)).mean(axis=1)
                np.testing.assert_allclose(loss,trial.loss.to_numpy()[valid],atol=5e-5,rtol=3e-7)
                checked+=len(loss)
    tr=pd.read_parquet(OUT/"transport-opportunities.parquet")
    assert len(tr)==862848 and not tr.duplicated(["origin","asset"]).any()
    assert (tr.held_group==tr.asset%2).all()
    for arm in ("vol","zero","adapted","supervised"):
        q=tr.loc[tr.known,[arm+str(i) for i in range(3)]].to_numpy()
        d=tr.loc[tr.known,"y"].to_numpy()[:,None]-q
        loss=np.where(d>=0,d*np.array(Q["rv60"]),-d*(1-np.array(Q["rv60"]))).mean(axis=1)
        np.testing.assert_allclose(loss,tr.loc[tr.known,"loss_"+arm],rtol=3e-7,atol=1e-5)
        checked+=int(tr.known.sum())
    return dict(scheduled_unique_market_opportunities=len(opportunity),independently_recomputed_scored_losses=checked)

def economics():
    f=pd.read_parquet(OUT/"risk-use-execution.parquet")
    ledger=pd.read_csv(OUT/"risk-use-scenarios.csv")
    v=pd.read_parquet(OUT/"risk-use-curves.parquet")
    for (s,a),g in f.groupby(["scenario","arm"]):
        q=g[g.scored]
        quantity=q.notional/q.entry
        gross=q.side*quantity*(q.exit-q.entry)
        notionals=quantity*(q.exit+q.entry)
        cost=.0014 if s=="cost_28bp" else .0007
        net=gross-cost*notionals
        np.testing.assert_allclose(q.net,net,rtol=0,atol=1e-12)
        expected=ledger[(ledger.scenario==s)&(ledger.arm==a)].iloc[0]
        np.testing.assert_allclose(net.sum(),expected.net,rtol=0,atol=1e-10)
        state=v[(v.scenario==s)&(v.arm==a)]
        assert state.loc[state.unresolved_to_date>0,"portfolio_cash"].isna().all()
        assert g.loc[~g.scored,"net"].isna().all()
        assert (g.notional<=100).all()
        if a!="constant_matched_to_tree_diagnostic":
            assert (g.notional<=g.capacity/(2 if s=="participation_0_5pct" else 1)).all()
    return dict(cash_rows_checked=len(f),economic_scenarios=len(ledger),known_settlement_crossings=0)

def export():
    files=["target-coverage.csv","opportunity-status.csv","direction-calibrators.csv","direction-comparison.csv","direction-tipping.csv",
           "direction-blocks.csv","ladder-comparisons.csv","modalities-comparisons.csv","representation-comparisons.csv",
           "representation-fits.csv","representation-capacity.csv","incumbent-q80.csv","pool-blocks.csv","transport-blocks.csv",
           "transport-influence.csv","synthetic-rv-summary.csv","risk-use-scenarios.csv","risk-use-calibration.json",
           "economic-payoff-bounds.csv","audio-source-candidates.csv","event-feasibility.json","test.log"]
    for name in files:
        (REPORT/name).write_bytes((OUT/name).read_bytes())
    for name in ("ladder","modalities"):
        raw=pd.read_csv(OUT/(name+"-slices.csv"))
        raw.loc[raw.detail.eq("all")].to_csv(REPORT/(name+"-folds.csv"),index=False)
    for name in ("representation","transport"):
        if name=="representation":
            raw=pd.read_csv(OUT/(name+"-folds.csv"))
        else:
            raw=pd.read_csv(OUT/(name+"-slices.csv"))
        raw.to_csv(REPORT/(name+"-slices.csv"),index=False)

if __name__=="__main__":
    with attempt("INDEPENDENT_SCORE_AND_CASH_AUDIT"):
        a=market()
        a.update(economics())
        export()
        dump(REPORT/"verification.json",a)
        print(a)
