"""Inventory immutable report results. Verification is the default action."""
import argparse
import json
from pathlib import Path
from health import ROOT, NEW, sha, utc
import time

REPORT=Path(__file__).resolve().parents[1]
OUT=REPORT/"evidence/manifest.json"


def record(path):
    return {"bytes":path.stat().st_size,"sha256":sha(path)}


def files(base):
    for p in sorted(base.rglob("*")):
        if p.is_file() and not p.is_symlink() and "__pycache__" not in p.parts and not p.name.endswith(("-shm","-wal",".pyc")):
            yield p


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record",action="store_true")
    parser.add_argument("--runtime",action="store_true")
    args=parser.parse_args()
    if args.record:
        pinned_runtime=[p for p in files(NEW) if "driver-probe" not in p.parts]
        out=dict(asof_utc=utc(time.time_ns()//1000000),baseline="14e4d1af7c870079e6a66d3b4c75abc592a57088",
                 report={str(p.relative_to(REPORT)):record(p) for p in files(REPORT) if p!=OUT},
                 local_runtime={str(p.relative_to(NEW)):record(p) for p in pinned_runtime})
        with OUT.open("x") as stream:json.dump(out,stream,indent=2);stream.write("\n")
    obj=json.loads(OUT.read_text())
    for base,key in ((REPORT,"report"),(NEW,"local_runtime")):
        if key=="local_runtime" and not args.runtime:continue
        for path,expected in obj[key].items():
            if record(base/path)!=expected:raise ValueError("Artifact differs: "+str(base/path))
        print(f"{key}: {len(obj[key])} files verified")


if __name__=="__main__":main()
