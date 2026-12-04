"""Write compact evidence and verify a local archive member by member."""
import hashlib
import json
from pathlib import Path
import tarfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
RT=ROOT/".runtime/dsp-v3"
BASE=RT/"program-closeout"
DEST=Path("/mnt/g/Backup/Centrypto-DSP-closeout-20261204")
E=HERE/"evidence"
FILES=["sources.json","venue-coverage.csv","venue-results.csv","file-inventory.csv",
       "overlap-summary.json","partial-only-overlap-summary.json","audio-summary.json","audio-feasibility.csv",
       "atlas-results.csv","atlas-examples.csv","atlas-states.csv","atlas-transitions.csv",
       "ssl-gate.csv","ssl-gate-learning.csv","verification.json"]
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def main():
    E.mkdir(exist_ok=True)
    for f in FILES:(E/f).write_bytes((BASE/f).read_bytes())
    DEST.mkdir(parents=True,exist_ok=True)
    path=DEST/"runtime.tar"
    if path.exists():raise FileExistsError(path)
    files={p.relative_to(ROOT).as_posix():dict(sha256=digest(p),bytes=p.stat().st_size)
           for p in sorted(BASE.rglob("*")) if p.is_file()}
    tmp=DEST/"runtime.incomplete"
    with tarfile.open(tmp,"x") as t:
        for f in files:t.add(ROOT/f,arcname=f,recursive=False)
    read={}
    with tarfile.open(tmp) as t:
        for x in t:
            if x.name in read or not x.isfile():raise ValueError(x.name)
            with t.extractfile(x) as f:read[x.name]=hashlib.file_digest(f,"sha256").hexdigest()
    if read!={f:k["sha256"] for f,k in files.items()}:raise ValueError("archive content mismatch")
    tmp.replace(path)
    pins=[RT/"offline-20261202/direction/predictions.parquet",RT/"program-20261203/targets.npy",
          RT/"program-20261203/ready.npy",*sorted((RT/"program-20261203/ladder").glob("*-rv60.joblib")),
          *sorted((RT/"november-gap/raw").glob("5m-*.json"))]
    data=dict(archive=str(path),archive_sha256=digest(path),members=files,source_dependencies={
        p.relative_to(ROOT).as_posix():digest(p) for p in pins})
    (HERE/"ARTIFACTS.json").write_text(json.dumps(data,indent=2)+"\n")
    print(path,data["archive_sha256"],len(files))
if __name__=="__main__":
    main()
