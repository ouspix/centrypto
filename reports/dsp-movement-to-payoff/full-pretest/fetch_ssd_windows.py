"""Fetch late pre-test pinned archives directly onto the SSD."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess

root=Path("X:/Centrypto-archives/movement-to-payoff-full-pretest/raw")
root.mkdir(parents=True,exist_ok=True)
catalog=Path(".runtime/dsp-v3/movement-trade-clock/source-catalog.json")
revision="6b40203b4363771c26d4b1ecfda7dca92263e3d4"


def get(item):
    date=item["path"][-18:-8]
    out=root/(date+".parquet")
    if out.exists():
        return date,"present"
    tmp=root/(date+".win-download")
    url=f"https://huggingface.co/datasets/Hydromancer/hyperliquid-reservoir/resolve/{revision}/{item['path']}?download=true"
    cmd=["curl.exe","-fsSL","--http1.1","--retry","2","--retry-all-errors",
         "--connect-timeout","15","--max-time","200","-o",str(tmp)]
    if tmp.exists():
        cmd+=["-C","-"]
    work=subprocess.run([*cmd,url],capture_output=True,text=True)
    if work.returncode==33 and "-C" in cmd:
        work=subprocess.run([*cmd[:-2],url],capture_output=True,text=True)
    if work.returncode or not tmp.is_file() or tmp.stat().st_size!=item["size"]:
        return date,f"incomplete: {work.stderr[-100:]}"
    with tmp.open("rb") as f:
        sha=hashlib.file_digest(f,"sha256").hexdigest()
    if sha!=item["lfs"]["oid"]:
        tmp.replace(tmp.with_suffix(".invalid-win"))
        return date,"digest mismatch"
    if out.exists():
        return date,"already verified"
    tmp.replace(out)
    return date,"verified"


if __name__=="__main__":
    items=[x for x in json.loads(catalog.read_text()) if "2026-03-01"<=x["path"][-18:-8]<="2026-04-30"]
    with ThreadPoolExecutor(max_workers=5) as pool:
        for i,(date,state) in enumerate(pool.map(get,reversed(items)),1):
            print(i,len(items),date,state,flush=True)
