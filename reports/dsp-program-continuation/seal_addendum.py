"""Verify the HAR addendum package without modifying the main accepted runtime archive."""
import json
import tarfile
import hashlib
from common import OUT,HERE,ROOT,dump,sha
from seal_artifacts import DEST,digests

def main():
    mp=HERE/"ARTIFACTS.json"
    manifest=json.loads(mp.read_text())
    out=DEST/"har-addendum.tar"
    meta=digests([p for p in OUT.glob("har*") if p.is_file()])
    if out.exists():
        if manifest.get("har_addendum",{}).get("archive_sha256")!=sha(out):
            raise ValueError("unrecognized existing supplementary package")
        print(out,sha(out))
        return
    tmp=DEST/"har-addendum.incomplete"
    with tarfile.open(tmp,"x:") as t:
        for name in meta:t.add(ROOT/name,arcname=name,recursive=False)
    members={}
    with tarfile.open(tmp) as t:
        for p in t:
            with t.extractfile(p) as f:
                members[p.name]=hashlib.file_digest(f,"sha256").hexdigest()
    if members!={p:d["sha256"] for p,d in meta.items()}:
        raise ValueError("supplementary archive contents")
    tmp.replace(out)
    manifest["har_addendum"]=dict(archive=str(out),archive_sha256=sha(out),archive_bytes=out.stat().st_size,products=meta)
    dump(mp,manifest)
    print(out,sha(out))

if __name__=="__main__":
    main()
