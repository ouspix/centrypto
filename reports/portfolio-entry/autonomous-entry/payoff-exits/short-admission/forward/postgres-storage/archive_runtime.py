"""Record the ordered-short archive in PostgreSQL and mirror its funding inputs."""

import argparse
import asyncio
from contextlib import closing, contextmanager
import json
from pathlib import Path
import signal
import sqlite3
import sys
from threading import Event

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from isolated_capture import run_marks, run_candles_and_news
from shadow_capture import Archive, DB, now, stamp
sys.path.insert(0, str(DB.parent / "postgres-client"))
import psycopg

CONNECT = dict(host="127.0.0.1", port=5544, dbname="ordered_shadow", user="shadow_recorder",
               passfile=str(DB.parent / "pgpass"), connect_timeout=5)
FIELDS = "source,symbol,event_ms,received_ms,fingerprint,payload"
INSERT = f"""INSERT INTO observation ({FIELDS}) VALUES (%s,%s,%s,%s,%s,%s)
             ON CONFLICT (source,symbol,event_ms,fingerprint) DO NOTHING"""
BATCH = 3000
SETTLEMENTS = DB.parent.parent / "capped-entry-value" / "public.sqlite3"


def connect():
    return psycopg.connect(**CONNECT, autocommit=True)


class PostgresArchive(Archive):
    def __init__(self):
        self.pending = []
        self.connection = connect()
        self.db = self  # The frozen news collector uses db.execute for one availability probe.

    def execute(self, query, params):
        return self.connection.execute(query.replace("?", "%s"), params)

    def flush(self):
        if not self.pending:
            return
        with self.connection.transaction(), self.connection.cursor() as cursor:
            cursor.executemany(INSERT, self.pending)
        self.pending.clear()

    def health(self, source, state):
        self.connection.execute("INSERT INTO health VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                                (now(), source, state))
        self.flush()


@contextmanager
def postgres_archive(_legacy_path):
    store = PostgresArchive()
    try:
        yield store
    finally:
        store.connection.close()


def import_sqlite(path, since=None):
    source = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=30)
    try:
        source.execute("PRAGMA mmap_size=1073741824")
        source.execute("PRAGMA cache_size=-32768")
        with connect() as target, target.cursor() as cursor:
            # The SQLite archive remains the durable source during bulk migration.
            cursor.execute("SET synchronous_commit=off")
            cursor.execute(f"CREATE TEMP TABLE archived_rows ON COMMIT DELETE ROWS AS SELECT {FIELDS} FROM observation WITH NO DATA")
            if since is None:
                rows = source.execute(f"SELECT {FIELDS} FROM observation")
            else:
                rows = source.execute(f"SELECT {FIELDS} FROM observation WHERE received_ms>=?", (since,))
            count = added = 0
            while batch := rows.fetchmany(15_000):
                with target.transaction():
                    with cursor.copy(f"COPY archived_rows ({FIELDS}) FROM STDIN (FORMAT BINARY)") as copy:
                        copy.set_types(["text","text","int8","int8","bytea","bytea"])
                        for row in batch:
                            copy.write_row(row)
                    cursor.execute(f"""INSERT INTO observation ({FIELDS},exported_at)
                        SELECT {FIELDS},clock_timestamp() FROM archived_rows
                        ON CONFLICT (source,symbol,event_ms,fingerprint) DO UPDATE
                        SET received_ms=excluded.received_ms
                        WHERE excluded.received_ms<observation.received_ms""")
                    added += cursor.rowcount
                count += len(batch)
                if count % 60_000 == 0:
                    print(f"Validated {count:,} source observations", flush=True)
            with target.cursor() as target_health:
                target_health.executemany("INSERT INTO health VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                                          source.execute("SELECT at,source,state FROM health"))
            print(f"Copied {added:,} of {count:,} legacy observation rows", flush=True)
    finally:
        source.close()


def mirror_settlements(source):
    """Copy the study's funding inputs from the existing shared public recorder."""
    with source.cursor() as cursor:
        last = cursor.execute("SELECT max(received_ms) FROM observation WHERE source='hl_settled_rate'").fetchone()[0]
    # Keep a small overlap for a payout committed while an earlier copy was reading.
    through = max(0, (last or 0)-600_000)
    with closing(sqlite3.connect(SETTLEMENTS.as_uri()+"?mode=rw",uri=True,timeout=15)) as public:
        public.execute("PRAGMA query_only=ON")
        rows = public.execute(f"SELECT {FIELDS} FROM observation WHERE source='hl_settled_rate' AND received_ms>=?",
                              (through,))
        while batch := rows.fetchmany(BATCH):
            with source.transaction(), source.cursor() as cursor:
                cursor.executemany(f"""INSERT INTO observation ({FIELDS},exported_at)
                    VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp())
                    ON CONFLICT (source,symbol,event_ms,fingerprint) DO NOTHING""",batch)


def mirror_until(until, stop):
    with connect() as source:
        while not stop.is_set() and now() < until:
            mirror_settlements(source)
            stop.wait(min(60., max(0., (until - now()) / 1000)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("marks","candles-and-news","import-sqlite","mirror-funding"))
    parser.add_argument("--sqlite", type=Path, default=DB)
    parser.add_argument("--since", type=stamp, help="Import receipts on or after this ISO timestamp")
    args = parser.parse_args()
    if args.stage == "import-sqlite":
        import_sqlite(args.sqlite,args.since)
        return
    until = stamp(json.loads((HERE.parent / "protocol.json").read_text())["collect_until"])
    stop = Event()
    if args.stage in ("marks","mirror-funding"):
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
    if args.stage == "marks":
        run_marks(args.sqlite, until, stop, archive=postgres_archive)
    elif args.stage == "candles-and-news":
        asyncio.run(run_candles_and_news(args.sqlite, until, archive=postgres_archive))
    else:
        mirror_until(until, stop)


if __name__ == "__main__":
    main()
