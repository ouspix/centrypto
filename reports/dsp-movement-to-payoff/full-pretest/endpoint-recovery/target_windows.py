"""Identify the frozen unresolved execution endpoints, including originally blocked orders."""
from pathlib import Path
import hashlib
import json
import pandas as pd

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent
ROOT = STUDY.parents[2]
RT = ROOT / ".runtime/dsp-v3"
PREVIOUS = RT / "movement-to-payoff-full-pretest"
OUT = PREVIOUS / "endpoint-recovery"
EVID = HERE / "evidence"
MIN = 60000
HOUR = 60 * MIN
CUTOFF = int(pd.Timestamp("2026-12-01T07:40Z").timestamp()*1000)
ROSTER = pd.read_csv(ROOT/"reports/dsp-movement-joint/evidence/roster.csv").permanent_id.str.rsplit(":",n=1).str[-1]

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def dump(path, params):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(params,indent=2,allow_nan=False)+"\n")
    tmp.replace(path)

def dataset():
    OUT.mkdir(exist_ok=True)
    EVID.mkdir(exist_ok=True)
    meta=json.loads((STUDY/"evidence/submission-strict.json").read_text())
    path=STUDY/"evidence/submission-strict-status.csv"
    ledger=PREVIOUS/"submission-strict-orders.parquet"
    for p in (path,ledger):
        assert sha(p)==meta["outputs"][str(p.relative_to(ROOT))]
    evidence=pd.read_csv(path)
    book=pd.read_parquet(ledger,filters=[("scenario","==","base"),("bound","==","lower"),("reservation","==","period_end")])
    keys=["model","seed","period","origin","coin","horizon"]
    evidence=evidence.merge(book[keys+["status"]].rename(columns={"status":"original_admission"}),on=keys,validate="one_to_one")
    evidence["symbol"]=evidence.coin.map(ROSTER)
    return evidence

def missing(evidence):
    jobs=[]
    for r in evidence.itertuples():
        for leg,minute in (("entry",r.origin),("exit",r.origin+r.horizon*MIN)):
            if getattr(r,leg+"_status") not in ("unique","tied","empty"):
                jobs.append((r.symbol,int(minute)))
    return sorted(set(jobs))
