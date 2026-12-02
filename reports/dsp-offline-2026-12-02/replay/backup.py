"""Package or verify historical inputs and the finished output tree on a separate local drive."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

REPORT=Path(__file__).resolve().parents[1]
ROOT=REPORT.parents[1]
R=ROOT/".runtime/dsp-v3"
RUN=R/"offline-20261202"
DEFAULT=Path("/mnt/g/Backup/Centrypto-DSP-offline-20261202")


def sha(f):
    with f.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def sources():
    files=json.loads((REPORT/"data/frozen-inputs.json").read_text())["files"]
    paths={ROOT/k:v["sha256"] for k,v in files.items()}
    for pattern in ("zip-extension/predictions/current/*.npz","zip-extension/predictions/stack-filtered-gru/*.npz",
                    "zip-extension/predictions/recent-volatility/*.npz","continuation-20261202/frozen/*",
                    "five-minute-14/indices.npz","zip-extension/vol.npy","full-history/research-ledger.jsonl",
                    "forward-60d/registration.json","measurement-20261202/economics/event-curves.parquet",
                    "measurement-20261202/economics/calendar.csv.gz"):
        for p in R.glob(pattern):
            if p.is_file(): paths.setdefault(p,sha(p))
    return paths


def products():
    return {p:sha(p) for p in RUN.rglob("*") if p.is_file() and not p.name.endswith(
        ("-shm","-wal",".temporary",".partial.parquet")) and "__pycache__" not in p.parts}


def verify(path,manifest):
    keys=set()
    with tarfile.open(path,"r:") as t:
        for member in t:
            # tarfile preserves hard links between frozen datasets. Accept only links
            # to an earlier verified in-archive member with the identical digest.
            if member.islnk() and member.linkname in keys and member.name not in keys:
                if manifest.get(member.name) != manifest[member.linkname]:
                    raise ValueError(f"hard link digest mismatch {member.name}")
                keys.add(member.name)
                continue
            if not member.isfile() or member.name not in manifest or member.name in keys:
                raise ValueError(f"unexpected archive member {member.name}")
            with t.extractfile(member) as f:
                if hashlib.file_digest(f,"sha256").hexdigest()!=manifest[member.name]:
                    raise ValueError(f"digest mismatch {member.name}")
            keys.add(member.name)
    if keys!=set(manifest):
        raise ValueError("archive missing members")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group",choices=["inputs","outputs"])
    parser.add_argument("--dest",type=Path,default=DEFAULT)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    args.dest.mkdir(parents=True,exist_ok=True)
    dest=args.dest/(args.group+".tar")
    record=REPORT/"evidence"/(args.group+"-backup.json")
    if args.verify:
        data=json.loads(record.read_text())
        verify(dest,data["files"])
        if sha(dest)!=data["tar_sha256"]: raise ValueError("archive byte digest mismatch")
    else:
        paths=sources() if args.group=="inputs" else products()
        manifest={p.relative_to(ROOT).as_posix():digest for p,digest in sorted(paths.items())}
        if dest.exists():
            verify(dest,manifest)
        else:
            tmp=dest.with_suffix(".incomplete")
            if not tmp.exists():
                with tarfile.open(tmp,"x:") as t:
                    for name in manifest:t.add(ROOT/name,arcname=name,recursive=False)
            verify(tmp,manifest)
            tmp.rename(dest)
        data=dict(file=str(dest),tar_sha256=sha(dest),bytes=dest.stat().st_size,files=manifest)
        record.write_text(json.dumps(data,indent=2)+"\n")
    print(dest,len(data["files"]),data["tar_sha256"])


if __name__=="__main__":
    main()
