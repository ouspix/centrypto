"""Verify every member in a second copy of the historical study."""
import json
from pathlib import Path
import tarfile
import hashlib

from inputs import HERE, OUT, ROOT, digest


def main():
    directory = Path("/mnt/g/Backup/Centrypto-DSP-warning-issuance-20261206")
    directory.mkdir(exist_ok=True,parents=True)
    file=directory/"runtime.tar.gz"
    members={}
    for p in sorted(OUT.rglob("*")):
        if not p.is_file() or p.suffix in (".partial",".temporary") or "mpl" in p.parts:
            continue
        if p.name in ("outer-x.npy","tune-x.npy") or "preview" in p.name:
            continue
        members[str(p.relative_to(ROOT))] = dict(bytes=p.stat().st_size,sha256=digest(p))
    if not file.exists():
        temp = directory/"runtime-in-progress.tar.gz"
        with tarfile.open(temp,"x:gz",compresslevel=2) as t:
            for name in members:
                t.add(ROOT/name,arcname=name)
        temp.rename(file)
    verified=set()
    with tarfile.open(file,"r|gz") as t:
        for entry in t:
            assert entry.name not in verified and entry.size==members[entry.name]["bytes"]
            assert hashlib.file_digest(t.extractfile(entry),"sha256").hexdigest()==members[entry.name]["sha256"]
            verified.add(entry.name)
    assert verified==set(members)
    checksum=digest(file)
    (directory/"SHA256SUMS").write_text(f"{checksum}  {file.name}\n")
    (HERE/"ARTIFACTS.json").write_text(json.dumps(dict(archive_wsl=str(file),
        archive_windows="G:/Backup/Centrypto-DSP-warning-issuance-20261206/"+file.name,
        archive_bytes=file.stat().st_size,archive_sha256=checksum,members=members),indent=2)+"\n")
    print(f"Verified {len(verified):,} files and {file.stat().st_size:,} archive bytes. SHA256 {checksum}")


if __name__=="__main__":
    main()
