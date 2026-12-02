"""Exercise frozen two-commit issuance and the reporting overlay against temporary databases."""
from contextlib import ExitStack, closing, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import health
import backup

BASE = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(BASE / p) for p in (
    "reports/dsp-continuation-2026-12-02/src",
    ".runtime/dsp-v3/forward-60d/software/src",
    ".runtime/dsp-v3/forward-60d/software/examples",
)]
import shadow


class Fixture(unittest.TestCase):
    origin = 1_767_225_600_000
    deadline = 55_000
    coins = ("fixture:BTC", "fixture:ETH")
    feature = "fixture_age"

    def setUp(self):
        self.addCleanup(self.close_fixture)
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stack = ExitStack()
        self.stack.enter_context(patch.object(health, "F", self.root))
        cfg = self.root / "frozen/five-minute-14/config.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({"data":{"feature_registry":[{"name":self.feature,"max_age_minutes":5}]}}))
        self.s = shadow.connection(self.root/"shadow.sqlite3")
        self.s.execute("pragma wal_autocheckpoint=0")
        self.r = sqlite3.connect(self.root/"risk-v2.sqlite3")
        self.p = sqlite3.connect(self.root/"ledger.sqlite3")
        for db in (self.p,self.r):
            db.row_factory=sqlite3.Row
            db.execute("pragma journal_mode=WAL")
            db.execute("create table schedule(origin integer primary key,phase text)")
        self.p.execute("create table batches(origin integer primary key,state text,seen_ms integer,input_hashes text)")
        self.r.executescript("""
            create table intentions(origin integer primary key,issued integer,state text,payload text);
            create table acknowledgments(origin integer primary key,available integer);""")
        self.plan=dict(instruments=self.coins,features=[self.feature],hashes={},deadline_ms=self.deadline,
                       runin=self.origin,start=self.origin,end=self.origin+health.STEP,
                       feature_schema_sha256=hashlib.sha256(json.dumps([self.feature]).encode()).hexdigest(),
                       bundle_digest="fixture-frozen",clock_id="fixture-clock")
        self.parent=dict(hashes={},software={},runin=self.origin,start=self.origin,end=self.plan["end"],
                         issue_deadline_ms=50_000)
        self.payload=[(c,dict(input_mask=[1],input_age_minutes=[1.],reason="eligible",eligible=True)) for c in self.coins]
        self.meta_by_origin={}
        self.schedule(0)

    def close_fixture(self):
        for db in (self.s,self.r,self.p):
            db.close()
        self.stack.close()
        self.temp.cleanup()

    def schedule(self, offset):
        o=self.origin+offset*health.STEP
        self.plan["end"]=self.parent["end"]=max(self.plan["end"],o+health.STEP)
        for db in (self.p,self.r,self.s):
            with db:
                db.execute("insert into schedule values(?,?)",(o,"study"))
        live=self.root/"live"/str(o)
        live.mkdir(parents=True)
        hashes={}
        for filename in ("bars.parquet","observations.parquet","instruments.json","dataset.json"):
            path=live/filename
            path.write_bytes((filename+str(o)).encode())
            hashes[filename]=hashlib.sha256(path.read_bytes()).hexdigest()
        with self.p:
            self.p.execute("insert into batches values(?,?,?,?)",(o,"issued",o+1_500,json.dumps(hashes)))
        with self.r:
            self.r.execute("insert into intentions values(?,?,?,?)",(o,o+3_100,"issued","{}"))
            self.r.execute("insert into acknowledgments values(?,?)",(o,o+3_200))
        self.meta_by_origin[o]=dict(parent_issue=o+1_500,freeze=self.plan["bundle_digest"],
                                    source_clock=self.plan["clock_id"],cutoff=o+1_000,input_hashes=hashes)
        return o

    def persist(self, o, clock=None):
        if clock is None:
            clock=iter((o+2_000,o+2_100,o+2_200,o+2_300)).__next__
        return shadow.persist(self.s,o,self.payload,self.meta_by_origin[o],self.deadline,clock)

    def audit(self, at, source=None):
        paths=(source or self.root/"shadow.sqlite3",self.root/"risk-v2.sqlite3",self.root/"ledger.sqlite3")
        with ExitStack() as stack:
            readers=[stack.enter_context(closing(health.ro(p))) for p in paths]
            return health.audit(at,*readers,self.plan,self.parent,self.root/"live")

    def test_backup_copies_committed_wal_and_pins_a_stable_view(self):
        o=self.origin
        self.s.execute("pragma wal_checkpoint(truncate)")
        self.assertTrue(self.persist(o))
        main=self.root/"shadow.sqlite3"
        self.assertGreater((self.root/"shadow.sqlite3-wal").stat().st_size,0)
        with closing(sqlite3.connect(main.as_uri()+"?immutable=1",uri=True)) as raw:
            self.assertEqual(raw.execute("select count(*) from batches").fetchone()[0],0)
        copy=self.root/"backup.sqlite3"
        o2=self.schedule(1)
        with closing(health.ro(main)) as source,closing(sqlite3.connect(copy)) as dst:
            self.assertEqual(source.execute("select count(*) from forecasts").fetchone()[0],2)
            self.assertTrue(self.persist(o2))
            source.backup(dst)
            self.assertEqual(dst.execute("pragma integrity_check").fetchone()[0],"ok")
            self.assertEqual(dst.execute("select count(*) from forecasts").fetchone()[0],2)
        self.assertEqual(self.s.execute("select count(*) from forecasts").fetchone()[0],4)
        report,rows,_=self.audit(o2+self.deadline,copy)
        self.assertEqual([r["shadow"] for r in rows],["on_time","overdue_no_record"])
        self.assertEqual(report["windows"]["all"]["contracts"]["eligible"],2)

    def test_crash_between_commits_restart_never_reissues(self):
        o=self.origin
        class SimulatedCrash(Exception):
            pass
        def clock():
            yield from (o+2000,o+2100,o+2200)
            raise SimulatedCrash
        with self.assertRaises(SimulatedCrash):
            self.persist(o,clock().__next__)
        self.s.close()
        self.s=shadow.connection(self.root/"shadow.sqlite3")
        self.assertFalse(self.persist(o))
        shadow.expire(self.s,o+self.deadline,self.deadline)
        self.assertEqual([self.s.execute("select count(*) from "+k).fetchone()[0]
                          for k in ("batches","forecasts","availability")],[1,2,0])
        report,rows,_=self.audit(o+self.deadline)
        self.assertEqual(rows[0]["shadow"],"unacknowledged")
        self.assertEqual(rows[0]["forecast_rows"],2)
        self.assertEqual(rows[0]["eligible"],0)
        self.assertIn("missing_on_time_issue_in_last_hour",report["alarms"])
        with self.assertRaisesRegex(sqlite3.IntegrityError,"append only"):
            self.s.execute("update batches set completed=1")

    def test_backup_command_receipts_open_three_fixture_snapshots(self):
        self.assertTrue(self.persist(self.origin))
        with patch.multiple(backup,ROOT=self.root,F=self.root,W=self.root,NEW=self.root/"output"):
            message=io.StringIO()
            with redirect_stdout(message):
                backup.main()
        directory=self.root/message.getvalue().strip()
        receipts=json.loads((directory/"receipts.json").read_text())
        self.assertEqual({r["source"] for r in receipts},{"shadow.sqlite3","risk-v2.sqlite3","ledger.sqlite3"})
        for r in receipts:
            path=self.root/r["backup"]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),r["sha256"])
            self.assertLessEqual(r["start_ms"],r["end_ms"])
            with closing(health.ro(path)) as db:
                self.assertEqual(db.execute("pragma integrity_check").fetchone()[0],"ok")
                if r["source"]=="shadow.sqlite3":
                    self.assertEqual(db.execute("select count(*) from forecasts").fetchone()[0],2)

    def test_missed_upstream_and_risk_have_separate_current_health_alarms(self):
        self.assertTrue(self.persist(self.origin))
        # Parent and risk are writable lightweight fixtures, never a live database.
        with self.r:
            self.r.execute("delete from acknowledgments")
        report,_,_=self.audit(self.origin+60_000)
        self.assertIn("missing_risk_issue_in_last_hour",report["alarms"])
        self.assertNotIn("missing_on_time_issue_in_last_hour",report["alarms"])
        self.assertNotIn("missing_parent_issue_in_last_hour",report["alarms"])
        o2=self.schedule(1)
        with self.p:
            self.p.execute("update batches set state='missed' where origin=?",(o2,))
        report,_,_=self.audit(o2+60_000)
        self.assertIn("missing_parent_issue_in_last_hour",report["alarms"])

    def test_deadline_boundary_late_acks_and_duplicate_on_restart(self):
        o=self.origin
        self.assertFalse(self.persist(o,iter((o+2_000,o+2_100,o+2_200,o+self.deadline)).__next__))
        _,before,_=self.audit(o+self.deadline-1)
        report,at,_=self.audit(o+self.deadline)
        self.assertEqual(before[0]["shadow"],"unacknowledged")
        self.assertEqual(at[0]["shadow"],"late_or_clock_invalid")
        self.assertEqual(at[0]["eligible"],0)
        self.assertEqual(report["windows"]["all"]["shadow"]["issued"],1)
        self.s.close()
        self.s=shadow.connection(self.root/"shadow.sqlite3")
        self.assertFalse(self.persist(o))
        self.assertEqual(self.s.execute("select count(*) from availability").fetchone()[0],1)

    def test_rollback_and_registry_distinguish_overdue_from_recorded_misses(self):
        o=self.origin
        with self.assertRaises(TimeoutError):
            self.persist(o,iter((o+1_900,o+2_000,o+self.deadline)).__next__)
        self.assertEqual(self.s.execute("select count(*) from forecasts").fetchone()[0],0)
        for t,expected in [(o+self.deadline-1,"awaiting_deadline"),(o+self.deadline,"overdue_no_record")]:
            _,rows,_=self.audit(t)
            self.assertEqual(rows[0]["shadow"],expected)
        shadow.expire(self.s,o+self.deadline+3,self.deadline)
        shadow.expire(self.s,o+self.deadline+20,self.deadline)
        self.assertFalse(self.persist(o))
        _,rows,_=self.audit(o+self.deadline+5)
        self.assertEqual(rows[0]["shadow"],"missed")
        _,earlier,_=self.audit(o+self.deadline+1)
        self.assertEqual(earlier[0]["shadow"],"overdue_no_record")
        self.assertEqual(self.s.execute("select count(*) from batches").fetchone()[0],1)

    def test_input_hash_detects_changed_fixture_file_without_writes(self):
        o=self.origin
        self.assertTrue(self.persist(o))
        good,_,_=self.audit(o+5_000)
        self.assertEqual(good["input_hashes"]["verified"],4)
        self.assertFalse(good["integrity_violations"])
        path=self.root/"live"/str(o)/"bars.parquet"
        path.write_text("changed bytes")
        report,_,_=self.audit(o+5_000)
        self.assertEqual(report["input_hashes"]["mismatch"],1)
        self.assertEqual(report["integrity_violations"]["input_hash"],1)
        self.assertIn("integrity_or_clock",report["alarms"])
        self.assertEqual(path.read_text(),"changed bytes")
        with closing(health.ro(self.root/"shadow.sqlite3")) as reader:
            with self.assertRaises(sqlite3.OperationalError):
                reader.execute("insert into availability values(1,1)")

    def test_grace_inclusive_partial_endpoint_can_expire_without_expiring_size(self):
        o=self.origin; due=o+health.STEP; cutoff=due+health.GRACE
        self.assertTrue(self.persist(o))
        with self.s:
            self.s.execute("insert into evidence values(?,?,?,?,?)",(o,self.coins[0],"partial_endpoint",due+100,"{}"))
            self.s.execute("insert into retries values(?,?,?)",(o,self.coins[0],due+101))
            self.s.execute("insert into labels values(?,?,?,?)",(o,self.coins[1],cutoff,"{}"))
        report,_,_=self.audit(due-1)
        self.assertEqual(report["windows"]["all"]["contracts"]["due_eligible"],0)
        report,_,_=self.audit(due+100)
        c=report["windows"]["all"]["contracts"]
        self.assertEqual((c["due_size"],c["due_path"],c["pending_path"],c["pending_size"]),(1,0,2,1))
        report,_,_=self.audit(cutoff)
        self.assertEqual(report["windows"]["all"]["contracts"]["expired_path"],0)
        report,_,_=self.audit(cutoff+1)
        c=report["windows"]["all"]["contracts"]
        self.assertEqual((c["size"],c["path"],c["expired_path"],c["expired_size"]),(2,1,1,0))
        self.assertEqual(report["per_coin"][self.coins[0]]["retry_attempts"],1)
        self.assertIn("expired_outcomes",report["alarms"])

    def test_expired_size_and_path_remain_unknown_and_count_late_receipt_as_clock_error(self):
        o=self.origin
        end=o+health.STEP+health.GRACE
        self.assertTrue(self.persist(o))
        with self.s:
            self.s.execute("insert into evidence values(?,?,?,?,?)",
                           (o,self.coins[0],"partial_endpoint",end+10,"{}"))
        before,_,_=self.audit(end+1)
        c=before["windows"]["all"]["contracts"]
        self.assertEqual((c["expired_path"],c["expired_size"],c["size"],c["path"]),(2,2,0,0))
        self.assertFalse(before["integrity_violations"])
        after,_,_=self.audit(end+11)
        self.assertEqual(after["windows"]["all"]["contracts"],c)
        self.assertEqual(after["integrity_violations"]["settlement_clock"],1)


if __name__=="__main__":
    unittest.main(verbosity=2)
