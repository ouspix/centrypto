"""Verify and inventory the indispensable artifacts recovered from the local checkout."""
import json
import subprocess

import pandas as pd

from shared import ROOT, HERE, ar, OUT, EVID, setup_dirs


def main():
    setup_dirs()
    files=[
        ".runtime/dsp-v3/joint-net-return/clocks.parquet",
        ".runtime/dsp-v3/action-values/all-minutes/labels.npy",
        ".runtime/dsp-v3/per-coin-return/decisions.parquet",
        ".runtime/dsp-v3/per-coin-return/tickets.parquet",
        ".runtime/dsp-v3/net-return/oof-and-eval.parquet",
        ".runtime/dsp-v3/five-times-period-vol/alerts.parquet",
        ".runtime/dsp-v3/five-times-period-vol/paired-trades/pairs.parquet",
        ".runtime/dsp-v3/range-volatility-retrain/width.npy",
        ".runtime/dsp-v3/movement-trade-clock/source-catalog.json",
        "reports/dsp-three-percent/evidence/inputs.json",
        "reports/dsp-three-percent/full-history/run.sh",
        "reports/dsp-three-percent/full-history/evidence/scorecard.csv",
        "reports/dsp-per-coin-return/evidence/feature-provenance.json",
        "reports/dsp-joint-net-return/evidence/original-reproduction.csv",
        "reports/dsp-joint-net-return/evidence/accounts.csv",
        "reports/dsp-joint-net-return/evidence/auxiliary-fidelity.csv",
        "reports/dsp-three-percent/full-history/scaled/range-study/evidence/trading.csv",
    ]
    rows=[]
    tracked=set(subprocess.check_output(["git","ls-files","--",*files],cwd=ROOT,text=True).splitlines())
    for path in files:
        p=ROOT/path
        rows.append(dict(path=path,state="recovered" if p.exists() else "unavailable",
                         git_tracked=path in tracked,sha256=ar.digest(p) if p.is_file() else None,
                         bytes=p.stat().st_size if p.is_file() else None))
    pd.DataFrame(rows).to_csv(EVID/"inventory.csv",index=False)
    m=ROOT/"reports/dsp-per-coin-return/evidence/artifact-hashes.json"
    if m.exists():
        for path,sha in json.loads(m.read_text()).items():
            assert ar.digest(ROOT/path)==sha,path
    c=ROOT/".runtime/dsp-v3/joint-net-return/clocks.parquet"
    clocks=pd.read_parquet(c,columns=["panel","stage","origin"])
    clocks.groupby(["panel","stage"]).origin.agg(["min","max","size"]).to_csv(EVID/"legacy-clocks.csv")
    # Rescore a verified prior ticket ledger as an independent comparison, retaining existing contract/capital units.
    b=ROOT/".runtime/dsp-v3/warning-backtest/trades-tick.parquet"
    rec=json.loads((ROOT/"reports/dsp-warning-backtest/evidence/ledger-hashes.json").read_text())
    assert ar.digest(b)==rec[str(b.relative_to(ROOT))]
    f=pd.read_parquet(b)
    print("Original signed ledger fields:",",".join(f.columns),flush=True)
    print("Recovered",sum(x["state"]=="recovered" for x in rows),"of",len(rows),"recorded paths",flush=True)


if __name__=="__main__":
    main()
