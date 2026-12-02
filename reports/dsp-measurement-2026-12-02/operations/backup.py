"""WAL-aware research-ledger backup. Each database has its own consistency point."""
import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from health import F, W, NEW, ROOT, ro, sha


def main():
    directory = NEW/"snapshots"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    directory.mkdir(parents=True,exist_ok=False)
    files=[]
    for src in (F/"ledger.sqlite3",W/"shadow.sqlite3",W/"risk-v2.sqlite3"):
        path=directory/src.name
        start=time.time_ns()//1000000
        source=ro(src)
        with sqlite3.connect(path) as dest:
            source.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
                raise RuntimeError(f"Unusable backup {path}")
        dest.close(); source.close()
        files.append(dict(source=str(src.relative_to(ROOT)),backup=str(path.relative_to(ROOT)),
                          start_ms=start,end_ms=time.time_ns()//1000000,sha256=sha(path)))
    (directory/"receipts.json").write_text(json.dumps(files,indent=2)+"\n")
    print(directory.relative_to(ROOT))


if __name__=="__main__":
    main()
