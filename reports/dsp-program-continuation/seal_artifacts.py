"""Write reproducibility receipts and a verified local copy of accepted runtime products."""
import argparse
import json
from pathlib import Path
import sys
import tarfile
import hashlib
from common import OUT,HERE,RT,ROOT,OLD,BASE,sha,dump

DEST=Path("/mnt/g/Backup/Centrypto-DSP-program-20261203")

def digests(paths):
    return {str(p.relative_to(ROOT)):dict(sha256=sha(p),bytes=p.stat().st_size) for p in sorted(set(paths))}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--dest",type=Path,default=DEST)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    args.dest.mkdir(parents=True,exist_ok=True)
    file=args.dest/"runtime.tar"
    receipt=HERE/"ARTIFACTS.json"
    if args.verify:
        m=json.loads(receipt.read_text())
        if sha(file)!=m["archive_sha256"]:
            raise ValueError("archive digest")
        print(file,m["archive_sha256"])
        return
    keep=[p for p in OUT.rglob("*") if p.is_file() and not p.name.endswith(".partial")
          and not any(q.startswith(("rejected-","before-causal-","modalities-freshness-rejected")) for q in p.parts)]
    products=digests(keep)
    new=file.with_suffix(".incomplete")
    with tarfile.open(new,"x:") as t:
        t.dereference=True
        for p in products:t.add(ROOT/p,arcname=p,recursive=False)
    members={}
    with tarfile.open(new) as t:
        for i in t:
            if not i.isfile() or i.name not in products or i.name in members:raise ValueError(i.name)
            with t.extractfile(i) as f:
                digest=hashlib.file_digest(f,"sha256").hexdigest()
            if digest!=products[i.name]["sha256"]:raise ValueError(i.name)
            members[i.name]=digest
    assert members.keys()==products.keys()
    new.replace(file)
    frozen_paths=[BASE/"direction/opportunities.parquet",BASE/"direction/predictions.parquet",
                  BASE/"economics/outcomes.parquet",BASE/"economics/minute-corrections.parquet",
                  BASE/"direction/folds.csv",RT/"full-history/research-ledger.jsonl",
                  *sorted((BASE/"direction").glob("fit-*.joblib"))]
    frozen_paths.extend(sorted((RT/"zip-extension/predictions/current").glob("*.npz")))
    frozen_paths.extend(sorted((RT/"zip-extension/predictions/stack-filtered-gru").glob("*.npz")))
    frozen_paths.extend(sorted((RT/"zip-extension/predictions/recent-volatility").glob("*.npz")))
    dump(receipt,dict(archive=str(file),archive_sha256=sha(file),archive_bytes=file.stat().st_size,
                      physical_inputs_reference_manifest=str((OLD/"data/frozen-inputs.json").relative_to(ROOT)),
                      prior_checkpoint_inputs=digests(frozen_paths),products=products))
    print(file,len(products),sha(file))

if __name__=="__main__":
    main()
