"""Recover earlier immutable Hyperliquid days without altering the prior archive."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
OUT=ROOT/".runtime/dsp-v3/movement-to-payoff-full-pretest"
spec=importlib.util.spec_from_file_location("pinned_trade_archive",ROOT/"reports/dsp-joint-net-return/archive.py")
archive=importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)
archive.OUT=OUT/"earlier-archive"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers",type=int,default=5)
    p.add_argument("--through",default="2026-04-30")
    args=p.parse_args()
    for folder in ("raw","marks"):
        (archive.OUT/folder).mkdir(parents=True,exist_ok=True)
    items=[x for x in json.loads(archive.CAT.read_text()) if "2025-11-18"<=x["path"][-18:-8]<=args.through]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for i,(day,state) in enumerate(pool.map(archive.get,items),1):
            print(i,len(items),day,state,flush=True)


if __name__=="__main__":
    main()
