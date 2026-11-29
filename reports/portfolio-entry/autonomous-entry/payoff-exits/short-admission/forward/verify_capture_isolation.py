"""Check that database contention cannot delay the mark request loop."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch

from isolated_capture import now, open_archive, retry_busy, run_marks


class CaptureIsolation(unittest.TestCase):
    def test_busy_writer_retries_past_the_old_limit(self):
        busy = sqlite3.OperationalError("database is locked")
        busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
        attempts = []
        def write():
            attempts.append(1)
            if len(attempts) <= 5:
                raise busy
        with patch("isolated_capture.time.sleep"):
            retry_busy(write)
        self.assertEqual(len(attempts), 6)

    def test_non_contention_error_is_reported_immediately(self):
        failure = sqlite3.OperationalError("database disk image is malformed")
        failure.sqlite_errorcode = sqlite3.SQLITE_CORRUPT
        def write():
            raise failure
        with patch("isolated_capture.time.sleep") as wait:
            with self.assertRaises(sqlite3.OperationalError):
                retry_busy(write)
        wait.assert_not_called()

    def test_receipts_continue_during_a_write_lock(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "capture.sqlite"
            with open_archive(db):
                pass
            receipts = []
            sampled_while_locked = Event()
            stopping = Event()
            failures = []

            def capture():
                stamp = now()
                receipts.append(stamp)
                if len(receipts) == 6:
                    sampled_while_locked.set()
                return stamp, {"request_ms": stamp, "rows": [["BTC", 100, 99]]}

            def start():
                try:
                    run_marks(db, now() + 3000, stopping, capture=capture, period=.05)
                except Exception as exc:
                    failures.append(exc)

            conn = sqlite3.connect(db)
            try:
                conn.execute("BEGIN IMMEDIATE")
                worker = Thread(target=start)
                worker.start()
                self.assertTrue(sampled_while_locked.wait(2))
                conn.rollback()
            finally:
                conn.close()
                stopping.set()
                worker.join(15)
            self.assertFalse(worker.is_alive())
            self.assertEqual(failures, [])
            conn = sqlite3.connect(db)
            try:
                saved = conn.execute(
                    "SELECT event_ms, received_ms FROM observation WHERE source='native_mark_oracle' ORDER BY event_ms"
                ).fetchall()
            finally:
                conn.close()
            self.assertEqual(saved, [(r, r) for r in receipts])


if __name__ == "__main__":
    unittest.main()
