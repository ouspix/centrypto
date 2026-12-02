"""Report frozen v1/v2 sizing intentions from WAL-aware observer backups; stdout is the manifest path."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import pandas as pd

from economic_audit import write_reports
from sources import HERE, PIN, ROOT, RUN, STEP, prospective, read

MEASUREMENT = RUN / "measurement-20261202"
SNAPSHOTS = MEASUREMENT / "snapshots"
TABLES = ("risk-comparison.csv","reductions-by-contract.csv","candidate-calendar.csv","calendar.csv.gz",
          "event-curves.parquet","unresolved.csv")
BACKUP = HERE.parent / "operations/backup.py"
REGISTRATION = PIN / "risk-use-v2-registration.json"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source,"sha256").hexdigest()


def safe_output(path):
    target=path.resolve()
    safe=MEASUREMENT.resolve()
    if not target.is_relative_to(safe) or target==safe or target.is_relative_to(SNAPSHOTS.resolve()):
        raise ValueError(f"Choose a new report directory within {safe}, outside its snapshots")
    return target


def verify_backup(directory):
    receipts=json.loads((directory/"receipts.json").read_text())
    hashes={}
    starts=[]
    for name in ("shadow.sqlite3","risk-v2.sqlite3"):
        path=directory/name
        matches=[row for row in receipts if Path(row["backup"]).name==name]
        if len(matches)!=1:
            raise ValueError(f"Expected one backup receipt for {name}")
        row=matches[0]
        if (directory/(name+"-wal")).exists() and (directory/(name+"-wal")).stat().st_size:
            raise ValueError(f"Backup has uncheckpointed WAL data for {name}")
        if str(path.resolve())==str((ROOT/row["source"]).resolve()) or digest(path)!=row["sha256"]:
            raise ValueError(f"Snapshot identity or digest mismatch for {name}")
        hashes[name]=row["sha256"]
        starts.append(row["start_ms"])
    return hashes, min(starts)


def check_cutoff(as_of,cutoff,deadline,require_final):
    if as_of>cutoff:
        raise ValueError("As-of exceeds the earliest verified observer backup start")
    if require_final and as_of<deadline:
        raise ValueError("The fixed endpoint and settlement grace have not elapsed")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True,help="Fresh output directory under the dated measurement runtime")
    parser.add_argument("--snapshot",type=Path,help="Existing directory from operations/backup.py; default captures a new backup")
    parser.add_argument("--as-of",help="UTC ISO timestamp, default earliest observer backup start")
    parser.add_argument("--require-final",action="store_true",help="Publish only after the fixed endpoint and settlement grace")
    args=parser.parse_args()
    output=safe_output(args.output)
    plan=read(PIN/"commitment.json")
    deadline=plan["end"]+plan["settlement_grace_ms"]+STEP
    requested_time=None
    if args.as_of:
        stamp=pd.Timestamp(args.as_of)
        if stamp.tz is None:
            raise ValueError("As-of timestamp needs an explicit UTC offset")
        requested_time=int(stamp.timestamp()*1000)
    if output.exists():
        manifest=output/"manifest.json"
        if not (args.require_final and manifest.is_file()):
            raise FileExistsError(f"Choose a fresh output directory: {output}")
        existing=read(manifest)
        if (existing.get("report_version")!=1 or not existing.get("final") or existing["as_of_ms"]<deadline
                or (requested_time is not None and requested_time!=existing["as_of_ms"])
                or (args.snapshot and args.snapshot.resolve()!=Path(existing["snapshot"]).resolve())
                or existing.get("commitment_sha256")!=digest(PIN/"commitment.json")
                or existing.get("risk_v2_registration_sha256")!=digest(REGISTRATION)
                or set(existing["artifacts"])!=set(TABLES)
                or any(digest(output/n)!=existing["artifacts"][n] for n in TABLES)):
            raise ValueError("Existing report differs from the requested final or failed verification")
        print(manifest)
        return
    if args.snapshot:
        directory=args.snapshot.resolve()
    else:
        if args.require_final and int(datetime.now(timezone.utc).timestamp()*1000)<deadline:
            raise ValueError("Final requested before registered settlement deadline")
        capture=subprocess.run([sys.executable,"-B",str(BACKUP)],cwd=ROOT,text=True,
                               stdout=subprocess.PIPE,check=True)
        directory=(ROOT/capture.stdout.strip()).resolve()
    if output.is_relative_to(directory) or directory.is_relative_to(output):
        raise ValueError("The input snapshot and output directory must be disjoint")
    hashes,cutoff=verify_backup(directory)
    as_of=cutoff if requested_time is None else requested_time
    check_cutoff(as_of,cutoff,deadline,args.require_final)
    output.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(prefix=".economic-build-",dir=output.parent) as temp:
        product=Path(temp)/"economic"
        product.mkdir()
        write_reports((("prospective",prospective(directory,as_of)),),product,product)
        manifest=dict(report_version=1,final=bool(args.require_final),
            purpose="Descriptive frozen shadow sizing, complete-case versus identified portfolio totals",
            as_of_ms=as_of,as_of_utc=datetime.fromtimestamp(as_of/1000,timezone.utc).isoformat(),
            deadline_ms=deadline,study_start_ms=plan["start"],study_end_ms=plan["end"],
            snapshot=str(directory),snapshot_sha256=hashes,backup_receipts_sha256=digest(directory/"receipts.json"),
            commitment_sha256=digest(PIN/"commitment.json"),
            risk_v2_registration_sha256=digest(REGISTRATION),
            sources={n:digest(HERE/n) for n in ("curves.py","sources.py","economic_audit.py","prospective_report.py")},
            artifacts={n:digest(product/n) for n in TABLES})
        (product/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
        product.rename(output)
    print(output/"manifest.json")


if __name__=="__main__":
    main()
