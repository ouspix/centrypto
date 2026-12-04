"""Verify the kickoff archive without copying or scoring live market records."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tarfile
from datetime import datetime,timezone

from rules import HERE,CFG
from shadow import BASE,verify_seal

ROOT=HERE.parents[1]
BACKUP=Path("/mnt/g/Backup/Centrypto-conditional-intelligence-20261204")


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def stamp(ms):
    return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat()


def startup():
    db=BASE/"shadow.sqlite3"
    code=verify_seal()
    with sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True) as c:
        c.execute("PRAGMA query_only=ON")
        assert c.execute("SELECT value FROM metadata WHERE key='seal_sha256'").fetchone()[0]==code
        records=[dict(utc=stamp(t),state=s,detail=json.loads(d))
                 for t,s,d in c.execute("SELECT time_ms,state,detail FROM health ORDER BY time_ms")]
        zero={name:c.execute("SELECT count(*) FROM "+name).fetchone()[0] for name in ("bucket","quotes","slots")}
    assert records[-1]["state"]=="subscriptions_verified"
    assert records[-1]["detail"]["count"]==3*len(CFG["roster"])
    assert not any(zero.values())
    dst=HERE/"evidence/shadow-readiness.json"
    dst.write_text(json.dumps(dict(seal_sha256=code,phases=records,prewindow_market_rows=zero),indent=2)+"\n")
    return dst


def main():
    startup()
    if not BACKUP.parent.exists():
        raise FileNotFoundError(BACKUP.parent)
    BACKUP.mkdir(exist_ok=True)
    dest=BACKUP/"historical-and-registration.tar"
    tmp=dest.with_suffix(".tar.partial")
    blobs=[*BASE.glob("historical-*.parquet"),*BASE.glob("transition-*.parquet"),
           *HERE.glob("*.py"),*HERE.glob("*.md"),*HERE.glob("*.json"),*HERE.glob("*.seal"),
           *HERE.glob("*.service"),*(HERE/"evidence").glob("*")]
    blobs=[p for p in blobs if p.name!="HISTORICAL_ARTIFACTS.json"]
    members={}
    with tarfile.open(tmp,"w") as a:
        for p in sorted(blobs):
            k=str(p.relative_to(ROOT))
            members[k]=dict(bytes=p.stat().st_size,sha256=sha(p))
            a.add(p,arcname=k)
    with tarfile.open(tmp,"r") as a:
        assert set(a.getnames())==set(members)
        for t in a:
            with a.extractfile(t) as o:
                exp=hashlib.file_digest(o,"sha256").hexdigest()
            assert members[t.name]==dict(bytes=t.size,sha256=exp)
    tmp.replace(dest)
    source=ROOT/".runtime/dsp-v3"
    required=[source/"dsp-native-audit/endpoint-opportunities.parquet",
              source/"continuation-20261202/execution/minutes.parquet",
              source/"november-gap/boundary/dataset/bars.parquet",
              source/"offline-20261202/economics/minute-corrections.parquet"]
    required.extend(source/"program-20261203"/(k+".npy") for k in ("values","observed","ages"))
    required.extend((source/"zip-extension/panel").glob("*.npy"))
    manifest=dict(archive=str(dest),sha256=sha(dest),bytes=dest.stat().st_size,members=members,
                  inherited={str(p.relative_to(ROOT)):dict(bytes=p.stat().st_size,sha256=sha(p)) for p in required})
    for target in (HERE/"HISTORICAL_ARTIFACTS.json",BACKUP/"HISTORICAL_ARTIFACTS.json"):
        target.write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n")
    print(f"Verified readback of {len(members)} archived kickoff files.")


if __name__=="__main__":
    main()
