"""Verify additional offline recovery sources, tolerating a damaged legacy SQLite backup."""
from datetime import datetime, timezone
import sqlite3
from pathlib import Path

import duckdb

from capture import CASES,HERE,OUT,R,RAW,ROOT,MIN,now,save


def run():
    db=duckdb.connect()
    report=[]
    sources=[R/"crypto-roster-14/dataset/outcome_bars.parquet",
             R/"crypto-roster-14/staging/archive-candles.parquet",
             R/"crypto-roster-14/staging/recent-canonical.parquet",
             R/"crypto-roster-14/staging/recent-observed.parquet",
             R/"crypto-roster-14/staging/vps-outcome-additions.parquet",
             R/"crypto-roster-14/staging/public-candles.parquet"]
    for row in CASES.itertuples():
        cases={}
        for p in sources:
            results=db.execute("select timestamp,open,high,low,close,volume from read_parquet(?) where instrument_id=? and timestamp>=? and timestamp<? order by timestamp",
                               [str(p),row.coin,row.origin,row.origin+5*MIN]).fetchall()
            cases[str(p.relative_to(ROOT))]=results
        date=datetime.fromtimestamp(row.origin/1000,timezone.utc).date()
        p=ROOT/"data/research/centrypto/free-hyperliquid-history/native_1m"/(str(date)+".parquet")
        if p.is_file():
            cases[str(p.relative_to(ROOT))]=db.execute("select epoch_ms(minute),open,high,low,close,volume from read_parquet(?) where coin=? and epoch_ms(minute)>=? and epoch_ms(minute)<? order by minute",
                                                        [str(p),row.sym,row.origin,row.origin+5*MIN]).fetchall()
        else:
            cases[str(p.relative_to(ROOT))]="date absent from normalized archive"
        report.append(dict(symbol=row.sym,origin=row.origin,local_files=cases))
    legacy=Path("/mnt/g/Backup/Centrypto-Backtest-History/history.sqlite3")
    sqlite_info=dict(path=str(legacy))
    if legacy.exists():
        with sqlite3.connect(legacy.as_uri()+"?mode=ro",uri=True) as db_old:
            db_old.execute("pragma query_only=ON")
            try:sqlite_info["schema_version"]=db_old.execute("pragma schema_version").fetchone()[0]
            except sqlite3.DatabaseError as exc:sqlite_info["read_error"]=str(exc)
            if "schema_version" in sqlite_info:
                sqlite_info["cases"]={f"{r.sym}-{r.origin}":db_old.execute(
                    "select open_at,o,h,l,c,v from best_candle where symbol=? and open_at>=? and open_at<? order by open_at",
                    (r.sym,r.origin,r.origin+5*MIN)).fetchall() for r in CASES.itertuples()}
    save(RAW/"local-search.json",dict(retrieved_ms=now(),legacy_sqlite=sqlite_info,cases=report))
    db.close()


if __name__=="__main__":
    run()
