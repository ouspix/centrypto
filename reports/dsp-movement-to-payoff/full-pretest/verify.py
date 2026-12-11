"""Reconcile chronology, prior comparison, capital arithmetic and output hashes."""
import argparse
import json

import numpy as np
import pandas as pd

from dense_panel import ar, OUT, EVID, HERE, PRIOR, PRIOR_EVID, JUL, CUTOFF, CUTS, FUNDING_VALUATION, setup_dirs, hashes


def verify_june(score, mode):
    prior=pd.read_csv(PRIOR_EVID/"economic-scorecard.csv")
    june=score[(score.fit=="June")&(score.scenario=="base")]
    for r in june.itertuples():
        policy="matched_dev" if r.policy=="development_quantile" else r.policy
        old=prior[(prior.model==f"{r.model}-{r.seed}-base")&(prior.period==r.period)&
                 (prior.policy==policy)&(prior.scenario=="base")].iloc[0]
        assert (r.orders,r.priced,r.unknown,r.blocked,r.cancelled,r.scheduled)==(
            old.orders,old.priced,old.unknown,old.blocked,old.cancelled,old.scheduled)
        np.testing.assert_allclose(r.net,old.net,atol=1e-10)
    original=pd.read_parquet(PRIOR/"portfolio.parquet",
                             filters=[("policy","==","matched_dev"),("scenario","==","base")])
    current=pd.read_parquet(OUT/(mode+"-portfolio.parquet"),
                            filters=[("fit","==","June"),("policy","==","development_quantile")])
    columns=["origin","coin","horizon","side","status","predicted_bp","net","entry_ms","exit_ms"]
    for r in june[june.policy=="development_quantile"].itertuples():
        old=original[(original.model==f"{r.model}-{r.seed}-base")&(original.period==r.period)]
        new=current[(current.model==r.model)&(current.seed==r.seed)&(current.period==r.period)]
        pd.testing.assert_frame_equal(old[columns].sort_values("origin").reset_index(drop=True),
                                      new[columns].sort_values("origin").reset_index(drop=True),
                                      check_dtype=False,check_exact=True)


def verify_strict(mode):
    strict=pd.read_csv(EVID/(mode+"-strict-accounts.csv"))
    assert strict.funding_valuation.eq(FUNDING_VALUATION).all()
    assert (strict.priced==strict.exact+strict.bounded).all()
    keys=["model","seed","period","scenario","reservation"]
    scores=strict.pivot(index=keys,columns="bound",values="net")
    assert (scores.lower<=scores.upper+1e-9).all()
    trace=pd.read_parquet(OUT/(mode+"-strict-orders.parquet"))
    if len(trace):
        bounds=trace.set_index(keys+["origin","bound"]).unstack("bound")
        for field in ("status","endpoint_status","release_ms","entry_ms","exit_ms"):
            pd.testing.assert_series_equal(bounds[field].lower,bounds[field].upper,check_names=False)
        got=bounds.status.lower.eq("priced")
        assert (bounds.net.lower[got]<=bounds.net.upper[got]+1e-9).all()
        equal=got&bounds.endpoint_status.lower.eq("unique")
        np.testing.assert_allclose(bounds.net.lower[equal],bounds.net.upper[equal])
        assert bounds.net.lower[bounds.status.lower.eq("unknown")].isna().all()
    return strict


def main(mode):
    setup_dirs()
    model=json.loads((EVID/(mode+"-training.json")).read_text())
    with np.load(OUT/(mode+"-dense.npz")) as source:
        t=source["t"]
        width=source["width"]
        mature=source["mature"]
        end=source["final_mature"]
        target=source["target"]
        mask=source["mask"]
        assert np.all(np.diff(t)==ar.MIN) and t[-1]<CUTOFF
        assert not np.isfinite(target[~(mask&end[:,None,:])]).any()
        assert (np.isfinite(width)==mask).all()
        if mode=="submission":
            receipt=json.loads((EVID/"submission-panel.json").read_text())
            assert receipt["builder"]==ar.digest(HERE/"submission.py")
            assert receipt["protocol"]==ar.digest(HERE/"REVIEW_PROTOCOL.md")
            cancel=source["cancel"][...,None]&mask&end[:,None,:]
            with np.load(OUT/"full-dense.npz") as reference:
                old=reference["target"]
                for key in ("t","idx","width","mask","move","side","mature","final_mature"):
                    np.testing.assert_array_equal(source[key],reference[key])
            assert np.isnan(old[cancel]).all() and (target[cancel]==0).all()
            np.testing.assert_array_equal(target[~cancel],old[~cancel])
            assert int(cancel.sum())==int(pd.read_csv(EVID/"submission-coverage.csv").iloc[-1].cancelled)
    for pair in model["fits"]:
        earlier=pair["select"]
        refit=pair["refit"]
        assert earlier["last_clock"]<JUL and refit["last_clock"]<CUTOFF
        assert earlier["best"]["epoch"]==refit["best"]["epoch"]
        assert len(earlier["epochs"])==4
        assert ar.digest(OUT/pair["weights"])==refit["checkpoint"]
        for stage,throttle,rows in ((earlier,mature,t<JUL),(refit,end,t<CUTOFF)):
            known=np.isfinite(target[...,0])&mask&throttle[:,None,:]&rows[:,None,None]
            assert known.any((1,2)).sum()==stage["trained_clocks"]
            assert known.sum()==stage["known_coin_horizons"]
    score=pd.read_csv(EVID/(mode+"-scorecard.csv"))
    evaluation=json.loads((EVID/(mode+"-evaluation.json")).read_text())
    if mode=="full":
        frozen=json.loads((EVID/"review-reference.json").read_text())
        assert evaluation["predictions"]==frozen["predictions"]
    assert evaluation["training_cutoff"]==CUTOFF==CUTS[3]
    assert evaluation["evaluation_cutoff"]==ar.END==CUTS[5]
    assert evaluation["evaluation_periods"]==[[CUTS[3],CUTS[4]],[CUTS[4],CUTS[5]]]
    assert evaluation["funding_valuation"]==FUNDING_VALUATION and score.funding_valuation.eq(FUNDING_VALUATION).all()
    verify_june(score,mode)
    for frame in (score,verify_strict(mode)):
        assert (frame.priced+frame.unknown+frame.blocked+frame.cancelled==frame.orders).all()
        assert frame.roi_pct.isna().equals(frame.unknown>0)
        np.testing.assert_allclose(frame.net,frame.gross-frame.fees-frame.slip+frame.funding,atol=1e-8)
    receipts={}
    for f in EVID.glob(mode+"-*.json"):
        if f.name.endswith("-manifest.json"):
            continue
        data=json.loads(f.read_text())
        receipts.update(data.get("outputs",{}))
        receipts.update(data.get("predictions",{}))
    for path,sha in receipts.items():
        assert ar.digest(ar.ROOT/path)==sha,path
    files=[*HERE.glob("*.py"),*HERE.glob("*.sh"),*HERE.glob("*.md"),*HERE.glob("*.sha256")]
    files.extend([HERE.parent/"payoff_eval.py",HERE.parent/"panel.py",
                  ar.ROOT/"reports/dsp-joint-net-return/archive.py"])
    files.extend(f for f in EVID.glob(mode+"-*") if f.is_file() and not f.name.endswith("-manifest.json"))
    files.extend([EVID/"earlier-print-days.csv",EVID/"review-reference.json"])
    ar.savej(EVID/(mode+"-manifest.json"),dict(chronology="passed",same_old_test_clock_counts="passed",
             june_threshold_order_ledgers="passed",native_price_bounds="passed",cash_cost_accounting="passed",source_manifests="passed",
             files=hashes(sorted(files))|receipts))
    print("Verified dense chronology, previous test reproducibility, and full cost accounting.",flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode",choices=("full","available","proxy","submission"),default="full")
    main(cli.parse_args().mode)
