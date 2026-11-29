"""Separate mark receipt from the candle/news event loop and SQLite commits."""

import argparse
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
from queue import Empty, Full, Queue
import signal
import sqlite3
from threading import Event, Thread
import time

from shadow_capture import Archive, DB, HERE, capture_context, candles, news, now, stamp

MARK_SOURCE = "native_mark_oracle"
SAMPLE_SECONDS = 10
QUEUE_SIZE = 60


class TimedArchive(Archive):
    def flush(self):
        if not self.pending and not self.db.in_transaction:
            return
        queued = len(self.pending)
        start = time.monotonic()
        super().flush()
        elapsed = time.monotonic() - start
        if elapsed >= 1:
            print(f"SQLite flush took {elapsed:.2f}s for {queued} records", flush=True)


@contextmanager
def open_archive(db):
    store = TimedArchive(db)
    try:
        yield store
    finally:
        store.db.close()


def retry_busy(write):
    """Keep buffered observations intact while a different process holds SQLite's writer."""
    deadline = time.monotonic() + 300
    attempts = 0
    while True:
        try:
            write()
            return
        except sqlite3.OperationalError as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            if code is None or (code & 0xff) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            if time.monotonic() >= deadline:
                raise
            attempts += 1
            if attempts == 1 or attempts % 6 == 0:
                print(f"Mark archive busy, preserving queue and retrying ({attempts})", flush=True)
            time.sleep(.25)


def persist_marks(db, pending, finished, failed, archive=open_archive):
    try:
        with archive(db) as store:
            retry_busy(lambda: store.health(MARK_SOURCE, "isolated acquisition enabled"))
            while not (finished.is_set() and pending.empty()):
                try:
                    batch = [pending.get(timeout=.25)]
                except Empty:
                    continue
                while len(batch) < QUEUE_SIZE:
                    try:
                        batch.append(pending.get_nowait())
                    except Empty:
                        break
                for received, payload in batch:
                    store.put(MARK_SOURCE, "mainnet", received, received, payload)
                retry_busy(store.flush)
    except Exception as exc:
        failed.append(exc)


def run_marks(db, stop, stopped, *, capture=capture_context, period=SAMPLE_SECONDS, archive=open_archive):
    """Poll on monotonic deadlines and pass genuine receipts to the journal writer."""
    pending = Queue(maxsize=QUEUE_SIZE)
    finished = Event()
    failed = []
    writer = Thread(target=persist_marks, args=(db, pending, finished, failed, archive))
    writer.start()
    tick = time.monotonic()
    try:
        while not stopped.is_set() and now() < stop:
            if failed:
                raise RuntimeError("Mark archive writer failed") from failed[0]
            late = time.monotonic() - tick
            if late >= 2:
                print(f"Late mark poll by {late:.2f}s", flush=True)
            try:
                receipt, payload = capture()
            except (OSError, ValueError, KeyError) as exc:
                print(f"Mark request failed: {type(exc).__name__}: {exc}", flush=True)
            else:
                elapsed = receipt - payload["request_ms"]
                if elapsed > 5000:
                    print(f"Mark request took {elapsed}ms and will be excluded by the frozen evaluator", flush=True)
                try:
                    pending.put_nowait((receipt, payload))
                except Full as exc:
                    raise RuntimeError("Mark archive fell the bounded sample queue behind") from exc
            tick += period
            current = time.monotonic()
            if tick <= current:
                missed = 1 + int((current - tick) // period)
                print(f"Mark polling skipped {missed} elapsed deadline(s)", flush=True)
                tick += missed * period
            stopped.wait(min(max(0., tick - current), max(0., (stop - now()) / 1000)))
    finally:
        finished.set()
        writer.join()
    if failed:
        raise RuntimeError("Mark archive writer failed") from failed[0]


async def run_candles_and_news(db, stop, *, archive=open_archive):
    with archive(db) as store:
        tasks = [asyncio.create_task(source(store, stop)) for source in (news, candles)]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            store.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("feed", choices=("marks", "candles-and-news"))
    parser.add_argument("--db", type=Path, default=DB)
    parser.add_argument("--seconds", type=int)
    args = parser.parse_args()
    stop = stamp(json.loads((HERE/"protocol.json").read_text())["collect_until"])
    if args.seconds is not None:
        stop = min(stop, now() + 1000 * args.seconds)
    if args.feed == "marks":
        stopping = Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stopping.set())
        run_marks(args.db, stop, stopping)
    else:
        asyncio.run(run_candles_and_news(args.db, stop))


if __name__ == "__main__":
    main()
