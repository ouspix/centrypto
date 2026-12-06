"""Write a second copy, verify every archived member and publish its content digest."""
import hashlib
import json
from pathlib import Path
import tarfile
from plan import HERE,OUT


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def main():
    root=HERE.parents[1]
    dest=Path("/mnt/g/Backup/Centrypto-DSP-joint-clock-20261206")
    dest.mkdir(exist_ok=True,parents=True)
    name="runtime.tar.gz"
    file=dest/name
    members={str(p.relative_to(root)):dict(bytes=p.stat().st_size,sha256=digest(p))
             for p in sorted(OUT.rglob("*")) if p.is_file()}
    if not file.exists():
        temp=dest/"runtime.tmp"
        with tarfile.open(temp,"x:gz",compresslevel=2) as t:
            for n in members:
                t.add(root/n,arcname=n)
        temp.rename(file)
    verified=set()
    with tarfile.open(file,"r|gz") as t:
        for entry in t:
            assert entry.name not in verified and entry.size==members[entry.name]["bytes"]
            assert hashlib.file_digest(t.extractfile(entry),"sha256").hexdigest()==members[entry.name]["sha256"]
            verified.add(entry.name)
    assert verified==set(members)
    checksum=digest(file)
    (dest/"SHA256SUMS").write_text(f"{checksum}  {name}\n")
    (HERE/"ARTIFACTS.json").write_text(json.dumps(dict(archive_wsl=str(file),
        archive_windows="G:/Backup/Centrypto-DSP-joint-clock-20261206/"+name,
        archive_bytes=file.stat().st_size,archive_sha256=checksum,members=members),indent=2)+"\n")
    print(f"Verified {len(verified):,} files and {file.stat().st_size:,} archive bytes. SHA256 {checksum}")


if __name__=="__main__":
    main()
