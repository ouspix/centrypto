"""Record the exact inputs and verify a restorable copy of the historical runtime."""
import hashlib
import json
from pathlib import Path
import tarfile

from audit_common import HERE,OUT,RT,ZIP,PREV,PARITY,sha

ROOT=HERE.parents[1]
ARCHIVE=Path("/mnt/g/Backup/Centrypto-DSP-native-audit-20261204")


def entry(path):
    return {"sha256":sha(path),"bytes":path.stat().st_size}


def write(path,data):
    path.write_text(json.dumps(data,indent=2,sort_keys=True)+"\n")


def inputs():
    files=[
        RT/"continuation-20261202/execution/minutes.parquet",
        RT/"november-gap/boundary/dataset/bars.parquet",
        RT/"november-gap/minute-checks.parquet",
        RT/"offline-20261202/economics/minute-corrections.parquet",
        PARITY/"five-intrabar-predictions.parquet",PARITY/"labels.npz",
        PARITY/"venue-opportunities.parquet",PARITY/"venue-core-matched/venue-opportunities.parquet",
        RT/"program-closeout/candles.parquet",PREV/"har-rv-opportunities.parquet",
        ZIP/"path-risk/outcomes.npz",ZIP/"vol.npy",ZIP/"tabular.npy",
        RT/"five-minute-14/indices.npz",RT/"five-minute-14/splits.json",
        RT/"binance-parity/extra-sources.json",OUT/"chronos/weights/model.safetensors",OUT/"chronos/weights/config.json",
        OUT/"chronos/provider.json",
    ]
    files.extend((RT/"november-gap/raw").glob("5m-*.json"))
    files.extend([RT/"november-gap/raw"/(basename+".parquet") for basename in ("vps-minutes","recorder-minutes")])
    files.extend((ZIP/"panel").glob("*.npy"))
    files.append(ZIP/"panel/panel.json")
    files.extend((PREV/"ladder").glob("*.parquet"))
    files.extend([PREV/(x+".npy") for x in ("targets","ready","values","ages","observed")])
    for arm in ("current","stack-filtered-gru","recent-volatility"):
        files.extend((ZIP/"predictions"/arm/stage).with_suffix(".npz") for stage in ("tune","confirmation","reserve"))
    content={str(f.relative_to(ROOT)):entry(f) for f in files}
    write(HERE/"INPUTS.json",{"reference":"8c5dc1b9fc2779e2c88f09b47760b8f1a7874742","inputs":content,
         "upstream_binance_donors":"reports/dsp-binance-parity/evidence/donor-files.csv"})
    return len(content)


def archive():
    if not ARCHIVE.parent.is_dir():
        raise FileNotFoundError(ARCHIVE.parent)
    ARCHIVE.mkdir(exist_ok=True)
    name=ARCHIVE/"runtime.tar"
    tmp=name.with_suffix(".tar.partial")
    files={p for p in OUT.rglob("*") if p.is_file() and "site" not in p.relative_to(OUT).parts and p.suffix!=".partial"}
    members={}
    with tarfile.open(tmp,"w") as tar:
        for path in sorted(files):
            key=str(path.relative_to(ROOT))
            members[key]=entry(path)
            tar.add(path,arcname=key)
    with tarfile.open(tmp,"r") as tar:
        assert set(tar.getnames())==set(members)
        for t in tar:
            with tar.extractfile(t) as f:
                checksum=hashlib.file_digest(f,"sha256").hexdigest()
            assert members[t.name]=={"bytes":t.size,"sha256":checksum}
    tmp.replace(name)
    receipt={"archive":str(name),"archive_sha256":sha(name),"bytes":name.stat().st_size,"members":members}
    write(HERE/"ARTIFACTS.json",receipt)
    write(ARCHIVE/"ARTIFACTS.json",receipt)
    return len(members)


if __name__=="__main__":
    print("Registered input files",inputs(),flush=True)
    print("Verified readback of runtime files",archive(),flush=True)
