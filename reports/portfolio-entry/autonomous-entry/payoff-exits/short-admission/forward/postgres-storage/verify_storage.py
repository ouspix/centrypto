"""Compare all pre-cutover rows and a recent live export between storage engines."""

import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct
import time

from archive_runtime import DB, FIELDS, connect, stamp


def fingerprint(rows):
    digest = sha256()
    counts = Counter()
    for row in rows:
        counts[row[0]] += 1
        for value in row:
            raw = str(value).encode() if isinstance(value, (str,int)) else bytes(value)
            digest.update(struct.pack(">I",len(raw)))
            digest.update(raw)
    return dict(sha256=digest.hexdigest(), sources=dict(counts), rows=sum(counts.values()))


def verify(cutover):
    with closing(sqlite3.connect(DB.as_uri()+"?mode=ro",uri=True,timeout=15)) as sq, connect() as pg:
        sq.execute("PRAGMA mmap_size=1073741824")
        sq.execute("PRAGMA cache_size=-32768")
        old = fingerprint(sq.execute(f"""SELECT {FIELDS} FROM observation WHERE received_ms<?
                          ORDER BY source,symbol,event_ms,fingerprint""", (cutover,)))
        with pg.transaction(), pg.cursor(name="verify_history") as cursor:
            cursor.itersize = 15_000
            cursor.execute(f"""SELECT {FIELDS} FROM observation WHERE received_ms<%s AND source<>'hl_settled_rate'
                ORDER BY source COLLATE "C",symbol COLLATE "C",event_ms,fingerprint""",(cutover,))
            new = fingerprint(cursor)
        assert new == old, {"pg":new,"sqlite":old}
        probe = {}
        for source in ("native_mark_oracle","candle_asof","candle_observed","gal_success"):
            row = pg.execute(f"""SELECT {FIELDS} FROM observation WHERE source=%s
                    AND received_ms>=%s AND exported_at IS NOT NULL
                    ORDER BY received_ms DESC LIMIT 1""",(source,cutover)).fetchone()
            if row is not None:
                projected = sq.execute(f"""SELECT {FIELDS} FROM observation
                    WHERE source=? AND symbol=? AND event_ms=? AND fingerprint=?""",
                    (row[0],row[1],row[2],row[4])).fetchone()
                assert row==projected,source
                probe[source] = row[3]
        return dict(historical=new, projected_live_latest_receipt_ms=probe,
                    mirrored_settlements=pg.execute("SELECT count(*) FROM observation WHERE source='hl_settled_rate'").fetchone()[0],
                    pending_export=pg.execute("SELECT count(*) FROM observation WHERE exported_at IS NULL").fetchone()[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutover",type=stamp,required=True)
    parser.add_argument("--out",type=Path)
    args = parser.parse_args()
    report = verify(args.cutover)
    report["verified_at_ms"] = int(time.time()*1000)
    if args.out is not None:
        args.out.write_text(json.dumps(report,indent=2)+chr(10))
    print(json.dumps(report,indent=2),flush=True)


if __name__=="__main__":
    main()
