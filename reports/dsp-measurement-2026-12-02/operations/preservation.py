"""Check pinned evidence and package small immutable inference dependencies for local recovery."""
import argparse
import csv
import hashlib
import json
import tarfile
from pathlib import Path
from health import ROOT, OLD, F, W, NEW, read, sha

N=Path(__file__).resolve().parents[1]
PIN="14e4d1af7c870079e6a66d3b4c75abc592a57088"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--make-archive",action="store_true")
    args=parser.parse_args()
    evidence=OLD/"evidence"
    plan=read(evidence/"commitment.json"); parent=read(F/"protocol.json")
    seal=read(evidence/"addendum-manifest.json")
    archive_index=read(evidence/"artifact-index.json")
    deps=read(evidence/"dependency-bundle.json")
    ledger=ROOT/".runtime/dsp-v3/full-history/research-ledger.jsonl"
    verified={}; pack=set()
    def check(p,h):
        if not p.is_file() or sha(p)!=h:raise RuntimeError(f"Digest mismatch {p}")
        verified[str(p.relative_to(ROOT))]=h
    for f,h in seal["files"].items():check(ROOT/f,h)
    for name,row in archive_index.items():
        path=ROOT/row["path"]
        if path==ledger:
            with path.open("rb") as file:
                if hashlib.sha256(file.read(row["bytes"])).hexdigest()!=row["sha256"]:raise RuntimeError("Historical ledger prefix changed")
        else:check(path,row["sha256"])
    check(OLD/"upstream-sources.tar.gz",deps["sha256"])
    for f,h in plan["hashes"].items():
        path=ROOT/f; check(path,h);pack.add(path)
    for base,key in ((F/"software","software"),(F/"frozen","hashes")):
        for f,h in parent[key].items():
            path=base/f;check(path,h);pack.add(path)
    entries=[json.loads(line) for line in ledger.read_text().splitlines() if line.strip()]
    registrations={}
    for name in ("size","timing","risk-use","hour-pilot","risk-use-v2"):
        row=read(evidence/(name+"-registration.json"))
        if row not in entries:raise RuntimeError(name)
        registrations[name]={"trial":row["payload"]["trial_index"],"hash":row["hash"]}
    with (evidence/"envelope-validation.csv").open() as file:env=list(csv.DictReader(file))
    largest_detections={str(x):max(int(r["rejections"]) for r in env if float(r["shift_daily_sd"])==x) for x in (0,.5,1)}
    pack.update(p for p in OLD.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    pack.update([F/"protocol.json",F/"registration.json",F/"runtime.json",ledger])
    pack.update(x for x in (F/"units").glob("*") if x.is_file())
    bundle=NEW/"registered-inference-recovery.tar.gz"
    if args.make_archive:
        with tarfile.open(bundle,"x:gz") as archive:
            for path in sorted(pack):archive.add(path,arcname=path.relative_to(ROOT),recursive=False)
    with tarfile.open(bundle,"r:gz") as archive:
        members=archive.getnames()
        if set(members)!={str(p.relative_to(ROOT)) for p in pack}:raise RuntimeError("Archive inventory mismatch")
        for path in pack:
            member=archive.extractfile(str(path.relative_to(ROOT)))
            if path==ledger:
                contents=member.read()
                with ledger.open("rb") as now:
                    if contents!=now.read(len(contents)):raise RuntimeError("Ledger prefix differs from backup")
            elif hashlib.file_digest(member,"sha256").hexdigest()!=sha(path):raise RuntimeError(str(path))
    doc=dict(review_commit=PIN, sealed_report_files=len(seal["files"]),addendum_manifest_sha256=sha(evidence/"addendum-manifest.json"),
        checked_paths=verified,declared_large_artifacts=len(archive_index),archive_index_sha256=sha(evidence/"artifact-index.json"),
        pre_addendum_ledger_prefix_verified=True,registered_trials=registrations,ledger_current_sha256=sha(ledger),
        historical_max_detections_out_of_400000=largest_detections,
        recovery_archive=dict(path=str(bundle.relative_to(ROOT)),sha256=sha(bundle),bytes=bundle.stat().st_size,verified_members=len(pack)))
    if args.make_archive:(N/"evidence/preservation.json").write_text(json.dumps(doc,indent=2)+"\n")
    print(json.dumps({k:v for k,v in doc.items() if k not in ("checked_paths","registered_trials")}))


if __name__=="__main__":main()
