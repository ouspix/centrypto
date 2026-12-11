"""Retry partial transfers from the pinned trade archive and verify full digests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess

from recover import archive
PREVIOUS=archive.OUT


def get(item):
    date=item["path"][-18:-8]
    dest=archive.OUT/"raw"/f"{date}.parquet"
    receipt=archive.OUT/"marks"/f"{date}.json"
    expected=item["lfs"]["oid"]
    if (dest.is_file() or
        (receipt.is_file() and json.loads(receipt.read_text()).get("status")=="verified")):
        return archive.get(item)
    partial=dest.with_suffix(".download")
    previous=PREVIOUS/"raw"/partial.name
    if previous.resolve()!=partial.resolve() and previous.is_file() and not partial.exists():
        shutil.copyfile(previous,partial)
    original_size=partial.stat().st_size if partial.exists() else 0
    if original_size==item["size"] and archive.digest(partial)==expected:
        partial.replace(dest)
        return archive.get(item)
    url=f"https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir/resolve/{archive.REV}/{item['path']}?download=true"
    cmd=["curl","-fsSL","--http1.1","--retry","3","--retry-all-errors",
          "--connect-timeout","20","--max-time","240","-o",str(partial)]
    if 0<original_size<item["size"]:
        cmd+=["-C","-"]
    work=subprocess.run([*cmd,url],capture_output=True,text=True)
    if work.returncode==33 and "-C" in cmd:
        cmd=cmd[:-2]
        work=subprocess.run([*cmd,url],capture_output=True,text=True)
    if work.returncode or not partial.is_file() or partial.stat().st_size!=item["size"]:
        return date,f"incomplete: {work.stderr[-220:]}"
    if archive.digest(partial)!=expected:
        # Keep the invalid partial for inspection only. A rerun starts a clean byte sequence.
        partial.replace(dest.with_suffix(".invalid"))
        return date,"digest mismatch"
    partial.replace(dest)
    return archive.get(item)


def recovery_directories(original, fast_raw):
    marks=original/"marks"
    marks.mkdir(parents=True,exist_ok=True)
    if fast_raw is None:
        (original/"raw").mkdir(parents=True,exist_ok=True)
        return original
    raw=fast_raw.resolve()
    raw.mkdir(parents=True,exist_ok=True)
    recovery=original.parent/"archive-recovery"
    recovery.mkdir(parents=True,exist_ok=True)
    for name,target in (("marks",marks),("raw",raw)):
        link=recovery/name
        if not (link.exists() or link.is_symlink()):
            link.symlink_to(target.resolve(),target_is_directory=True)
        if link.resolve()!=target.resolve():
            raise ValueError(f"{link} does not point to {target}")
    return recovery


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers",type=int,default=3)
    p.add_argument("--from-date",default="2025-11-18")
    p.add_argument("--through",default="2026-04-30")
    p.add_argument("--fast-raw",type=Path)
    args=p.parse_args()
    archive.OUT=recovery_directories(PREVIOUS,args.fast_raw)
    items=[x for x in json.loads(archive.CAT.read_text()) if args.from_date<=x["path"][-18:-8]<=args.through]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        failures=[]
        for i,(day,state) in enumerate(pool.map(get,items),1):
            print(i,len(items),day,state,flush=True)
            if state not in ("cached","verified"):
                failures.append(day)
        if failures:
            raise SystemExit("Incomplete archive days: "+", ".join(failures))


if __name__=="__main__":
    main()
