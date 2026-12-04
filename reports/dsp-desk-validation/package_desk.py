"""Fingerprint the inherited market tapes and verify the continuation archive."""
import hashlib
import json
from pathlib import Path
import tarfile

from desk_common import OUT,AUDIT,PREV,RT,ZIP,HERE,ROOT,accepted,sha

STORE=Path("/mnt/g/Backup/Centrypto-DSP-desk-validation-20261204")


def fingerprint(path):
    return {"sha256":sha(path),"bytes":path.stat().st_size}


def save(path,data):
    path.write_text(json.dumps(data,indent=2,sort_keys=True)+"\n")


def inputs():
    files=[
        RT/"continuation-20261202/execution/minutes.parquet",
        RT/"november-gap/boundary/dataset/bars.parquet",
        RT/"november-gap/minute-checks.parquet",
        RT/"offline-20261202/economics/minute-corrections.parquet",
        RT/"five-minute-14/splits.json",RT/"five-minute-14/indices.npz",
        PREV/"ladder/2026-05-endpoint15.joblib",
        ZIP/"predictions/current/tune.npz",ZIP/"path-risk/outcomes.npz",ZIP/"tabular.npy",ZIP/"vol.npy",
        ROOT/"reports/dsp-offline-2026-12-02/economics/cases.csv",
    ]
    files.extend((RT/"november-gap/raw").glob("5m-*.json"))
    files.extend([RT/"november-gap/raw"/(basename+".parquet") for basename in ("vps-minutes","recorder-minutes")])
    files.extend((RT/"offline-20261202/economics/raw").glob("sqd-*.ndjson.gz"))
    files.extend(p for p in (RT/"offline-20261202/economics/raw").glob("sqd-*.json") if len(p.stem.split("-"))==2)
    files.extend((ZIP/"panel").glob("*.npy"))
    files.append(ZIP/"panel/panel.json")
    files.extend((PREV/"ladder").glob("*.parquet"))
    files.extend(PREV/(x+".npy") for x in ("targets","ready","values","ages","observed"))
    names=("scattering-predictions.parquet","bounds-opportunities.parquet","endpoint-opportunities.parquet",
           "risk-alert-opportunities.parquet","masked-opportunities.parquet","masked-episodes.csv",
           "masked-summary.csv","ridge-diagnostic.csv")
    files.extend(accepted(k) for k in names)
    m={str(p.relative_to(ROOT)):fingerprint(p) for p in files}
    save(HERE/"INPUTS.json",{"reference":"9ebbfa8eb193b27ec0d8ebc3e431f5f5ac04af62","files":m})
    return len(m)


def archive():
    if not STORE.parent.is_dir():
        raise FileNotFoundError(STORE.parent)
    STORE.mkdir(exist_ok=True)
    file=STORE/"runtime.tar"
    tmp=file.with_suffix(".tar.partial")
    m={}
    with tarfile.open(tmp,"w") as tar:
        for path in sorted(OUT.rglob("*")):
            if path.is_file() and path.suffix!=".partial":
                key=str(path.relative_to(ROOT))
                m[key]=fingerprint(path)
                tar.add(path,arcname=key)
    with tarfile.open(tmp,"r") as tar:
        assert set(tar.getnames())==set(m)
        for item in tar:
            with tar.extractfile(item) as f:
                checksum=hashlib.file_digest(f,"sha256").hexdigest()
            assert m[item.name]=={"bytes":item.size,"sha256":checksum}
    tmp.replace(file)
    record={"archive":str(file),"archive_sha256":sha(file),"archive_bytes":file.stat().st_size,"members":m}
    save(HERE/"ARTIFACTS.json",record)
    save(STORE/"ARTIFACTS.json",record)
    return len(m)


if __name__=="__main__":
    print("Registered input files",inputs(),flush=True)
    print("Verified runtime readback files",archive(),flush=True)
